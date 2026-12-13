"""Editor de timeline: troca de cena por vídeo de banco livre.

Fluxo (pedido do usuário): vídeo gerado → selecionar cena na timeline →
buscar vídeo em banco livre → definir ponto de início do recorte (in-point)
e duração da cena substituta → pré-visualizar → substituir → re-renderizar
mantendo narração/trilha da produção (áudio original da cena, ajustado à
nova duração) e legendas deslocadas conforme o novo timing. A cena
original fica guardada (backup) para desfazer.

Comportamento de sincronia quando a duração muda:
- A cena nova entra com exatamente a duração definida; cenas seguintes
  deslocam (legendas SRT recalculadas pelos novos timings).
- O áudio da cena substituída é o áudio ORIGINAL da cena (narração+trilha
  já mixados no clipe): se a cena nova for mais longa, silêncio completa o
  fim; se for mais curta, o áudio é cortado — por isso o ideal é duração
  >= narração. O áudio do vídeo de banco é sempre removido.
"""
import json, subprocess, threading
from pathlib import Path
from . import config, db, pipeline, stock
from .engines import SIZES

_executor_lock = threading.Lock()
_editing = set()

MIN_DURATION, MAX_DURATION = 1.0, 30.0


def timeline(pid):
    """Cenas com timings acumulados para a timeline do editor."""
    scenes = db.q("SELECT * FROM scenes WHERE production_id=? ORDER BY idx", (pid,))
    out, t = [], 0.0
    for s in scenes:
        dur = float(s["duration_seconds"] or 0)
        out.append({
            "scene_id": s["id"], "idx": s["idx"], "title": s["title"],
            "location": s["location"], "status": s["status"],
            "start": round(t, 3), "end": round(t + dur, 3), "duration": dur,
            "prompt": s["prompt"], "dialogue": s["dialogue"],
            "narration": s["narration"],
            "origin": s.get("origin") or "generated",
            "origin_meta": db.loads(s.get("origin_meta"), None),
            "can_restore": bool(s.get("backup_clip_path")),
            "keyframe_url": f"/api/productions/{pid}/scenes/{s['id']}/keyframe"
                            if s.get("keyframe_path") else None,
        })
        t += dur
    return {"production_id": pid, "total_duration": round(t, 3), "scenes": out}


def shifted_srt(scenes):
    """SRT recalculado pelos timings atuais (legendas deslocam com a troca)."""
    return pipeline.make_srt(scenes)


def _probe_duration(path):
    r = subprocess.run([config.FFPROBE, "-v", "quiet", "-print_format", "json",
                        "-show_format", str(path)], capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"ffprobe falhou em {path}: {r.stderr[-300:]}")
    return float(json.loads(r.stdout)["format"]["duration"])


def trim_stock_clip(source: Path, in_point: float, duration: float, aspect: str,
                    out_path: Path, audio_from: Path = None):
    """Recorta [in_point, in_point+duration] do vídeo de banco, adapta ao
    formato da produção (crop central + escala, 30fps) e troca o áudio pelo
    áudio original da cena (pad/trim para a nova duração) ou silêncio."""
    if not (MIN_DURATION <= duration <= MAX_DURATION):
        raise ValueError(f"Duração deve ficar entre {MIN_DURATION} e {MAX_DURATION}s")
    if in_point < 0:
        raise ValueError("Ponto de início não pode ser negativo")
    src_dur = _probe_duration(source)
    if in_point >= src_dur:
        raise ValueError(f"Ponto de início {in_point}s além do fim do vídeo ({src_dur:.1f}s)")
    duration = min(duration, src_dur - in_point)
    w, h = SIZES.get(aspect, SIZES["9:16"])
    vf = (f"scale={w}:{h}:force_original_aspect_ratio=increase,"
          f"crop={w}:{h},fps=30,format=yuv420p")
    cmd = [config.FFMPEG, "-y", "-ss", str(in_point), "-t", str(duration),
           "-i", str(source)]
    if audio_from and Path(audio_from).exists():
        # áudio original da cena: completa com silêncio ou corta p/ nova duração
        cmd += ["-i", str(audio_from),
                "-filter_complex",
                f"[0:v]{vf}[v];[1:a]apad,atrim=0:{duration},asetpts=PTS-STARTPTS[a]",
                "-map", "[v]", "-map", "[a]"]
    else:
        cmd += ["-f", "lavfi", "-t", str(duration),
                "-i", "anullsrc=channel_layout=stereo:sample_rate=48000",
                "-filter_complex", f"[0:v]{vf}[v]",
                "-map", "[v]", "-map", "1:a"]
    cmd += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
            "-c:a", "aac", "-b:a", "160k", "-t", str(duration),
            "-movflags", "+faststart", str(out_path)]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0 or not out_path.exists():
        raise RuntimeError(f"Recorte FFmpeg falhou: {r.stderr[-800:]}")
    return out_path, duration


def _rerender(pid, prod):
    """Re-monta o final com os clipes/timings atuais e atualiza QC/duração."""
    output, srt = pipeline.assemble(pid, prod)
    scenes = db.q("SELECT * FROM scenes WHERE production_id=? ORDER BY idx", (pid,))
    total = sum(float(s["duration_seconds"] or 0) for s in scenes)
    prod = dict(prod, duration_seconds=int(round(total)))
    qc = pipeline.quality_control(pid, prod, output)
    db.update("productions", pid, {
        "status": "done", "stage": "Vídeo pronto (editado)", "progress": 100,
        "duration_seconds": prod["duration_seconds"],
        "output_path": str(output), "srt_path": str(srt),
        "qc_json": db.dumps(qc), "error": None, "updated_at": db.now()})
    return output, qc


