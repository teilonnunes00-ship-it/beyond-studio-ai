"""Posicionamento inteligente de overlays (pedido do Teilon, 15 dez 2026).

A partir da pesquisa que Teilon trouxe do ChatGPT (computer vision +
visual saliency + automatic layout), filtrado p/ vídeo NARRADO sem GPU
e só o necessário (sem UI/site — o estúdio é operado pelo Sol):

- OpenCV: NÃO está instalado no venv (verificado em 15 dez 2026) e
  nenhuma dependência pesada foi baixada. A saliência é leve, com
  numpy/PIL (gradiente, contraste local, brilho, saturação). Se um dia
  o OpenCV entrar no ambiente, a detecção de rosto Haar é usada como
  proteção extra (adaptador detectado em tempo de execução, nunca
  fingido).
- YOLO (Ultralytics): NÃO embutido — licença AGPL incompatível com o
  uso pretendido sem licença comercial. Sem código AGPL no repo;
  adaptador futuro opcional e desligado, documentado em
  docs/SMART_PLACEMENT.md.
- SAM 2: pesado/GPU e desnecessário p/ imagem parada com Ken Burns —
  roadmap documentado, não dependência.
- MediaPipe/ByteTrack: rastreamento de pessoa não é o caso do vídeo
  narrado (sem personagem) — roadmap; rosto, quando houver na imagem
  do banco, é protegido pela saliência (detalhe/contraste) e pelo
  Haar opcional acima.

Problema real resolvido: stickers, pop-ups de texto (gancho/pergunta/
número), título de abertura e CTA iam p/ posições FIXAS e podiam cair
sobre o objeto principal (planeta, rosto, telescópio) ou sobre área
sem contraste. Agora cada elemento é pontuado em posições candidatas
(cantos, topo, laterais, áreas seguras 16:9 e 9:16) por: não sobrepor
região saliente/rosto, contraste/legibilidade do fundo, distância da
legenda, equilíbrio, continuidade entre cenas vizinhas (não pular de
lado sem motivo) e não colidir com outro overlay simultâneo. Score e
motivo ficam registrados por cena (smart-placement.json/.md junto à
produção). Se a análise falhar, volta p/ a posição fixa atual
(fallback declarado). A legenda continua na zona segura inferior —
só validamos contraste/fundo dela.

Limite honesto: saliência clássica NÃO é detecção semântica. O motor
não sabe o que é um planeta; sabe onde estão detalhe, contraste e
atenção visual — e desvia disso.
"""
import json, math, os, subprocess
from pathlib import Path

import numpy as np
from PIL import Image

from . import cinematic, config

DEFAULT_OPTIONS = {
    "enabled": True,
    "face_protection": True,    # Haar do OpenCV SE ele estiver presente
    "caption_check": True,      # validar contraste da zona da legenda
    "continuity": True,         # não pular de lado sem motivo
}

_ENV_FLAGS = {"enabled": "BEYOND_SMART_PLACEMENT"}

# posição fixa atual de cada elemento (fallback declarado)
DEFAULT_POSITIONS = {
    "sticker": "top_right",
    "popup": "top_center",
    "number": "above_caption_center",
    "title": "top_center",
    "cta": "above_caption_center",
}

STICKER_POSITIONS = ("top_right", "top_left", "center_right",
                     "center_left", "above_caption_right",
                     "above_caption_left")
TEXT_POSITIONS = ("top_center", "top_left", "top_right", "center",
                  "above_caption_center", "above_caption_left",
                  "above_caption_right")


def normalize_options(raw=None):
    """Opções efetivas: padrão -> env (0 desliga) -> produção (raw).

    raw pode ser bool (liga/desliga) ou dict com chaves de
    DEFAULT_OPTIONS + title_position/cta_position forçados."""
    opts = dict(DEFAULT_OPTIONS)
    for key, env in _ENV_FLAGS.items():
        if os.getenv(env) == "0":
            opts[key] = False
    if isinstance(raw, bool):
        opts["enabled"] = raw
    elif isinstance(raw, dict):
        for key, value in raw.items():
            opts[key] = value
    return opts


