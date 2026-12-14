"""ACE-Step (música por IA) — adapter OPT-IN p/ rodar no Pod GPU.

Estado honesto: o ACE-Step NÃO está instalado nesta máquina e nada
aqui baixa modelo nem liga GPU. Este módulo só sabe CHAMAR um
ACE-Step já instalado/servido no Pod (quando a GPU estiver ligada
por decisão do Teilon) e validar o áudio que volta. A licença do
modelo/pesos deve ser verificada no setup do Pod — não é afirmada
aqui. Sem configuração, com timeout ou com saída inválida, retorna
None e a orquestra procedural assume (fallback, custo US$0).

Como ligar (no Pod, depois de instalar/servir o ACE-Step lá):
  BEYOND_MUSIC_ENGINE=ace-step          # opt-in; padrão = orchestra
  # caminho A — endpoint HTTP (wrapper no Pod):
  BEYOND_ACE_STEP_URL=https://<pod>-<porta>.proxy.runpod.net
  # caminho B — comando local no Pod:
  BEYOND_ACE_STEP_CMD="python /opt/ace-step/generate.py {prompt_file} {out_file} {duration}"
  BEYOND_ACE_STEP_TIMEOUT=600           # segundos (padrão 600)

Contrato do endpoint (wrapper simples no Pod, porque a API do
ACE-Step varia por instalação): POST {URL}/generate com JSON
{prompt, negative_prompt, duration_seconds, instrumental, lyrics,
seed, mood, intensity}; resposta aceita: bytes de áudio
(audio/*), ou JSON com um destes campos: audio_base64, audio_url/
url (absoluta ou relativa à base). Contrato do comando: recebe os
placeholders {prompt_file} (JSON com o mesmo payload), {out_file},
{duration}, {mood}, {seed}, {intensity} e deve gravar o áudio em
{out_file}. Em ambos, a saída é validada (decodifica, tem duração
e não é silêncio) e convertida p/ WAV se vier em outro formato.

Cache: mesma cama (clima+prompt+duração+seed) não é regerada cena a
cena — arquivo validado fica em BEYOND_ACE_STEP_CACHE_DIR ou
DATA_DIR/ace_step_cache. A chave inclui hash da configuração
(URL/comando), então trocar o endpoint não reaproveita cama velha.
"""
import base64
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from urllib.parse import urljoin

import httpx
import numpy as np

from . import config
from .voice_humanize import read_wav

# Climas da orquestra (orchestra.MOODS) -> descrição musical p/ prompt.
# Sem importar orchestra (evita ciclo): as chaves espelham as de lá e
# clima desconhecido cai no documentário neutro.
_MOOD_PROMPTS = {
    "terror_suspense": (
        "dark horror ambient, low dissonant drones, slow minor strings, "
        "sparse eerie piano notes, deep tension, no jump scares"),
    "epico_espacial": (
        "epic cinematic space orchestral, soaring strings, warm brass, "
        "vast sense of wonder and scale, slow majestic build"),
    "calmo_natureza": (
        "calm ambient nature music, soft piano, gentle warm pads, "
        "peaceful and serene, slow breathing chords"),
    "alegre": (
        "bright cheerful acoustic music, sunny major key, light "
        "plucked strings and piano, joyful but gentle"),
    "triste_emocional": (
        "sad emotional piano and slow strings, melancholic minor key, "
        "tender and reflective"),
    "misterioso": (
        "mysterious cinematic ambient, enigmatic minor pads, sparse "
        "piano, quiet curiosity and suspense"),
    "acao": (
        "intense cinematic action score, driving strings, powerful "
        "low brass, urgent energy"),
    "romantico": (
        "romantic gentle piano and warm strings, tender major key, "
        "intimate and heartfelt"),
    "documentario_neutro": (
        "neutral documentary background music, soft piano and warm "
        "ambient pads, calm, curious, unobtrusive"),
}
_LEGACY_MOODS = {"contemplativo": "calmo_natureza", "tenso": "misterioso",
                 "esperançoso": "epico_espacial",
                 "esperancoso": "epico_espacial",
                 "melancólico": "triste_emocional",
                 "melancolico": "triste_emocional"}
