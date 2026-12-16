"""Demonstração do posicionamento inteligente (smart_placement.py).

Gera data/demo-smart-placement.mp4 (24s, 1280x720): as MESMAS 3 cenas
duas vezes — primeiro com posição fixa (sticker no topo-direito,
pergunta no topo-centro, caindo sobre o objeto principal) e depois
com o posicionamento inteligente desviando pela saliência do frame.
As cenas são escolhidas das imagens locais justamente onde a posição
fixa do sticker cairia na região mais saliente. Relatório em
data/demo-smart-placement/smart-placement.md e folha de frames
antes/depois em data/demo-smart-placement-frames.jpg.
Uso: .venv/bin/python scripts/demo_smart_placement.py [pasta_de_imagens]
"""
import copy, os, subprocess, sys, tempfile
from pathlib import Path

# Demo determinística e sem rede: melodia procedural do estúdio, não o
# MUSIC_COMMAND legado de banco (que pode travar esperando download).
os.environ["MUSIC_COMMAND"] = ""
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.app import (cinematic, retention, smart_placement,  # noqa: E402
                         stickers, subtitles)
from backend.app.engines import make_audio  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
IMG_DIR = Path(sys.argv[1]) if len(sys.argv) > 1 else \
    Path.home() / "workspace/beyond-curios/images"
TITLE = "Are We Alone in the Universe?"
SCENE_SECONDS = 4.0

NARRATIONS = [
    "Are we alone in the universe? Somebody should have answered.",
    "But what does the silence really mean for us?",
    "Then the Wow signal arrived, and never returned.",
]


def pick_images(count=3):
    """Imagens onde o sticker fixo (topo-direito) cairia no objeto."""
    scored = []
    for path in sorted(IMG_DIR.glob("*.jpg")) + \
            sorted(IMG_DIR.glob("*.png")):
        try:
            with Image.open(path) as img:
                if img.width < img.height or img.width < 800:
                    continue
        except Exception:
            continue
        analysis = smart_placement.analyze_image(path)
        if analysis is None:
            continue
        rect = smart_placement.candidate_rects("sticker")["top_right"]
        sal = smart_placement._rect_mean(
            analysis["_sal_int"], analysis["saliency"].shape, rect)
        choice = smart_placement.choose_position(analysis, "sticker")
        if choice["position"] != "top_right":
            scored.append((sal, path, choice))
    scored.sort(key=lambda item: -item[0])
    return scored[:count]


def build_half(tmp, scenes, images, smart, label, audios):
    """Metade da demo (antes fixa / depois inteligente), 12s.

    O áudio é o MESMO nas duas metades (gerado 1x): a única diferença
    é o posicionamento dos overlays."""
    clips = []
    for i, scene in enumerate(scenes):
        silent = tmp / f"{label}-scene{i}.mp4"
        cinematic.render_image_clip(
            images[i], silent, SCENE_SECONDS, "16:9",
            movement="zoom_in", kind_in="none", kind_out="none",
            apply_grade=True, movement_intensity=1.0)
        audio = audios[i]
        clip = tmp / f"{label}-clip{i}.mp4"
        subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-i", str(silent),
             "-i", str(audio), "-map", "0:v", "-map", "1:a",
             "-t", str(SCENE_SECONDS), "-c:v", "copy", "-c:a", "aac",
             "-b:a", "160k", str(clip)], check=True)
        clips.append(clip)
    list_file = tmp / f"{label}-concat.txt"
    list_file.write_text("".join(f"file '{c}'\n" for c in clips))
    base = tmp / f"{label}-base.mp4"
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0",
         "-i", str(list_file), "-c:v", "libx264", "-preset", "veryfast",
         "-crf", "20", "-c:a", "aac", "-b:a", "160k", str(base)],
        check=True)

    ret_plan = retention.plan_retention(scenes, title=TITLE)
    # pergunta de reengate visível na cena 2 nas duas metades
    ret_plan["popups"] = [p for p in ret_plan["popups"]
                          if p["kind"] == "hook"] + [{
        "at_seconds": SCENE_SECONDS + 0.4,
        "end_seconds": SCENE_SECONDS + 3.6, "scene_index": 1,
        "kind": "question",
        "text": "But what does the silence really mean?"}]
    stk_plan = stickers.plan_stickers(
        scenes, ret_plan, {"min_gap_seconds": 3}, title=TITLE)
    report = None
    if smart:
        report = smart_placement.place_overlays(
            base, scenes, stk_plan["events"], ret_plan,
            opening_title="ARE WE ALONE?", final_cta="",
            aspect="16:9", workdir=tmp)
    with_stickers = tmp / f"{label}-stickers.mp4"
    stickers.apply_overlays(base, with_stickers, stk_plan["events"],
                            1280, 720)
    ret_overlay, _ = retention.overlay_events(
        scenes, ret_plan, play_w=1280, play_h=720)
    label_event = [(0.2, SCENE_SECONDS * len(scenes) - 0.2, "Contador",
                    "{\\pos(48,36)}" + label.upper())]
    ass = tmp / f"{label}.ass"
    ass.write_text(subtitles.build_ass(
        scenes, subtitles.default_style(), [], aspect="16:9",
        opening_title="ARE WE ALONE?",
        final_cta="",
        overlay_events=ret_overlay + label_event,
        overlay_style_lines=cinematic.overlay_style_lines(1280)
        + retention.overlay_style_lines(1280),
        title_placement=(report or {}).get("title")),
        encoding="utf-8")
    half = tmp / f"{label}.mp4"
    subtitles.burn_ass(with_stickers, ass, half)
    return half, stk_plan, report


