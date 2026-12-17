"""TTS Kokoro-82M pt-BR (Apache-2.0), CPU.
Uso: tts_kokoro.py <text_file> <out_wav> <voice> [duration_seconds]
Vozes pt-BR do Kokoro: pf_dora (feminina), pm_alex (masculina), pm_santa (masculina grave).
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# Narradores padrão (17 dez 2026): masculino emocional am_michael p/
# ciência, feminina af_heart p/ mistério/emoção (pt-BR: pm_alex/pf_dora).
VOICE_MAP = [("af_heart", "af_heart"), ("pf_dora", "pf_dora"),
             ("pm_alex", "pm_alex"), ("feminino", "af_heart"),
             ("af_bella", "af_bella"), ("michael", "am_michael"), ("en_us", "am_michael"),
             ("en-us", "am_michael"), ("english", "am_michael"),
             ("feminin", "pf_dora"), ("lia", "pf_dora"), ("dora", "pf_dora"),
             ("brasa", "pm_santa"), ("grave", "pm_santa"), ("santa", "pm_santa")]

def main():
    text_file, out_file, voice = sys.argv[1], sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else ""
    duration = float(sys.argv[4]) if len(sys.argv) > 4 else 0
    text = Path(text_file).read_text(encoding="utf-8").strip()
    kokoro_voice = next((v for k, v in VOICE_MAP if k in voice.lower()), "pm_alex")
    # ajusta a velocidade para a fala caber na duração da cena (~14 caracteres/s)
    speed = 1.0
    if duration > 0:
        estimated = len(text) / 14.0
        speed = max(0.85, min(1.35, estimated / max(1.0, duration - 0.6)))
    from kokoro_onnx import Kokoro
    import soundfile as sf
    kokoro = Kokoro(str(ROOT / "models" / "kokoro-v1.0.onnx"),
                    str(ROOT / "models" / "voices-v1.0.bin"))
    lang = "en-us" if kokoro_voice.startswith(("am_", "af_")) else "pt-br"
    samples, sr = kokoro.create(text, voice=kokoro_voice, speed=speed, lang=lang)
    sf.write(out_file, samples, sr)

if __name__ == "__main__":
    main()