# ------------------------------------------------------------ saliência
def _box_blur(a, radius):
    """Blur de caixa via soma acumulada (sem OpenCV)."""
    if radius <= 0:
        return a
    padded = np.pad(a, radius, mode="edge")
    csum = np.cumsum(np.cumsum(padded, axis=0), axis=1)
    csum = np.pad(csum, ((1, 0), (1, 0)), mode="constant")
    k = 2 * radius + 1
    out = (csum[k:, k:] - csum[:-k, k:] - csum[k:, :-k]
           + csum[:-k, :-k]) / float(k * k)
    return out[:a.shape[0], :a.shape[1]]


def _normalize(a):
    hi = float(np.percentile(a, 99)) if a.size else 0.0
    if hi <= 1e-9:
        return np.zeros_like(a)
    return np.clip(a / hi, 0.0, 1.0)


def _integral(a):
    return np.pad(np.cumsum(np.cumsum(a, axis=0), axis=1),
                  ((1, 0), (1, 0)), mode="constant")


def _rect_mean(integral, shape, rect):
    """Média de um mapa dentro do retângulo normalizado (x,y,w,h)."""
    h, w = shape
    x0 = int(max(0.0, min(1.0, rect[0])) * w)
    y0 = int(max(0.0, min(1.0, rect[1])) * h)
    x1 = int(max(0.0, min(1.0, rect[0] + rect[2])) * w)
    y1 = int(max(0.0, min(1.0, rect[1] + rect[3])) * h)
    x1, y1 = max(x1, x0 + 1), max(y1, y0 + 1)
    total = (integral[y1, x1] - integral[y0, x1]
             - integral[y1, x0] + integral[y0, x0])
    return float(total / max(1, (x1 - x0) * (y1 - y0)))


def _detect_faces(rgb):
    """Rostos via Haar do OpenCV SE ele estiver no ambiente.

    Sem OpenCV (caso atual do venv) devolve [] — a proteção do rosto
    fica por conta da saliência. Nunca finge detecção."""
    try:
        import cv2  # opcional, não é dependência do estúdio
    except Exception:
        return [], "opencv ausente (saliência protege o rosto)"
    try:
        cascade_path = (Path(cv2.data.haarcascades)
                        / "haarcascade_frontalface_default.xml")
        if not cascade_path.exists():
            return [], "opencv sem cascade Haar"
        gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
        faces = cv2.CascadeClassifier(str(cascade_path)) \
            .detectMultiScale(gray, 1.1, 5, minSize=(24, 24))
        h, w = rgb.shape[:2]
        rects = [{"x": round(float(x) / w, 3), "y": round(float(y) / h, 3),
                  "w": round(float(fw) / w, 3),
                  "h": round(float(fh) / h, 3)}
                 for x, y, fw, fh in (faces if len(faces) else [])]
        return rects, "haar opencv"
    except Exception as exc:  # detecção nunca derruba a produção
        return [], f"haar falhou: {exc}"