# Climas em que batida estraga a cama mesmo fora do modo ambiente.
_NO_BEAT_MOODS = {"documentario_neutro", "calmo_natureza",
                  "terror_suspense", "misterioso", "triste_emocional"}


def _env(name):
    return (os.environ.get(name) or "").strip()


def _timeout():
    try:
        value = float(_env("BEYOND_ACE_STEP_TIMEOUT") or 600)
    except ValueError:
        value = 600.0
    return max(5.0, min(value, 3600.0))


def configured_via():
    """'url', 'cmd' ou None — como o ACE-Step foi apontado no env."""
    if _env("BEYOND_ACE_STEP_URL"):
        return "url"
    if _env("BEYOND_ACE_STEP_CMD"):
        return "cmd"
    return None


def is_configured():
    return configured_via() is not None


def capabilities(probe=False):
    """Capacidades honestas, sem fingir instalação nem licença.

    ``configured`` = env aponta p/ um ACE-Step no Pod; não prova que
    ele responde. ``probe=True`` faz um GET curto (3s) na URL e
    preenche ``reachable`` (None sem probe/sem URL)."""
    via = configured_via()
    reachable = None
    if probe and via == "url":
        try:
            r = httpx.get(_env("BEYOND_ACE_STEP_URL").rstrip("/") + "/",
                          timeout=3.0, trust_env=False)
            reachable = r.status_code < 500
        except Exception:
            reachable = False
    return {
        "engine": "ace-step",
        "configured": via is not None,
        "configured_via": via,
        "reachable": reachable,
        "installed_locally": False,
        "runs_on": "Pod GPU (quando ligada e com ACE-Step servido lá)",
        "license": "a verificar no setup do Pod (não confirmada aqui)",
        "opt_in_env": "BEYOND_MUSIC_ENGINE=ace-step",
        "config_env": ["BEYOND_ACE_STEP_URL", "BEYOND_ACE_STEP_CMD",
                       "BEYOND_ACE_STEP_TIMEOUT"],
        "timeout_seconds": _timeout(),
        "fallback": "orquestra procedural (sem GPU, custo US$0)",
        "note": ("adapter pronto; nenhum modelo é baixado e nenhuma "
                 "GPU é ligada por este código"),
    }


def normalize_mood(mood):
    mood = _LEGACY_MOODS.get(mood, mood)
    return mood if mood in _MOOD_PROMPTS else "documentario_neutro"


def build_prompt(mood, duration, intensity=0.7, ambient=False):
    """Prompt musical pelo clima da orquestra.

    Sempre instrumental, sem voz/letra (cama sob narração). Em
    documentário/ambiente — ou nos climas de cama — sem batida, sem
    bateria, sem percussão: pads e notas esparsas que respiram sob a
    voz. Intensidade vira linguagem de energia, não número solto."""
    mood = normalize_mood(mood)
    duration = max(2.0, min(float(duration or 0), 240.0))
    intensity = max(0.0, min(float(intensity if intensity is not None
                                     else 0.7), 1.0))
    no_beat = bool(ambient) or mood in _NO_BEAT_MOODS
    energy = ("very soft and restrained" if intensity < 0.4 else
              "moderate, present but under narration" if intensity < 0.75
              else "full and swelling at the peak, still under narration")
    parts = [_MOOD_PROMPTS[mood], "instrumental only, no vocals, no lyrics",
             f"energy: {energy}",
             "background bed for spoken narration, smooth fades in and out",
             f"about {duration:.0f} seconds"]
    if no_beat:
        parts.append("ambient, no beat, no drums, no percussion, "
                     "long breathing chords, sparse notes")
    negative = "vocals, singing, lyrics, speech"
    if no_beat:
        negative += ", drums, beat, percussion, EDM, dance rhythm"
    return {"prompt": ", ".join(parts),
            "negative_prompt": negative,
            "mood": mood,
            "duration_seconds": round(duration, 2),
            "intensity": round(intensity, 2),
            "ambient_no_beat": no_beat,
            "instrumental": True,
            "lyrics": ""}


