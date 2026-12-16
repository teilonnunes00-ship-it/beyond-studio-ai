"""Demonstração da biblioteca de stickers (stickers.py).

Gera data/demo-stickers.mp4 (60s, 1280x720): sticker animado de
interrogação no gancho, pensando no reengate e explosão no impacto
do sinal Wow! (agente de stickers ligado à retenção; teto de
frequência reduzido p/ caber na demo). Créditos CC BY em
data/demo-stickers/creditos-stickers.md.
Uso: .venv/bin/python scripts/demo_stickers.py [pasta_de_imagens]
"""
import subprocess, sys, tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.app import (cinematic, effects, retention, stickers,
                         subtitles)  # noqa: E402
from backend.app.engines import make_audio  # noqa: E402
from backend.app.voice_humanize import read_wav, write_wav  # noqa: E402
from PIL import Image  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
IMG_DIR = Path(sys.argv[1]) if len(sys.argv) > 1 else \
    Path.home() / "workspace/beyond-curios/images"
TITLE = "Are We Alone in the Universe?"

SCENES = [
    {"title": "The Mystery", "sequence_name": "Cap 1 The Mystery",
     "music_mood": "suspense",
     "narration": "Are we alone in the universe? With 6477 confirmed "
                  "planets, somebody should have answered by now."},
    {"title": "The Scale", "sequence_name": "Cap 1 The Mystery",
     "music_mood": "cientifica",
     "narration": "Our galaxy alone holds 200 billion stars, and "
                  "almost every one of them has planets."},
    {"title": "The Chart", "sequence_name": "Cap 1 The Mystery",
     "music_mood": "cientifica",
     "narration": "This chart shows the data curve: discoveries "
                  "doubled every few years since 1995."},
    {"title": "The Silence", "sequence_name": "Cap 1 The Mystery",
     "music_mood": "suspense",
     "narration": "We have listened for decades, across thousands "
                  "of stars, and heard only silence."},
    {"title": "The Listening", "sequence_name": "Cap 1 The Mystery",
     "music_mood": "suspense",
     "narration": "Radio telescopes sweep the sky every night, "
                  "waiting for one artificial signal."},
    {"title": "The Signal", "sequence_name": "Cap 2 The Signal",
     "music_mood": "suspense",
     "narration": "Then, in 1977, the Wow signal arrived: 72 "
                  "seconds that never repeated."},
]


def landscape_images():
    found = []
    for path in sorted(IMG_DIR.glob("*.jpg")) + \
            sorted(IMG_DIR.glob("*.png")):
        try:
            with Image.open(path) as img:
                if img.width >= img.height and img.width >= 800:
                    found.append(path)
        except Exception:
            continue
    return found