def analyze_array(rgb, face_protection=True):
    """Mapa de atenção de uma imagem (array RGB uint8).

    Saliência clássica: gradiente (detalhe/borda) + contraste local +
    saturação + desvio de brilho, com prior leve de centro. Devolve
    mapas p/ pontuação + resumo serializável (região saliente, área
    livre escura, rostos, zona da legenda)."""
    img = Image.fromarray(np.asarray(rgb, dtype=np.uint8)).convert("RGB")
    if img.width > 320:
        img = img.resize((320, max(1, round(img.height * 320 / img.width))),
                         Image.BILINEAR)
    a = np.asarray(img, dtype=np.float32) / 255.0
    h, w = a.shape[:2]
    lum = a @ np.array([0.2126, 0.7152, 0.0722], dtype=np.float32)
    sat = a.max(axis=2) - a.min(axis=2)
    gx = np.zeros_like(lum)
    gy = np.zeros_like(lum)
    gx[:, 1:-1] = np.abs(lum[:, 2:] - lum[:, :-2])
    gy[1:-1, :] = np.abs(lum[2:, :] - lum[:-2, :])
    gradient = np.hypot(gx, gy)
    local_contrast = np.abs(lum - _box_blur(lum, max(2, w // 40)))
    brightness_dev = np.abs(lum - float(np.median(lum)))
    saliency = (0.34 * _normalize(gradient)
                + 0.26 * _normalize(local_contrast)
                + 0.20 * _normalize(sat)
                + 0.20 * _normalize(brightness_dev))
    yy, xx = np.mgrid[0:h, 0:w]
    center_prior = 0.85 + 0.30 * np.exp(
        -(((xx / max(w - 1, 1) - 0.5) ** 2)
          + ((yy / max(h - 1, 1) - 0.5) ** 2)) / 0.18)
    saliency = _normalize(_box_blur(saliency * center_prior, 2))

    threshold = max(0.45, float(np.percentile(saliency, 92)))
    ys, xs = np.where(saliency >= threshold)
    if len(xs):
        salient_bbox = {"x": round(float(xs.min()) / w, 3),
                        "y": round(float(ys.min()) / h, 3),
                        "w": round(float(xs.max() - xs.min() + 1) / w, 3),
                        "h": round(float(ys.max() - ys.min() + 1) / h, 3)}
        centroid = {"x": round(float(xs.mean()) / w, 3),
                    "y": round(float(ys.mean()) / h, 3)}
    else:
        salient_bbox, centroid = None, {"x": 0.5, "y": 0.5}

    # área livre e escura p/ texto: grade 4x3 fora da zona da legenda
    best_cell = None
    sal_int, lum_int = _integral(saliency), _integral(lum)
    for row in range(3):
        for col in range(4):
            rect = (col / 4, row / 4, 0.25, 0.25)  # linhas 0-2: acima legenda
            score = (1 - _rect_mean(sal_int, saliency.shape, rect)) \
                * 0.7 + (1 - _rect_mean(lum_int, lum.shape, rect)) * 0.3
            if best_cell is None or score > best_cell["score"]:
                best_cell = {"col": col, "row": row,
                             "score": round(float(score), 3)}

    faces, face_method = ([], "desligado") if not face_protection \
        else _detect_faces(np.asarray(img))
    caption = caption_zone_check(lum, gradient)
    return {
        "width": w, "height": h,
        "saliency": saliency, "luminance": lum, "detail": gradient,
        "_sal_int": sal_int, "_lum_int": lum_int,
        "_detail_int": _integral(gradient),
        "summary": {
            "salient_bbox": salient_bbox, "salient_centroid": centroid,
            "free_dark_cell": best_cell, "faces": faces,
            "face_method": face_method, "caption_zone": caption,
        },
    }


def caption_zone_check(luminance, detail=None):
    """Valida o fundo da zona da legenda (rodapé ~16%): a legenda fica
    onde está; só avisamos se o fundo é claro/movimentado demais."""
    h = luminance.shape[0]
    zone = luminance[int(h * 0.84):, :]
    mean_lum = float(zone.mean()) if zone.size else 0.0
    busy = float(detail[int(h * 0.84):, :].mean()) if detail is not None \
        else 0.0
    ok = mean_lum <= 0.55 and busy <= 0.08
    return {
        "mean_luminance": round(mean_lum, 3),
        "detail": round(busy, 3), "ok": bool(ok),
        "recommendation": "fundo adequado p/ legenda branca"
        if ok else "fundo claro/movimentado: manter contorno forte ou "
                   "caixa semitransparente na legenda",
    }


def analyze_image(source, face_protection=True):
    """Analisa arquivo de imagem ou PIL.Image. None se falhar."""
    try:
        if isinstance(source, Image.Image):
            img = source.convert("RGB")
        else:
            with Image.open(source) as opened:
                img = opened.convert("RGB")
        return analyze_array(np.asarray(img),
                             face_protection=face_protection)
    except Exception:
        return None


# ------------------------------------------------------------- candidatos
def _safe_bounds(aspect):
    """Área segura (x0,y0,x1,y1) normalizada por aspecto.

    Rodapé é da legenda (16% em 16:9, 20% em 9:16 — UI do Shorts);
    9:16 também reserva topo e trilho direito de botões."""
    if aspect == "9:16":
        return 0.04, 0.09, 0.82, 0.80
    if aspect == "1:1":
        return 0.04, 0.05, 0.96, 0.84
    return 0.035, 0.05, 0.965, 0.84


def _element_size(kind, aspect, size_ratio=None, text=""):
    """Tamanho normalizado (w,h) estimado do elemento na tela."""
    if kind == "sticker":
        ratio = float(size_ratio or 0.13)
        w = min(0.30, max(0.06, ratio))
        frame_ratio = {"16:9": 16 / 9, "9:16": 9 / 16,
                       "1:1": 1.0}.get(aspect, 16 / 9)
        return w, min(0.34, w * frame_ratio)
    if kind == "title":
        return 0.82, 0.16
    if kind == "cta":
        return 0.70, 0.12
    if kind == "number":
        return 0.36, 0.14
    # popup de texto (gancho/pergunta): largura pelo texto
    w = min(0.86, max(0.42, 0.30 + len(text or "") * 0.011))
    return w, 0.12


def candidate_rects(kind, aspect="16:9", size_ratio=None, text=""):
    """Retângulos candidatos nomeados dentro da área segura."""
    x0, y0, x1, y1 = _safe_bounds(aspect)
    w, h = _element_size(kind, aspect, size_ratio, text)
    w = min(w, x1 - x0)
    h = min(h, y1 - y0)
    left, right = x0, x1 - w
    center_x = (x0 + x1 - w) / 2
    top, bottom = y0, y1 - h
    center_y = (y0 + y1 - h) / 2
    table = {
        "top_left": (left, top), "top_center": (center_x, top),
        "top_right": (right, top),
        "center_left": (left, center_y), "center": (center_x, center_y),
        "center_right": (right, center_y),
        "above_caption_left": (left, bottom),
        "above_caption_center": (center_x, bottom),
        "above_caption_right": (right, bottom),
    }
    names = STICKER_POSITIONS if kind == "sticker" else TEXT_POSITIONS
    return {name: (round(table[name][0], 4), round(table[name][1], 4),
                   round(w, 4), round(h, 4)) for name in names}


def _overlap(a, b):
    ox = max(0.0, min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0]))
    oy = max(0.0, min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1]))
    return ox * oy / max(1e-9, a[2] * a[3])


