"""Demo cinematográfica (~20s): viagem da Lua ao centro da galáxia.

Usa imagens 16:9 do banco Drive do Teilon, Ken Burns em todas,
push-through/dissolução/flash de supernova, contador de tempo de luz,
destaque 465 °C, grade única + grão + vinheta, música ambiente sem
batida (quase some no pale blue dot) e whoosh nas transições.
Sem GPU, custo US$0. Saída: data/demo-push-through.mp4
"""
import json, subprocess, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.app import cinematic, config, drive_bank, orchestra, subtitles
from backend.app.engines import _tts_voice
from backend.app.voice_humanize import read_wav, write_wav
import numpy as np

SCENES = [
    {"title": "Moon", "query": "lua cheia", "duration_seconds": 3.4,
     "narration": "Light from the Moon reaches us in 1.3 seconds.",
     "sequence_name": "Journey"},
    {"title": "Venus", "query": "venus", "duration_seconds": 3.4,
     "narration": "On Venus, the surface burns at 465 °C.",
     "light_travel_seconds": 138, "milestone_label": "Venus",
     "sequence_name": "Journey"},
    {"title": "Sun", "query": "sol espaco profundo", "duration_seconds": 3.4,
     "narration": "Sunlight takes 8 minutes and 20 seconds to arrive.",
     "sequence_name": "Journey"},
    {"title": "Pale Blue Dot", "query": "palido ponto azul",
     "duration_seconds": 3.4,
     "narration": "From far away, Earth is just a pale blue dot.",
     "sequence_name": "Journey"},
    {"title": "Galactic Center", "query": "via lactea galaxia nucleo",
     "duration_seconds": 3.4,
     "narration": "The galactic center is 26,000 light-years away.",
     "sequence_name": "Deep space"},
    {"title": "Supernova", "query": "supernova", "duration_seconds": 3.0,
     "narration": "And somewhere, a supernova lights the dark.",
     "sequence_name": "Deep space"},
]


def main():
    work = ROOT / "data" / "demo-push-through-work"
    work.mkdir(parents=True, exist_ok=True)
    opts = cinematic.normalize_options()
    plan = cinematic.transition_plan(SCENES, opts)
    kind_in = {0: "none"}
    kind_out = {}
    for item in plan:
        kind_in[item["index"]] = item["kind"]
        kind_out[item["index"] - 1] = item["kind"]
    credits, clips, voices = [], [], []
    for i, scene in enumerate(SCENES):
        found = drive_bank.search_candidates(scene["query"], "16:9", limit=1)
        if not found["results"]:
            raise RuntimeError(f"sem imagem no Drive p/ {scene['query']}")
        item = found["results"][0]
        image = work / f"scene{i}.jpg"
        got = drive_bank.download(item["drive_file_id"], image)
        if not got.get("ok"):
            raise RuntimeError(f"download falhou: {got}")
        credits.append({"scene": scene["title"], "title": item["title"],
                        "source": item["source"], "creator": item["creator"],
                        "license": item["license"], "page": item["page"]})
        clip = work / f"clip{i}.mp4"
        cinematic.render_image_clip(
            image, clip, scene["duration_seconds"], aspect="16:9",
            movement=cinematic.movement_for_scene(scene, i),
            kind_in=kind_in.get(i, "none"), kind_out=kind_out.get(i, "none"),
            options=opts, apply_grade=True)
        clips.append(clip)
        voice_scene = dict(scene, voice="en_us_michael", idx=i)
        voice = _tts_voice(voice_scene, scene["duration_seconds"],
                           work / f"voice{i}.wav")
        voices.append(voice)
        print(i, scene["title"], item["title"][:60],
              kind_in.get(i), "->", kind_out.get(i))
    total = sum(s["duration_seconds"] for s in SCENES)
    concat = work / "concat.txt"
    concat.write_text("".join(f"file '{c.resolve()}'\n" for c in clips))
    base = work / "base.mp4"
    subprocess.run([config.FFMPEG, "-y", "-v", "error", "-f", "concat",
                    "-safe", "0", "-i", str(concat), "-c:v", "libx264",
                    "-preset", "veryfast", "-crf", "20", "-an", str(base)],
                   check=True)
    # voz concatenada (silêncio onde não houver TTS)
    sr = 44100
    voice_all = np.zeros((int(total * sr), 2), dtype=np.float32)
    t = 0.0
    for scene, voice in zip(SCENES, voices):
        if voice and Path(voice).exists():
            data, vsr = read_wav(voice)
            if data.ndim == 1:
                data = np.stack([data, data], axis=1)
            start = int(t * sr)
            end = min(len(voice_all), start + len(data))
            voice_all[start:end] += data[:end - start]
        t += scene["duration_seconds"]
    voice_path = work / "voice_all.wav"
    write_wav(voice_path, voice_all, sr)
    _, meta = orchestra.compose_melody(
        "misterioso", total, seed=14, intensity=0.55, ambient=True)
    music = meta.pop("samples")
    mixed_path = work / "mixed.wav"
    orchestra.mix_with_ducking(
        voice_path, music, mixed_path, duration=total,
        quiet_windows=cinematic.pale_blue_windows(SCENES),
        quiet_db=opts["pale_blue_duck_db"])
    mixed, _ = read_wav(mixed_path)
    mixed = cinematic.add_whooshes(
        mixed, [i["at_seconds"] for i in plan if i["kind"] != "none"],
        gain_db=opts["whoosh_gain_db"])
    write_wav(mixed_path, mixed, sr)
    with_audio = work / "with_audio.mp4"
    subprocess.run([config.FFMPEG, "-y", "-v", "error", "-i", str(base),
                    "-i", str(mixed_path), "-map", "0:v", "-map", "1:a",
                    "-c:v", "copy", "-c:a", "aac", "-b:a", "160k",
                    "-shortest", str(with_audio)], check=True)
    # legendas sincronizadas + contador + destaque
    from backend.app import caption_sync
    synced, report = caption_sync.sync_scenes(SCENES, with_audio,
                                              language="en")
    print("sync:", report)
    overlay, _ = cinematic.overlay_events(SCENES, opts,
                                          synced_timings=synced)
    style = subtitles.default_style("bold_viral")
    ass = work / "legendas.ass"
    ass.write_text(subtitles.build_ass(
        SCENES, style, aspect="16:9",
        opening_title="A JOURNEY AT LIGHT SPEED",
        final_cta="Follow for more", synced_timings=synced,
        overlay_events=overlay,
        overlay_style_lines=cinematic.overlay_style_lines(1280)),
        encoding="utf-8")
    out = ROOT / "data" / "demo-push-through.mp4"
    subtitles.burn_ass(with_audio, ass, out)
    (ROOT / "data" / "demo-push-through-creditos.json").write_text(
        json.dumps({"transitions": plan,
                    "milestones": cinematic.detect_milestones(SCENES),
                    "credits": credits, "music": meta,
                    "sync": report}, ensure_ascii=False, indent=2),
        encoding="utf-8")
    for at, name in [(1.5, "lua"), (5.0, "venus-465"), (11.5, "pale-blue"),
                     (15.5, "centro-galaxia"), (19.5, "supernova")]:
        subprocess.run([config.FFMPEG, "-y", "-v", "error", "-ss", str(at),
                        "-i", str(out), "-frames:v", "1",
                        str(ROOT / "data" / f"demo-push-frame-{name}.jpg")],
                       check=True)
    print("OK", out)


if __name__ == "__main__":
    main()