def replace_scene(pid, scene_id, video_url=None, in_point=0.0, duration=5.0,
                  meta=None, local_path=None):
    """Substitui a cena por recorte de vídeo de banco e re-renderiza.

    video_url: URL pública do banco (download com cache). local_path: uso
    interno/testes com arquivo já baixado. meta: {title, creator, license,
    source, page} para atribuição no diário.
    """
    prod = db.one("SELECT * FROM productions WHERE id=?", (pid,))
    scene = db.one("SELECT * FROM scenes WHERE id=? AND production_id=?", (scene_id, pid))
    if not prod or not scene:
        raise ValueError("Produção ou cena não encontrada")
    if not scene.get("clip_path") or not Path(scene["clip_path"]).exists():
        raise ValueError("Cena ainda não tem clipe gerado para substituir")
    meta = meta or {}
    db.event(pid, "Editor",
             f"Substituindo cena {scene['idx']+1} por vídeo de banco "
             f"({meta.get('source', 'banco livre')}): recorte a partir de "
             f"{in_point}s, duração {duration}s.")
    if local_path:
        source = Path(local_path)
    else:
        suffix = Path((video_url or "").split("?")[0]).suffix.lower()
        if suffix not in (".mp4", ".webm", ".ogv", ".mov", ".m4v"):
            suffix = ".mp4"
        source = stock.download_video_cached(video_url, suffix)
    workdir = config.STORAGE_DIR / pid
    workdir.mkdir(parents=True, exist_ok=True)
    out_clip = workdir / f"scene-{scene['idx']:03d}-stock.mp4"
    # backup só na primeira troca: desfazer sempre volta à cena ORIGINAL
    backup = {}
    if not scene.get("backup_clip_path"):
        backup = {"backup_clip_path": scene["clip_path"],
                  "backup_duration": scene["duration_seconds"],
                  "backup_origin": scene.get("origin") or "generated"}
    _, real_duration = trim_stock_clip(
        source, float(in_point), float(duration), prod["aspect"], out_clip,
        audio_from=Path(scene["backup_clip_path"] or scene["clip_path"]))
    origin_meta = {**meta, "url": video_url or str(source),
                   "in_point": float(in_point), "duration": real_duration}
    db.update("scenes", scene_id, {
        **backup, "clip_path": str(out_clip),
        "duration_seconds": real_duration, "origin": "stock_video",
        "origin_meta": db.dumps(origin_meta), "status": "done", "error": None})
    db.event(pid, "Editor",
             f"Cena {scene['idx']+1} agora é vídeo de banco: "
             f"\"{meta.get('title', 'sem título')}\" de {meta.get('creator', '?')} "
             f"({meta.get('license', 'licença na página')}, {meta.get('source', '')} "
             f"{meta.get('page', '')}). Áudio original mantido; legendas deslocadas.")
    output, qc = _rerender(pid, prod)
    db.event(pid, "Editor",
             f"Re-render concluído: {qc['duration_seconds']}s, "
             f"{qc['width']}×{qc['height']}, áudio: {'sim' if qc['has_audio'] else 'não'}.")
    return {"scene_id": scene_id, "idx": scene["idx"], "duration": real_duration,
            "output_path": str(output), "qc": qc, "timeline": timeline(pid)}


def restore_scene(pid, scene_id):
    """Desfaz a substituição: volta clipe/duração originais e re-renderiza."""
    prod = db.one("SELECT * FROM productions WHERE id=?", (pid,))
    scene = db.one("SELECT * FROM scenes WHERE id=? AND production_id=?", (scene_id, pid))
    if not prod or not scene:
        raise ValueError("Produção ou cena não encontrada")
    if not scene.get("backup_clip_path"):
        raise ValueError("Esta cena não tem substituição para desfazer")
    db.update("scenes", scene_id, {
        "clip_path": scene["backup_clip_path"],
        "duration_seconds": scene["backup_duration"],
        "origin": scene.get("backup_origin") or "generated",
        "origin_meta": None, "backup_clip_path": None,
        "backup_duration": None, "backup_origin": None, "status": "done"})
    db.event(pid, "Editor", f"Cena {scene['idx']+1} restaurada para o clipe original.")
    output, qc = _rerender(pid, prod)
    return {"scene_id": scene_id, "idx": scene["idx"],
            "output_path": str(output), "qc": qc, "timeline": timeline(pid)}


def enqueue_edit(pid, fn, *args, **kwargs):
    """Edição assíncrona (download+recorte+render) com progresso no diário."""
    with _executor_lock:
        if pid in _editing:
            return False
        _editing.add(pid)

    def _run():
        try:
            db.update("productions", pid, {"status": "running", "progress": 90,
                      "stage": "Editor substituindo cena…", "updated_at": db.now()})
            fn(pid, *args, **kwargs)
        except Exception as e:
            db.update("productions", pid, {"status": "done", "progress": 100,
                      "stage": "Vídeo pronto", "error": f"Edição falhou: {e}"[:500],
                      "updated_at": db.now()})
            db.event(pid, "Editor", f"Substituição falhou: {e}")
        finally:
            with _executor_lock:
                _editing.discard(pid)

    threading.Thread(target=_run, daemon=True, name=f"beyond-edit-{pid[:6]}").start()
    return True


def rerender_only(pid):
    """Re-monta o final com o estilo de legenda/textos atuais (sem trocar
    cena): assemble() concatena a base e queima o ASS novo."""
    prod = db.one("SELECT * FROM productions WHERE id=?", (pid,))
    if not prod:
        raise ValueError("Produção não encontrada")
    output, qc = _rerender(pid, prod)
    db.event(pid, "Editor",
             f"Legendas/textos re-renderizados: {qc['duration_seconds']}s, "
             f"{qc['width']}×{qc['height']}.")
    return {"output_path": str(output), "qc": qc, "timeline": timeline(pid)}
