"""STORYBOARD APROVÁVEL — revisão humana cena a cena antes de renderizar.

A partir de um plano visual (``visual_ai.plan_visuals``) ou de uma lista
de cenas, monta o storyboard que o Teilon aprova: miniatura, narração,
origem/licença, transição sugerida e auditoria visual por cena, tudo
começando em ``aguardando_aprovacao``.

Funções puras: ``approve``/``reject``/``swap`` devolvem um storyboard NOVO
(não mutam o recebido), então a UI/API pode guardar histórico e desfazer.
Estado 100% serializável em JSON (``save``/``load`` no data dir).
``render_ready`` só é True quando toda cena está aprovada ou rejeitada
com tratamento definido (gerar_ia / remover / buscar_outra) — cena
aguardando ou rejeitada sem destino trava a renderização.

Sem UI nova aqui: não há ``backend/static/`` neste repo (o frontend fica
em ``frontend/`` e os endpoints em ``main.py`` são de outra frente).
Este módulo deixa a API pronta para o integrador expor; ver
``capabilities()``.
"""
import copy
import hashlib
import json
import re
import time
from pathlib import Path

from . import visual_audit

STATUS_AGUARDANDO = "aguardando_aprovacao"
STATUS_APROVADA = "aprovada"
STATUS_REJEITADA = "rejeitada"
# Destinos possíveis de uma cena rejeitada (tratamento p/ renderizar).
TREATMENTS = ("gerar_ia", "remover", "buscar_outra")

# Rodízio de reserva quando o diretor de transições do cinematic.py não
# estiver disponível (anti-monotonia simples, nunca repetir seguida).
_FALLBACK_TRANSITIONS = ("push_through", "dissolve", "zoom_punch",
                         "dissolve", "whip_pan", "fade_black")


def _scene_id(index: int) -> str:
    return f"cena-{index + 1:03d}"


def _thumb_of(candidate):
    if not isinstance(candidate, dict):
        return ""
    return candidate.get("thumb") or candidate.get("thumb_url") or \
        candidate.get("url") or ""


def _origin_of(candidate):
    if not isinstance(candidate, dict):
        return {"source": "", "creator": "", "license": "", "page": "",
                "attribution": ""}
    return {
        "source": candidate.get("source", ""),
        "creator": candidate.get("creator", ""),
        "license": candidate.get("license", ""),
        "page": candidate.get("page", ""),
        "attribution": candidate.get("attribution", ""),
    }


def _suggest_transitions(scenes):
    """Transição sugerida por cena (entrada), com motivo.

    Reusa o diretor anti-monotonia de ``cinematic.plan_transitions``
    quando disponível; qualquer falha cai no rodízio de reserva — o
    storyboard nunca quebra por causa da sugestão.
    """
    try:
        from . import cinematic
        decisions = cinematic.plan_transitions(
            [{"narration": s.get("narration", ""),
              "duration_seconds": s.get("duration_seconds", 0)}
             for s in scenes])
        if len(decisions) == len(scenes):
            return [{"kind": d.get("kind", "dissolve"),
                     "reason": d.get("reason", "")} for d in decisions]
    except Exception:
        pass
    out = []
    for idx in range(len(scenes)):
        if idx == 0:
            out.append({"kind": "none", "reason": "abertura do vídeo"})
        else:
            out.append({
                "kind": _FALLBACK_TRANSITIONS[
                    (idx - 1) % len(_FALLBACK_TRANSITIONS)],
                "reason": "rodízio anti-monotonia (reserva)"})
    return out