def _side(name):
    if name.endswith("_left"):
        return "left"
    if name.endswith("_right"):
        return "right"
    return "center"


def choose_position(analysis, kind="sticker", aspect="16:9",
                    size_ratio=None, text="", previous=None,
                    occupied=None, forced=None, options=None):
    """Melhor posição p/ o elemento, com score e motivo.

    Pontos (0-100): evitar saliência/rosto 40, contraste/legibilidade
    25, distância da legenda 10, equilíbrio 10, continuidade 15;
    colisão com overlay simultâneo desconta até 30. Sem análise ou
    desligado: fallback p/ a posição fixa atual, declarado."""
    opts = normalize_options(options)
    default = DEFAULT_POSITIONS.get(kind, "top_right")
    rects = candidate_rects(kind, aspect, size_ratio, text)
    if forced and forced in rects:
        return {"position": forced, "rect": rects[forced], "score": None,
                "fallback": False, "forced": True,
                "reason": f"posição forçada ({forced})",
                "candidates": []}
    if not opts["enabled"] or analysis is None:
        why = "posicionamento inteligente desligado" \
            if not opts["enabled"] else "análise da imagem falhou"
        return {"position": default, "rect": rects[default],
                "score": None, "fallback": True, "forced": False,
                "reason": f"fallback p/ posição fixa {default} ({why})",
                "candidates": []}

    shape = analysis["saliency"].shape
    faces = analysis["summary"].get("faces") or []
    scored = []
    for name, rect in rects.items():
        sal = _rect_mean(analysis["_sal_int"], shape, rect)
        lum = _rect_mean(analysis["_lum_int"], shape, rect)
        detail = _rect_mean(analysis["_detail_int"], shape, rect)
        face_hit = max((_overlap(rect, (f["x"], f["y"], f["w"], f["h"]))
                        for f in faces), default=0.0)
        avoid = 40 * max(0.0, 1 - sal * 1.6) * (1 - min(1.0, face_hit * 2))
        if kind == "sticker":
            # fundo calmo e nem preto nem branco demais destaca o emoji
            contrast = 25 * max(0.0, 1 - detail * 6) \
                * (1 - abs(lum - 0.35))
        else:
            # texto branco/amarelo: fundo escuro e uniforme lê melhor
            contrast = 25 * max(0.0, 1 - lum * 1.15) \
                * max(0.0, 1 - detail * 6)
        caption_dist = 10 * max(0.0, 1 - (rect[1] + rect[3] - 0.55) / 0.35) \
            if rect[1] + rect[3] > 0.55 else 10.0
        if kind == "sticker":
            balance = 10.0 if _side(name) != "center" else 6.0
        else:
            balance = 10.0 if _side(name) == "center" else 7.0
        continuity = 7.5
        if previous and opts.get("continuity", True):
            if name == previous:
                continuity = 15.0
            elif _side(name) == _side(previous):
                continuity = 12.0
            elif _side(name) == "center" or _side(previous) == "center":
                continuity = 9.0
            else:
                continuity = 3.0
        collision = max((_overlap(rect, other)
                         for other in (occupied or [])), default=0.0)
        score = (avoid + contrast + caption_dist + balance + continuity
                 - 30 * collision)
        scored.append({
            "position": name, "rect": rect, "score": round(score, 1),
            "saliency": round(sal, 3), "luminance": round(lum, 3),
            "detail": round(detail, 3), "face_overlap": round(face_hit, 3),
            "collision": round(collision, 3),
            "_parts": {"evitar_objeto": round(avoid, 1),
                       "contraste": round(contrast, 1),
                       "distancia_legenda": round(caption_dist, 1),
                       "equilibrio": balance,
                       "continuidade": continuity},
        })
    scored.sort(key=lambda c: -c["score"])
    best = scored[0]
    fixed = next((c for c in scored if c["position"] == default), None)
    reason = (f"{best['position']} score {best['score']:.0f}/100: "
              f"saliência {best['saliency']:.2f} e fundo "
              f"{'escuro' if best['luminance'] < 0.35 else 'claro'} "
              f"(lum {best['luminance']:.2f})")
    if fixed and fixed["position"] != best["position"]:
        reason += (f"; posição fixa {default} cairia em saliência "
                   f"{fixed['saliency']:.2f} (score {fixed['score']:.0f})")
    if previous and _side(best["position"]) == _side(previous):
        reason += "; mantém o lado do elemento anterior"
    return {"position": best["position"], "rect": best["rect"],
            "score": best["score"], "fallback": False, "forced": False,
            "reason": reason, "parts": best["_parts"],
            "candidates": [{k: c[k] for k in
                            ("position", "score", "saliency", "luminance")}
                           for c in scored[:3]]}