def main():
    picked = pick_images()
    if len(picked) < 3:
        raise SystemExit(f"imagens adequadas insuficientes em {IMG_DIR}")
    images = []
    for sal, path, choice in picked:
        print(f"{path.name}: saliência no topo-direito fixo {sal:.2f} "
              f"-> inteligente escolhe {choice['position']} "
              f"(score {choice['score']:.0f})")
        images.append(path)
    scenes = [{"title": f"Cena {i + 1}", "sequence_name": "Cap 1",
               "music_mood": "suspense", "duration_seconds": SCENE_SECONDS,
               "narration": text, "seed": 42 + i}
              for i, text in enumerate(NARRATIONS)]
    out_dir = ROOT / "data"
    out_dir.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        audios = []
        for i, scene in enumerate(scenes):
            audio, _voice = make_audio(
                dict(scene, voice="en_us_michael"), SCENE_SECONDS,
                tmp / f"scene{i}.wav")
            audios.append(audio)
        before, _stk_b, _rep_b = build_half(
            tmp, copy.deepcopy(scenes), images, smart=False,
            label="before fixed position", audios=audios)
        after, stk_a, report = build_half(
            tmp, copy.deepcopy(scenes), images, smart=True,
            label="after smart placement", audios=audios)
        smart_placement.write_report(out_dir / "demo-smart-placement",
                                     report)
        stickers.write_credits(out_dir / "demo-smart-placement", stk_a)
        for placement in report["placements"]:
            print(f"{placement['at_seconds']:.1f}s {placement['kind']} "
                  f"cena {placement['scene_index'] + 1}: "
                  f"{placement['position']} — {placement['reason']}")
        list_file = tmp / "final-concat.txt"
        list_file.write_text(f"file '{before}'\nfile '{after}'\n")
        demo = out_dir / "demo-smart-placement.mp4"
        subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0",
             "-i", str(list_file), "-c:v", "libx264", "-preset",
             "veryfast", "-crf", "20", "-c:a", "aac", "-b:a", "160k",
             str(demo)], check=True)
        # folha de frames antes (cima) / depois (baixo), 3 cenas
        sheet = Image.new("RGB", (1280, 760), (12, 12, 18))
        draw = ImageDraw.Draw(sheet)
        for row, offset in enumerate((0, SCENE_SECONDS * 3)):
            for col in range(3):
                at = offset + col * SCENE_SECONDS + 2.0
                frame = tmp / f"frame-{row}-{col}.png"
                subprocess.run(
                    ["ffmpeg", "-y", "-v", "error", "-ss", str(at),
                     "-i", str(demo), "-frames:v", "1", str(frame)],
                    check=True)
                thumb = Image.open(frame).convert("RGB") \
                    .resize((416, 234))
                x, y = 8 + col * 424, 34 + row * 368
                sheet.paste(thumb, (x, y))
            draw.text((8, 10 + row * 368),
                      "ANTES - posicao fixa" if row == 0
                      else "DEPOIS - posicionamento inteligente",
                      fill=(255, 210, 60))
        sheet_path = out_dir / "demo-smart-placement-frames.jpg"
        sheet.save(sheet_path, quality=88)
    print(demo)
    print(sheet_path)


if __name__ == "__main__":
    main()
