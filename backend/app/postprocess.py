"""Pós-produção opcional: upscale (Real-ESRGAN) e interpolação (RIFE).

Mesmo padrão de TTS_COMMAND/MUSIC_COMMAND: comando configurável por env,
desativado por padrão, placeholders {in_file} {out_file}. Se o comando
falhar, o vídeo original é mantido e o problema é registrado — nunca
perdemos a produção por causa do pós-processamento.

Exemplos (ajuste aos binários da sua instalação):
  UPSCALE_COMMAND=/opt/realesrgan/realesrgan-ncnn-vulkan -i {in_file} -o {out_file} -n realesrgan-x4plus
  INTERPOLATE_COMMAND=python /opt/rife/inference_video.py --video {in_file} --output {out_file}
"""
import os, subprocess
from pathlib import Path


def _apply(command_env, in_path: Path, suffix):
    cmd_template = os.getenv(command_env, "")
    if not cmd_template:
        return in_path, None
    out_path = in_path.with_name(in_path.stem + suffix + in_path.suffix)
    cmd = cmd_template.format(in_file=str(in_path), out_file=str(out_path))
    try:
        r = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=3600)
    except Exception as e:
        return in_path, f"{command_env} falhou ({e}); mantido o vídeo original"
    if r.returncode != 0 or not out_path.exists():
        return in_path, (f"{command_env} retornou {r.returncode}; "
                         f"mantido o vídeo original. {r.stderr[-300:]}")
    return out_path, f"{command_env} aplicado -> {out_path.name}"


def apply_postprocess(video_path):
    """Aplica interpolação e depois upscale (ordem barata->cara)."""
    path, notes = Path(video_path), []
    for env, suffix in (("INTERPOLATE_COMMAND", "_rife"), ("UPSCALE_COMMAND", "_upscaled")):
        path, note = _apply(env, path, suffix)
        if note:
            notes.append(note)
    return path, notes