# ------------------------------------------------------ integração no render
def _extract_frame(video_path, at_seconds, out_path):
    r = subprocess.run(
        [config.FFMPEG, "-y", "-v", "error", "-ss",
         f"{max(0.0, at_seconds):.3f}", "-i", str(video_path),
         "-frames:v", "1", "-vf", "scale=640:-2", str(out_path)],
        capture_output=True, text=True)
    return out_path if r.returncode == 0 and Path(out_path).exists() \
        else None


def _scene_starts(scenes):
    starts, t = [], 0.0
    for scene in scenes:
        starts.append(round(t, 3))
        t += float(scene.get("duration_seconds") or 0)
    return starts, round(t, 3)


def _forced_for(scene, kind, opts):
    """Posição forçada por cena/produção, ou 'off' p/ desligar na cena."""
    raw = (scene or {}).get("placement")
    if raw in (False, "off", "none"):
        return "off"
    if isinstance(raw, str) and raw:
        return raw
    if isinstance(raw, dict):
        value = raw.get(kind) or raw.get("position")
        if value in (False, "off", "none"):
            return "off"
        if value:
            return value
    if kind in ("title", "cta"):
        return opts.get(f"{kind}_position")
    return None


def place_overlays(base_video, scenes, sticker_events=None,
                   retention_plan=None, opening_title="", final_cta="",
                   aspect="16:9", options=None, workdir=None):
    """Posiciona stickers/pop-ups/título/CTA sobre a base montada.

    Extrai 1 frame por cena que tem overlay, analisa a saliência e
    grava a escolha em cada evento/popup (position + placement com
    score/motivo). Devolve relatório com placements, título/CTA e
    validação da zona da legenda. Falha de análise = fallback p/
    posição fixa, nunca derruba a produção."""
    opts = normalize_options(options)
    starts, total = _scene_starts(scenes)
    report = {"enabled": bool(opts["enabled"]), "aspect": aspect,
              "placements": [], "title": None, "cta": None,
              "highlight_placements": {}, "caption_zone": None}
    if not scenes:
        return report

    # elementos a posicionar, em ordem cronológica (continuidade)
    elements = []
    if opening_title:
        elements.append({"kind": "title", "at": 0.2, "scene_index": 0,
                         "text": opening_title, "priority": 0})
    for popup in (retention_plan or {}).get("popups", []):
        if popup.get("kind") in ("hook", "question"):
            elements.append({"kind": "popup", "at": popup["at_seconds"],
                             "scene_index": popup["scene_index"],
                             "text": popup.get("text", ""), "priority": 1,
                             "target": popup})
    for event in sticker_events or []:
        elements.append({"kind": "sticker", "at": event["at_seconds"],
                         "scene_index": event["scene_index"],
                         "size_ratio": event.get("size_ratio"),
                         "priority": 2, "target": event,
                         "forced": event.get("position")
                         if event.get("position_forced") else None,
                         "end": event.get("end_seconds")})
    # destaques de número (cinematic): mesma regra de exibição dele
    try:
        decisions = cinematic.plan_transitions(scenes)
    except Exception:
        decisions = []
    for i, scene in enumerate(scenes):
        labels = cinematic.extract_highlights(scene)
        if not labels:
            continue
        if decisions and not scene.get("highlights") \
                and decisions[i]["overlay"] != "highlight":
            continue
        at = starts[i] + min(3.0, float(
            scene.get("duration_seconds") or 0) * 0.3)
        elements.append({"kind": "number", "at": round(at, 3),
                         "scene_index": i, "text": labels[0],
                         "priority": 1})
    if final_cta and total > 1:
        elements.append({"kind": "cta", "at": max(0.0, total - 1.6),
                         "scene_index": len(scenes) - 1,
                         "text": final_cta, "priority": 0})
    elements.sort(key=lambda e: (e["at"], e["priority"]))

    frames_dir = Path(workdir) / "smart-placement-frames" \
        if workdir else None
    if frames_dir:
        frames_dir.mkdir(parents=True, exist_ok=True)
    analyses = {}

    def analysis_for(scene_index, at):
        if scene_index in analyses:
            return analyses[scene_index]
        analysis = None
        if opts["enabled"] and base_video and Path(base_video).exists():
            try:
                if frames_dir:
                    frame = _extract_frame(
                        base_video, at,
                        frames_dir / f"scene{scene_index:03d}.jpg")
                else:
                    import tempfile
                    tmp = Path(tempfile.mkdtemp()) / "frame.jpg"
                    frame = _extract_frame(base_video, at, tmp)
                if frame:
                    analysis = analyze_image(
                        frame,
                        face_protection=bool(opts.get("face_protection")))
            except Exception:
                analysis = None
        analyses[scene_index] = analysis
        return analysis

    previous, occupied = None, []  # (end, rect)
    caption_checks = []
    for element in elements:
        idx = min(element["scene_index"], len(scenes) - 1)
        scene = scenes[idx]
        forced = element.get("forced") or _forced_for(
            scene, element["kind"], opts)
        if forced == "off":
            choice = choose_position(None, element["kind"], aspect,
                                     options={"enabled": False})
            choice["reason"] = ("desligado na cena (placement=off); "
                                "posição fixa mantida")
        else:
            analysis = analysis_for(idx, element["at"] + 0.4)
            if analysis and opts.get("caption_check"):
                caption_checks.append(
                    analysis["summary"]["caption_zone"])
            live = [rect for end, rect in occupied
                    if end > element["at"]]
            choice = choose_position(
                analysis, element["kind"], aspect,
                size_ratio=element.get("size_ratio"),
                text=element.get("text", ""), previous=previous,
                occupied=live, forced=forced, options=opts)
        end = element.get("end") or (element["at"] + 3.0)
        occupied.append((end, choice["rect"]))
        previous = choice["position"]
        record = {"kind": element["kind"], "scene_index": idx,
                  "at_seconds": element["at"],
                  "position": choice["position"],
                  "rect": [round(v, 4) for v in choice["rect"]],
                  "score": choice["score"],
                  "fallback": choice["fallback"],
                  "reason": choice["reason"]}
        report["placements"].append(record)
        scene.setdefault("placement_plan", []).append(record)
        target = element.get("target")
        if element["kind"] == "sticker" and target is not None:
            target["position"] = choice["position"]
            target["placement"] = record
        elif element["kind"] == "popup" and target is not None:
            target["placement"] = record
        elif element["kind"] == "number":
            report["highlight_placements"][idx] = record
        elif element["kind"] in ("title", "cta"):
            report[element["kind"]] = record
    if caption_checks:
        worst = max(caption_checks, key=lambda c: c["mean_luminance"])
        report["caption_zone"] = {
            **worst, "frames_checked": len(caption_checks),
            "note": "legenda continua na zona segura inferior; só "
                    "validamos contraste/fundo"}
    return report


