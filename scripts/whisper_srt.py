"""Legendas automáticas com Whisper (MIT) via faster-whisper, CPU int8.
Uso: whisper_srt.py <audio_ou_video> <out_srt> [modelo=tiny|base|small]
"""
import subprocess, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

def ts(seconds):
    ms = int(round(seconds * 1000))
    h, ms = divmod(ms, 3600000); m, ms = divmod(ms, 60000); s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"

def main():
    src, out = sys.argv[1], sys.argv[2]
    model_name = sys.argv[3] if len(sys.argv) > 3 else "base"
    with tempfile.TemporaryDirectory() as tmp:
        wav = str(Path(tmp) / "audio16k.wav")
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", src,
                        "-ar", "16000", "-ac", "1", wav], check=True)
        import soundfile as sf
        audio, _ = sf.read(wav, dtype="float32")
    from faster_whisper import WhisperModel
    model = WhisperModel(model_name, device="cpu", compute_type="int8",
                         download_root=str(ROOT / "models" / "whisper"))
    segments, _info = model.transcribe(audio, language="pt", vad_filter=True)
    lines = []
    for i, seg in enumerate(segments, 1):
        text = seg.text.strip()
        if text:
            lines.append(f"{i}\n{ts(seg.start)} --> {ts(seg.end)}\n{text}\n")
    Path(out).write_text("\n".join(lines), encoding="utf-8")
    print(f"{len(lines)} legendas -> {out}")

if __name__ == "__main__":
    main()
