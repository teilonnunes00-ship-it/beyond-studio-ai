"""Demonstração da biblioteca de efeitos (effects.py).

Gera data/demo-effects.mp4 (6 cenas de climas diferentes, 2,5s cada,
diretor de efeitos + transições do cinematic) e
data/demo-effects-antes-depois.jpg (frame antes/depois por cena).
Uso: .venv/bin/python scripts/demo_effects.py [pasta_de_imagens]
"""
import subprocess, sys, tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.app import cinematic, effects  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
IMG_DIR = Path(sys.argv[1]) if len(sys.argv) > 1 else \
    Path.home() / "workspace/beyond-curios/images"

SCENES = [
    ("suspense", "Um sinal misterioso surge no silencio do espaco"),
    ("cientifica", "O telescopio Webb observou uma galaxia distante"),
    ("descoberta", "Finalmente os cientistas revelam a descoberta"),
    ("acao", "Explosao e velocidade: o foguete acelera"),
    ("contemplativa", "Sozinho, em silencio, contemplando o amanhecer"),
    ("terror", "Terror na escuridao: um fantasma no pesadelo"),
]


def landscape_images():
    found = []
    for path in sorted(IMG_DIR.glob("*.jpg")) + sorted(IMG_DIR.glob("*.png")):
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
    scenes = [{"title": mood, "narration": text, "duration_seconds": 2.5}
              for mood, text in SCENES]
    fx_plan = effects.plan_effects(scenes)
    trans = cinematic.plan_transitions(scenes)
    kind_in = {d["index"]: d["kind"] for d in trans}
    kind_out = {d["index"] - 1: d["kind"] for d in trans if d["index"] > 0}
    out_dir = ROOT / "data"
    out_dir.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        clips, rows = [], []
        for i, (scene, fx) in enumerate(zip(scenes, fx_plan)):
            img = images[i % len(images)]
            clip = tmp / f"scene{i}.mp4"
            cinematic.render_image_clip(
                img, clip, 2.5, "16:9",
                movement=trans[i]["movement"],
                kind_in=kind_in.get(i, "none"),
                kind_out=kind_out.get(i, "none"),
                apply_grade=True,
                effect=(fx["preset"], fx["intensity"]))
            clips.append(clip)
            # antes: frame cru; depois: frame do clipe (meio da cena)
            before = tmp / f"before{i}.jpg"
            after = tmp / f"after{i}.jpg"
            subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(img),
                            "-vf", "scale=640:360:force_original_aspect_"
                            "ratio=increase,crop=640:360",
                            "-frames:v", "1", str(before)], check=True)
            subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", "1.25",
                            "-i", str(clip), "-vf", "scale=640:360",
                            "-frames:v", "1", str(after)], check=True)
            rows.append((scene["title"], fx, before, after))
            print(f"cena {i + 1} {scene['title']}: {fx['preset']} "
                  f"@{fx['intensity']} ({fx['reason']})")
        list_file = tmp / "concat.txt"
        list_file.write_text("".join(f"file '{c}'\n" for c in clips))
        demo = out_dir / "demo-effects.mp4"
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "concat",
                        "-safe", "0", "-i", str(list_file), "-c:v",
                        "libx264", "-preset", "veryfast", "-crf", "20",
                        "-movflags", "+faststart", str(demo)], check=True)
        sheet = Image.new("RGB", (1280, 360 * len(rows) + 30 * len(rows)),
                          "black")
        draw = ImageDraw.Draw(sheet)
        for i, (mood, fx, before, after) in enumerate(rows):
            y = i * 390
            sheet.paste(Image.open(before), (0, y + 30))
            sheet.paste(Image.open(after), (640, y + 30))
            draw.text((8, y + 8),
                      f"{mood} | antes -> depois: {fx['preset']} "
                      f"@{fx['intensity']}", fill="white")
        sheet_path = out_dir / "demo-effects-antes-depois.jpg"
        sheet.save(sheet_path, quality=88)
    print(demo)
    print(sheet_path)


if __name__ == "__main__":
    main()