def write_report(workdir, report):
    """Salva smart-placement.json + .md junto à produção."""
    workdir = Path(workdir)
    workdir.mkdir(parents=True, exist_ok=True)
    json_path = workdir / "smart-placement.json"
    json_path.write_text(json.dumps(report, ensure_ascii=False,
                                    indent=2, default=str),
                         encoding="utf-8")
    lines = ["# Posicionamento inteligente de overlays", "",
             "Saliência clássica (numpy/PIL): desvia de detalhe/"
             "contraste/atenção — não é detecção semântica.", ""]
    if report.get("placements"):
        lines += ["| tempo | elemento | cena | posição | score | motivo |",
                  "|---|---|---|---|---|---|"]
        for p in report["placements"]:
            score = "—" if p["score"] is None else f"{p['score']:.0f}"
            lines.append(
                f"| {p['at_seconds']:.1f}s | {p['kind']} | "
                f"{p['scene_index'] + 1} | {p['position']} | {score} | "
                f"{p['reason']} |")
    else:
        lines.append("Nenhum overlay posicionado nesta produção.")
    caption = report.get("caption_zone")
    if caption:
        lines += ["", "## Zona da legenda", "",
                  f"Luminância média {caption['mean_luminance']}, "
                  f"detalhe {caption['detail']} em "
                  f"{caption['frames_checked']} frame(s): "
                  f"{caption['recommendation']}."]
    md_path = workdir / "smart-placement.md"
    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return json_path, md_path