def build_storyboard(plan_or_scenes, title: str = "",
                     storyboard_id: str = "") -> dict:
    """Monta o storyboard a partir de plano visual ou lista de cenas.

    Cada cena nasce ``aguardando_aprovacao`` com miniatura, narração,
    origem/licença, transição sugerida, auditoria (reaproveita a do plano
    quando presente; senão audita agora) e alternativas para troca.
    """
    if isinstance(plan_or_scenes, dict):
        plan = plan_or_scenes
        raw_scenes = plan.get("scenes", [])
        title = title or plan.get("title", "")
        aspect = plan.get("aspect", "")
    else:
        raw_scenes = list(plan_or_scenes or [])
        aspect = ""
    transitions = _suggest_transitions(raw_scenes)
    scenes = []
    for idx, raw in enumerate(raw_scenes):
        chosen = copy.deepcopy(raw.get("chosen"))
        alternatives = copy.deepcopy(raw.get("alternatives") or [])
        audit = raw.get("auditoria") or visual_audit.audit_scene(
            raw.get("narration", ""), chosen, alternatives=alternatives)
        scenes.append({
            "id": raw.get("id") or _scene_id(idx),
            "index": raw.get("index", idx),
            "narration": raw.get("narration", ""),
            "duration_seconds": raw.get("duration_seconds"),
            "material_type": raw.get("material_type", ""),
            "decision": raw.get("decision"),
            "chosen": chosen,
            "alternatives": alternatives,
            "flux": copy.deepcopy(raw.get("flux")),
            "thumb_url": _thumb_of(chosen),
            "origem": _origin_of(chosen),
            "licenca": (chosen or {}).get("license", "") if chosen else "",
            "transicao_sugerida": transitions[idx]["kind"],
            "transicao_motivo": transitions[idx]["reason"],
            "auditoria": copy.deepcopy(audit),
            "status": STATUS_AGUARDANDO,
            "tratamento": None,
            "motivo_rejeicao": "",
            "historico": [],
        })
    if not storyboard_id:
        seed = f"{title}|{len(scenes)}|" + "|".join(
            s["narration"][:40] for s in scenes)
        digest = hashlib.sha1(seed.encode("utf-8")).hexdigest()[:10]
        storyboard_id = f"sb-{digest}"
    storyboard = {
        "module": "STORYBOARD",
        "id": storyboard_id,
        "title": title,
        "aspect": aspect,
        "created_at": int(time.time()),
        "scenes": scenes,
    }
    storyboard["summary"] = summary(storyboard)
    storyboard["render_ready"] = render_ready(storyboard)
    return storyboard


def _find(storyboard, scene_id):
    for scene in storyboard.get("scenes", []):
        if scene.get("id") == scene_id or \
                str(scene.get("index")) == str(scene_id):
            return scene
    raise KeyError(f"cena não encontrada no storyboard: {scene_id!r}")


def _refresh(storyboard):
    storyboard["summary"] = summary(storyboard)
    storyboard["render_ready"] = render_ready(storyboard)
    return storyboard


def _log(scene, action, detail=""):
    scene.setdefault("historico", []).append(
        {"acao": action, "detalhe": detail, "em": int(time.time())})


def approve(storyboard, scene_id) -> dict:
    """Aprova uma cena. Pura: devolve storyboard novo."""
    sb = copy.deepcopy(storyboard)
    scene = _find(sb, scene_id)
    scene["status"] = STATUS_APROVADA
    scene["tratamento"] = None
    scene["motivo_rejeicao"] = ""
    _log(scene, "aprovada")
    return _refresh(sb)


def approve_all(storyboard, only_ok: bool = False) -> dict:
    """Aprova todas as cenas aguardando (ou só as com auditoria ok)."""
    sb = copy.deepcopy(storyboard)
    for scene in sb.get("scenes", []):
        if scene.get("status") != STATUS_AGUARDANDO:
            continue
        if only_ok and (scene.get("auditoria") or {}).get("status") != "ok":
            continue
        scene["status"] = STATUS_APROVADA
        _log(scene, "aprovada", "aprovação em lote")
    return _refresh(sb)


def reject(storyboard, scene_id, reason: str = "",
           treatment: str = None) -> dict:
    """Rejeita uma cena, opcionalmente com tratamento.

    Sem tratamento a cena trava o ``render_ready`` (rejeitada sem destino
    não pode renderizar). Tratamentos: ``gerar_ia`` (gera a cena),
    ``remover`` (corta a cena), ``buscar_outra`` (volta a buscar banco —
    ainda precisa de nova imagem aprovada, então também trava até trocar).
    """
    if treatment is not None and treatment not in TREATMENTS:
        raise ValueError(f"tratamento inválido: {treatment!r} "
                         f"(use um de {TREATMENTS})")
    sb = copy.deepcopy(storyboard)
    scene = _find(sb, scene_id)
    scene["status"] = STATUS_REJEITADA
    scene["tratamento"] = treatment
    scene["motivo_rejeicao"] = reason or ""
    _log(scene, "rejeitada", reason or treatment or "")
    return _refresh(sb)