def main():
    images = landscape_images()
    if len(images) < len(SCENES):
        raise SystemExit(f"imagens horizontais insuficientes em {IMG_DIR}")
    scenes = [dict(s, duration_seconds=10.0, seed=42 + i)
              for i, s in enumerate(SCENES)]
    cinematic.apply_transition_director(scenes)
    # trecho calmo/expositivo como o que o vidIQ apontou: sem
    # transição forte antes do segmento do sinal, p/ o agente de
    # ritmo inserir o reengate com pergunta
    scenes[3]["transition_in"] = "dissolve"
    scenes[4]["transition_in"] = "dissolve"
    fx_plan = effects.plan_effects(scenes)
    plan = retention.apply_retention(scenes, title=TITLE,
                                     fx_plan=fx_plan)
    print("QC de retenção:", plan["qc"])
    for correction in plan["corrections"]:
        print(" -", correction)
    for issue in plan["issues"]:
        print(" !", issue)
    out_dir = ROOT / "data"
    out_dir.mkdir(exist_ok=True)
    retention.write_report(out_dir / "demo-stickers", plan)
    stk_plan = stickers.apply_stickers(
        scenes, plan, {"min_gap_seconds": 4}, title=TITLE)
    stickers.write_credits(out_dir / "demo-stickers", stk_plan)
    for event in stk_plan["events"]:
        print(f"sticker {event['at_seconds']:.1f}s {event['sticker']} "
              f"({event['reason']})")
    print(stk_plan["credits"]["text_block"])
    trans = cinematic.plan_transitions(scenes)
    kind_in = {d["index"]: d["kind"] for d in trans}
    kind_out = {d["index"] - 1: d["kind"] for d in trans
                if d["index"] > 0}
    for event in plan["inserted"]:
        idx = event.get("before_scene", event["scene_index"])
        if scenes[idx].get("transition_in"):
            kind_in[idx] = scenes[idx]["transition_in"]
            kind_out[idx - 1] = scenes[idx]["transition_in"]
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        clips = []
        for i, scene in enumerate(scenes):
            img = images[i % len(images)]
            silent = tmp / f"scene{i}.mp4"
            cinematic.render_image_clip(
                img, silent, 10.0, "16:9",
                movement=scene["movement"],
                kind_in=kind_in.get(i, "none"),
                kind_out=kind_out.get(i, "none"),
                apply_grade=True,
                movement_intensity=scene["movement_intensity"],
                effect=(fx_plan[i]["preset"], fx_plan[i]["intensity"]))
            audio, _voice = make_audio(
                dict(scene, voice="en_us_michael"), 10.0,
                tmp / f"scene{i}.wav")
            clip = tmp / f"clip{i}.mp4"
            subprocess.run(
                ["ffmpeg", "-y", "-v", "error", "-i", str(silent),
                 "-i", str(audio), "-map", "0:v", "-map", "1:a",
                 "-t", "10", "-c:v", "copy", "-c:a", "aac",
                 "-b:a", "160k", str(clip)], check=True)
            clips.append(clip)
            print(f"cena {i + 1} {scene['title']}: "
                  f"{scene['movement']}@{scene['movement_intensity']} "
                  f"efeito {fx_plan[i]['preset']}")
        list_file = tmp / "concat.txt"
        list_file.write_text("".join(f"file '{c}'\n" for c in clips))
        base = tmp / "base.mp4"
        subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe",
             "0", "-i", str(list_file), "-c:v", "libx264", "-preset",
             "veryfast", "-crf", "20", "-c:a", "aac", "-b:a", "160k",
             str(base)], check=True)
        # impactos (boom do gancho + sting do reengate) + whooshes
        wav = tmp / "audio.wav"
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(base),
                        "-vn", "-ar", "44100", str(wav)], check=True)
        samples, sr = read_wav(wav)
        if samples.ndim == 1:
            import numpy as np
            samples = np.stack([samples, samples], axis=1)
        mixed = cinematic.add_whooshes(
            samples, [d["at_seconds"] for d in trans if d.get("whoosh")],
            sr=sr)
        mixed = retention.add_impacts(mixed, plan["audio_impacts"],
                                      sr=sr)
        write_wav(wav, mixed, sr)
        remux = tmp / "remux.mp4"
        subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-i", str(base), "-i",
             str(wav), "-map", "0:v", "-map", "1:a", "-c:v", "copy",
             "-c:a", "aac", "-b:a", "160k", "-shortest", str(remux)],
            check=True)
        # legenda + pop-ups (gancho/pergunta no topo, número destaque)
        overlay, _ = cinematic.overlay_events(scenes)
        ret_overlay, _ = retention.overlay_events(scenes, plan)
        ass = tmp / "legendas.ass"
        ass.write_text(subtitles.build_ass(
            scenes, subtitles.default_style(), [],
            aspect="16:9", opening_title="", final_cta="",
            overlay_events=overlay + ret_overlay,
            overlay_style_lines=cinematic.overlay_style_lines(1280)
            + retention.overlay_style_lines(1280)), encoding="utf-8")
        with_stickers = tmp / "stickers.mp4"
        stickers.apply_overlays(remux, with_stickers,
                                stk_plan["events"], 1280, 720)
        demo = out_dir / "demo-stickers.mp4"
        subtitles.burn_ass(with_stickers, ass, demo)
    print(demo)


if __name__ == "__main__":
    main()