def capabilities():
    try:
        import cv2  # noqa: F401
        opencv = "presente: Haar de rosto ativo como proteção extra"
    except Exception:
        opencv = ("ausente no venv (verificado 15 dez 2026): saliência "
                  "leve numpy/PIL, sem baixar dependência pesada; Haar "
                  "liga sozinho se o OpenCV entrar no ambiente")
    return {
        "module": "SMART PLACEMENT (posicionamento inteligente de "
                  "overlays)",
        "analysis": "mapa de atenção por cena (gradiente + contraste "
                    "local + saturação + desvio de brilho, numpy/PIL), "
                    "região saliente, área livre escura, contraste do "
                    "fundo por candidato e validação da zona da legenda",
        "scoring": "candidatos (cantos/topo/laterais/áreas seguras "
                   "16:9 e 9:16) pontuados 0-100: evitar região "
                   "saliente/rosto 40, contraste/legibilidade 25, "
                   "distância da legenda 10, equilíbrio 10, "
                   "continuidade entre cenas 15, colisão com overlay "
                   "simultâneo desconta; score/motivo por cena em "
                   "smart-placement.json/.md",
        "applies_to": "stickers, pop-ups de retenção (gancho/pergunta/"
                      "número), título de abertura e CTA; legenda fica "
                      "na zona segura inferior (só contraste validado); "
                      "fallback declarado p/ posição fixa se a análise "
                      "falhar",
        "technology_filter": {
            "opencv": opencv,
            "yolo_ultralytics": "NÃO embutido: AGPL incompatível sem "
                                "licença comercial; adaptador futuro "
                                "opcional e desligado, sem código "
                                "AGPL no repo",
            "sam2": "roadmap: pesado/GPU, desnecessário p/ imagem "
                    "parada com Ken Burns",
            "mediapipe_bytetrack": "roadmap: rastreamento de pessoa "
                                   "não é o caso do vídeo narrado sem "
                                   "personagem",
        },
        "controls": "BEYOND_SMART_PLACEMENT=0 desliga; "
                    "bible_json.smart_placement por produção (bool ou "
                    "dict, incl. title_position/cta_position); "
                    "scene['placement'] força posição, dict por "
                    "elemento ou 'off' desliga na cena; posição de "
                    "sticker forçada na cena é respeitada",
        "limits": [
            "saliência clássica não é detecção semântica: não sabe o "
            "que é um planeta/rosto, sabe onde estão detalhe, "
            "contraste e atenção visual",
            "análise é de 1 frame por cena com overlay (imagem parada "
            "com Ken Burns); objeto que atravessa a tela em clipe "
            "real não é rastreado",
            "sem OpenCV no ambiente não há detecção de rosto "
            "dedicada — o rosto é protegido como região saliente",
        ],
    }