def swap(storyboard, scene_id, alternative_index: int = 0,
         candidate=None) -> dict:
    """Troca a imagem da cena por uma alternativa do plano (ou candidata).

    A imagem antiga volta para a frente das alternativas (dá para
    destrocar), miniatura/origem/licença/auditoria são recalculadas e a
    cena volta para ``aguardando_aprovacao`` — imagem nova, aprovação nova.
    """
    sb = copy.deepcopy(storyboard)
    scene = _find(sb, scene_id)
    alternatives = scene.get("alternatives") or []
    if candidate is None:
        if not alternatives:
            raise ValueError(f"cena {scene_id!r} não tem alternativas "
                             "para trocar")
        if not -len(alternatives) <= alternative_index < len(alternatives):
            raise IndexError(f"alternative_index fora do alcance: "
                             f"{alternative_index}")
        new_chosen = alternatives.pop(alternative_index)
    else:
        new_chosen = copy.deepcopy(candidate)
    old_chosen = scene.get("chosen")
    if old_chosen:
        alternatives.insert(0, old_chosen)
    scene["chosen"] = new_chosen
    scene["alternatives"] = alternatives
    scene["decision"] = "banco" if new_chosen else scene.get("decision")
    scene["thumb_url"] = _thumb_of(new_chosen)
    scene["origem"] = _origin_of(new_chosen)
    scene["licenca"] = (new_chosen or {}).get("license", "")
    scene["auditoria"] = visual_audit.audit_scene(
        scene.get("narration", ""), new_chosen,
        alternatives=alternatives)
    scene["status"] = STATUS_AGUARDANDO
    scene["tratamento"] = None
    scene["motivo_rejeicao"] = ""
    _log(scene, "trocada",
         (new_chosen or {}).get("title", "") if new_chosen else "")
    return _refresh(sb)


def summary(storyboard) -> dict:
    scenes = storyboard.get("scenes", []) if isinstance(storyboard, dict) \
        else []
    counts = {STATUS_AGUARDANDO: 0, STATUS_APROVADA: 0,
              STATUS_REJEITADA: 0, "total": len(scenes)}
    auditoria = {"ok": 0, "aviso": 0, "bloqueado": 0}
    for scene in scenes:
        status = scene.get("status", STATUS_AGUARDANDO)
        counts[status] = counts.get(status, 0) + 1
        audit_status = (scene.get("auditoria") or {}).get("status")
        if audit_status in auditoria:
            auditoria[audit_status] += 1
    counts["auditoria"] = auditoria
    return counts


def _scene_treated(scene) -> bool:
    """Cena pronta p/ render: aprovada, ou rejeitada com destino final."""
    if scene.get("status") == STATUS_APROVADA:
        return True
    if scene.get("status") == STATUS_REJEITADA:
        # buscar_outra ainda não resolveu: falta imagem nova aprovada.
        return scene.get("tratamento") in ("gerar_ia", "remover")
    return False


def render_ready(storyboard) -> bool:
    """True só com todas aprovadas ou rejeitadas tratadas (e ≥1 cena)."""
    scenes = storyboard.get("scenes", []) if isinstance(storyboard, dict) \
        else []
    return bool(scenes) and all(_scene_treated(s) for s in scenes)


def render_report(storyboard) -> dict:
    """Por que (não) pode renderizar: pendências e alertas de auditoria."""
    scenes = storyboard.get("scenes", [])
    pendentes = [s["id"] for s in scenes if not _scene_treated(s)]
    alertas = [s["id"] for s in scenes
               if (s.get("auditoria") or {}).get("status") == "bloqueado"
               and s.get("status") == STATUS_APROVADA]
    return {
        "render_ready": render_ready(storyboard),
        "pendentes": pendentes,
        "aprovadas_com_auditoria_bloqueada": alertas,
        "summary": summary(storyboard),
        "motivo": ("todas as cenas aprovadas ou rejeitadas tratadas"
                   if not pendentes else
                   f"{len(pendentes)} cena(s) aguardando aprovação ou "
                   "rejeitada(s) sem tratamento"),
    }