def _validate_audio(path):
    """(ok, motivo, duração): decodifica, tem duração, não é silêncio."""
    path = Path(path)
    if not path.exists() or path.stat().st_size < 1024:
        return False, "arquivo ausente ou pequeno demais", 0.0
    try:
        data, sr = read_wav(path)
        duration = len(data) / float(sr)
        rms = float(np.sqrt(np.mean(np.asarray(data, dtype=np.float64) ** 2)))
    except Exception:
        # não é WAV PCM legível: tenta ffprobe (mp3/flac/ogg do Pod)
        try:
            r = subprocess.run(
                [config.FFPROBE, "-v", "error", "-show_entries",
                 "format=duration", "-of", "csv=p=0", str(path)],
                capture_output=True, text=True, timeout=30)
            duration = float(r.stdout.strip() or 0)
            rms = 1.0  # silêncio é checado depois da conversão p/ WAV
        except Exception:
            return False, "áudio não decodifica", 0.0
    if duration < 1.0:
        return False, f"duração curta demais ({duration:.2f}s)", duration
    if rms < 1e-4:
        return False, "áudio em silêncio", duration
    return True, "", duration


def _to_wav(src, out_path):
    """Garante WAV PCM em out_path (converte via ffmpeg se preciso)."""
    src, out_path = Path(src), Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        read_wav(src)
        if src.resolve() != out_path.resolve():
            shutil.copyfile(src, out_path)
        return out_path
    except Exception:
        pass
    subprocess.run([config.FFMPEG, "-y", "-v", "error", "-i", str(src),
                    "-ar", "44100", str(out_path)],
                   check=True, capture_output=True, text=True, timeout=120)
    return out_path


def _cache_path(payload, seed):
    cache_dir = Path(_env("BEYOND_ACE_STEP_CACHE_DIR")
                     or (config.DATA_DIR / "ace_step_cache"))
    config_id = _env("BEYOND_ACE_STEP_URL") or _env("BEYOND_ACE_STEP_CMD")
    key_src = json.dumps({**payload, "seed": seed,
                          "config": hashlib.sha256(
                              config_id.encode()).hexdigest()[:12]},
                         sort_keys=True)
    key = hashlib.sha256(key_src.encode()).hexdigest()[:24]
    return cache_dir / f"ace_{payload['mood']}_{key}.wav"


def _run_command(payload, seed, raw_out):
    """Comando do Pod: placeholders {prompt_file} {out_file} {duration}
    {mood} {seed} {intensity}. Env é do operador (mesmo padrão de
    TTS_COMMAND/MUSIC_COMMAND)."""
    template = _env("BEYOND_ACE_STEP_CMD")
    with tempfile.TemporaryDirectory() as tmp:
        prompt_file = Path(tmp) / "ace_prompt.json"
        prompt_file.write_text(json.dumps({**payload, "seed": seed},
                                          ensure_ascii=False),
                               encoding="utf-8")
        cmd = template.format(prompt_file=str(prompt_file),
                              out_file=str(raw_out),
                              duration=payload["duration_seconds"],
                              mood=payload["mood"], seed=seed,
                              intensity=payload["intensity"])
        r = subprocess.run(cmd, shell=True, capture_output=True,
                           text=True, timeout=_timeout())
        if r.returncode != 0:
            raise RuntimeError(
                f"comando ACE-Step falhou ({r.returncode}): "
                f"{(r.stderr or r.stdout)[-300:]}")