def render_scenes(storyboard) -> list:
    """Cenas finais para o render (aprovadas + rejeitadas gerar_ia).

    Cenas rejeitadas com ``remover`` saem; ``buscar_outra``/aguardando
    não entram (e ``render_ready`` já teria travado). Cada item carrega
    narração, imagem escolhida ou prompt, transição e origem/licença.
    """
    out = []
    for scene in storyboard.get("scenes", []):
        if scene.get("status") == STATUS_REJEITADA and \
                scene.get("tratamento") == "remover":
            continue
        if not _scene_treated(scene):
            continue
        gerar = scene.get("status") == STATUS_REJEITADA and \
            scene.get("tratamento") == "gerar_ia"
        out.append({
            "id": scene["id"],
            "index": scene.get("index"),
            "narration": scene.get("narration", ""),
            "duration_seconds": scene.get("duration_seconds"),
            "decision": "gerar_ia" if gerar else scene.get("decision"),
            "chosen": None if gerar else copy.deepcopy(scene.get("chosen")),
            "flux": copy.deepcopy(scene.get("flux")),
            "transicao_sugerida": scene.get("transicao_sugerida"),
            "origem": copy.deepcopy(scene.get("origem")),
            "licenca": scene.get("licenca", ""),
            "auditoria": copy.deepcopy(scene.get("auditoria")),
        })
    return out


# ------------------------------------------------------------- persistência
def _default_dir(data_dir=None) -> Path:
    if data_dir:
        return Path(data_dir)
    try:
        from . import config
        return Path(config.DATA_DIR) / "storyboards"
    except Exception:
        return Path("data") / "storyboards"


def save(storyboard, path=None, data_dir=None) -> str:
    """Salva o storyboard em JSON. Sem path: <data_dir>/storyboards/<id>.json"""
    if path:
        dest = Path(path)
    else:
        safe_id = re.sub(r"[^A-Za-z0-9_.-]+", "-",
                         str(storyboard.get("id") or "storyboard"))
        dest = _default_dir(data_dir) / f"{safe_id}.json"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(storyboard, ensure_ascii=False, indent=2),
                    encoding="utf-8")
    return str(dest)


def load(path=None, storyboard_id: str = "", data_dir=None) -> dict:
    """Carrega storyboard salvo (por caminho ou por id no data dir)."""
    if path:
        src = Path(path)
    elif storyboard_id:
        safe_id = re.sub(r"[^A-Za-z0-9_.-]+", "-", storyboard_id)
        src = _default_dir(data_dir) / f"{safe_id}.json"
    else:
        raise ValueError("informe path ou storyboard_id")
    storyboard = json.loads(src.read_text(encoding="utf-8"))
    return _refresh(storyboard)


def capabilities() -> dict:
    return {
        "module": "STORYBOARD APROVÁVEL (revisão antes do render)",
        "available": [
            "build_storyboard a partir de plano visual ou lista de cenas: "
            "id por cena, miniatura, narração, origem/licença, transição "
            "sugerida (diretor do cinematic.py), auditoria e status "
            "aguardando_aprovacao",
            "approve/approve_all/reject/swap como funções puras "
            "(devolvem storyboard novo, com histórico por cena)",
            "troca por alternativa do plano recalcula auditoria e volta "
            "a cena para aguardando_aprovacao",
            "render_ready só com todas aprovadas ou rejeitadas tratadas "
            "(gerar_ia/remover); render_report explica as pendências",
            "estado serializável em JSON: save/load no data dir",
            "render_scenes entrega as cenas finais para o pipeline",
        ],
        "limits": [
            "sem UI nova: não há backend/static/ neste repo e os "
            "endpoints (main.py) são de outra frente — API pronta para "
            "o integrador expor e o frontend/ consumir",
            "miniatura é a thumb/url do candidato; cena gerar_ia sem "
            "imagem ainda não tem miniatura",
            "aprovar cena com auditoria bloqueada é permitido (decisão "
            "humana), mas render_report sinaliza o alerta",
            "persistência é arquivo JSON por storyboard, sem trava de "
            "concorrência entre edições simultâneas",
        ],
        "custo": "US$0 (local, sem GPU)",
    }