def _run_url(payload, seed, raw_out):
    """POST {URL}/generate; aceita bytes de áudio ou JSON com
    audio_base64 / audio_url / url (ver contrato no topo)."""
    base = _env("BEYOND_ACE_STEP_URL").rstrip("/")
    trust_env = not any(h in base for h in
                        ("127.0.0.1", "localhost", "proxy.runpod.net"))
    with httpx.Client(trust_env=trust_env, timeout=_timeout()) as client:
        r = client.post(base + "/generate", json={**payload, "seed": seed})
        r.raise_for_status()
        ctype = (r.headers.get("content-type") or "").lower()
        if ctype.startswith("audio/") or "octet-stream" in ctype:
            Path(raw_out).write_bytes(r.content)
            return
        data = r.json()
        if data.get("audio_base64"):
            Path(raw_out).write_bytes(base64.b64decode(data["audio_base64"]))
            return
        audio_url = data.get("audio_url") or data.get("url")
        if audio_url:
            got = client.get(urljoin(base + "/", audio_url))
            got.raise_for_status()
            Path(raw_out).write_bytes(got.content)
            return
    raise RuntimeError("resposta do ACE-Step sem áudio "
                       "(esperado bytes, audio_base64 ou audio_url)")


def generate_track(mood, duration, out_path, intensity=0.7,
                   ambient=False, seed=42):
    """Gera a cama via ACE-Step. Devolve (Path|None, meta).

    Qualquer falha — não configurado, timeout, erro do endpoint/
    comando, saída inválida — devolve (None, meta com o motivo) p/
    a orquestra cair p/ a composição procedural. Nunca levanta."""
    payload = build_prompt(mood, duration, intensity=intensity,
                           ambient=ambient)
    meta = {"source": "ace_step", "engine": "ace-step",
            "mood": payload["mood"], "prompt": payload["prompt"],
            "negative_prompt": payload["negative_prompt"],
            "duration_seconds": payload["duration_seconds"],
            "ambient_no_beat": payload["ambient_no_beat"],
            "instrumental": True, "seed": seed,
            "configured_via": configured_via(),
            "license": "a verificar no setup do Pod (não confirmada)",
            "creator": "ACE-Step no Pod GPU (adapter Beyond)",
            "title": f"Cama ACE-Step — {payload['mood']}"}
    if not is_configured():
        return None, {**meta, "error": "ACE-Step não configurado "
                                       "(BEYOND_ACE_STEP_URL/CMD ausentes)"}
    out_path = Path(out_path)
    try:
        cache = _cache_path(payload, seed)
        if cache.exists() and _validate_audio(cache)[0]:
            _to_wav(cache, out_path)
            return out_path, {**meta, "cached": True, "path": str(out_path)}
        with tempfile.TemporaryDirectory() as tmp:
            raw = Path(tmp) / "ace_raw.bin"
            if configured_via() == "url":
                _run_url(payload, seed, raw)
            else:
                # comando grava direto num .wav temporário conhecido
                raw = Path(tmp) / "ace_raw.wav"
                _run_command(payload, seed, raw)
            ok, why, got_duration = _validate_audio(raw)
            if not ok:
                return None, {**meta, "error": f"saída inválida: {why}"}
            _to_wav(raw, out_path)
        ok, why, got_duration = _validate_audio(out_path)
        if not ok:
            return None, {**meta, "error": f"saída inválida: {why}"}
        try:  # cache é enfeite: falha ao guardar não derruba a cama
            cache.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(out_path, cache)
        except Exception:
            pass
        return out_path, {**meta, "cached": False,
                          "got_duration_seconds": round(got_duration, 2),
                          "path": str(out_path)}
    except Exception as exc:  # timeout, rede, comando, conversão...
        return None, {**meta, "error": f"{type(exc).__name__}: {exc}"[:400]}


def generate(mood, duration, out_path, intensity=0.7, ambient=False,
             seed=42):
    """Path do WAV gerado, ou None em qualquer falha (fallback)."""
    path, _meta = generate_track(mood, duration, out_path,
                                 intensity=intensity, ambient=ambient,
                                 seed=seed)
    return path
