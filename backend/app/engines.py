"""Motores de geração de clipes.

- LocalPreviewEngine: previz animado real (keyframe + movimento de câmera +
  cama musical + legendas) via Pillow/FFmpeg. Roda sem GPU e prova o fluxo
  inteiro de produção. NÃO é live action gerado por difusão — é o motor de
  storyboard/animatic da plataforma.
- ComfyUIEngine: integração real com um servidor ComfyUI (Wan 2.2 etc.):
  envia um workflow em formato API, acompanha a fila e baixa o clipe.
  Requer GPU e o workflow exportado da sua instalação (ver workflows/README).
"""
import hashlib, json, math, os, random, subprocess, textwrap, time, uuid
from pathlib import Path
import httpx

# ComfyUI é serviço local/interno: nunca passar por proxy do ambiente.
_http = httpx.Client(trust_env=False)
from PIL import Image, ImageDraw, ImageFont
from . import config

SIZES = {"16:9": (1280, 720), "9:16": (720, 1280), "1:1": (960, 960)}
FONT_CANDIDATES = ["/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
                   "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"]

def _font(size):
    for p in FONT_CANDIDATES:
        if os.path.exists(p):
            return ImageFont.truetype(p, size)
    return ImageFont.load_default()

def _palette(seed_text):
    h = int(hashlib.sha256(seed_text.encode()).hexdigest()[:6], 16)
    palettes = [((10, 18, 48), (38, 70, 140), (255, 170, 60)),
                ((24, 8, 40), (90, 30, 90), (255, 110, 80)),
                ((6, 32, 36), (16, 90, 90), (255, 210, 110)),
                ((40, 16, 8), (140, 60, 30), (255, 220, 150)),
                ((12, 24, 20), (40, 100, 70), (240, 200, 120))]
    return palettes[h % len(palettes)]

def make_keyframe(scene, characters, aspect, out_path: Path):
    w, h = SIZES.get(aspect, SIZES["16:9"])
    top, bottom, accent = _palette(scene["location"] + scene.get("sequence_name", ""))
    img = Image.new("RGB", (w, h))
    d = ImageDraw.Draw(img, "RGBA")
    for y in range(h):
        t = y / h
        d.line([(0, y), (w, y)], fill=tuple(int(top[i] + (bottom[i] - top[i]) * t) for i in range(3)))
    rng = random.Random(scene["seed"])
    # estrelas / partículas
    for _ in range(90):
        x, y, r = rng.uniform(0, w), rng.uniform(0, h * 0.6), rng.uniform(1, 3)
        d.ellipse([x, y, x + r, y + r], fill=(255, 255, 255, rng.randint(60, 200)))
    # astro
    cx, cy, cr = w * rng.uniform(0.65, 0.85), h * 0.22, min(w, h) * 0.09
    d.ellipse([cx - cr * 2.2, cy - cr * 2.2, cx + cr * 2.2, cy + cr * 2.2], fill=accent + (40,))
    d.ellipse([cx - cr, cy - cr, cx + cr, cy + cr], fill=accent + (235,))
    # skyline / relevo em silhueta (determinístico por cena)
    base = h * 0.78
    x = 0
    while x < w:
        bw, bh = rng.uniform(w * 0.05, w * 0.13), rng.uniform(h * 0.08, h * 0.34)
        d.rectangle([x, base - bh, x + bw, h], fill=(5, 8, 18, 235))
        for _ in range(int(bw * bh / 9000)):
            wx, wy = rng.uniform(x + 4, x + bw - 8), rng.uniform(base - bh + 6, base - 10)
            d.rectangle([wx, wy, wx + 4, wy + 6], fill=accent + (rng.randint(90, 220),))
        x += bw + rng.uniform(2, 14)
    d.rectangle([0, base, w, h], fill=(4, 6, 14, 255))
    # personagens: avatar consistente (cor fixa da ficha) — âncora de identidade no previz
    chars = characters or [{"name": "Protagonista", "color": "#ffaa3c"}]
    for i, c in enumerate(chars[:3]):
        color = c.get("color") or "#ffaa3c"
        rgb = tuple(int(color.lstrip("#")[j:j+2], 16) for j in (0, 2, 4))
        px = w * (0.30 + 0.20 * i)
        py = h * 0.62
        r = min(w, h) * 0.085
        d.ellipse([px - r * 1.7, py - r * 1.7, px + r * 1.7, py + r * 1.7], fill=rgb + (45,))
        d.ellipse([px - r, py - r, px + r, py + r], fill=rgb + (255,))
        initials = "".join(p[0] for p in c["name"].split()[:2]).upper()
        f = _font(int(r * 0.9))
        tw = d.textlength(initials, font=f)
        d.text((px - tw / 2, py - r * 0.45), initials, font=f, fill=(20, 16, 10, 255))
        nf = _font(max(16, int(min(w, h) * 0.028)))
        tw = d.textlength(c["name"], font=nf)
        d.text((px - tw / 2, py + r + 10), c["name"], font=nf, fill=(255, 255, 255, 240))
    # título da cena
    tf = _font(max(20, int(min(w, h) * 0.04)))
    d.text((int(w*0.11), int(h*0.06)), f"{scene['idx']+1:02d} · {scene['title']}", font=tf, fill=(255, 255, 255, 245))
    lf = _font(max(15, int(min(w, h) * 0.026)))
    d.text((int(w*0.11), int(h*0.06) + tf.size + 8), scene["location"], font=lf, fill=accent + (255,))
    # legenda (narração)
    text = (scene.get("dialogue") or scene.get("narration") or "").strip()
    if text:
        sf = _font(max(18, int(min(w, h) * 0.034)))
        lines = textwrap.wrap(text, width=max(20, int(w * 0.78 / (sf.size * 0.52))))[:3]
        band_h = len(lines) * int(sf.size * 1.35) + 28
        band_top = int(h * 0.93) - band_h  # área segura inferior p/ o zoom
        d.rectangle([0, band_top, w, band_top + band_h], fill=(0, 0, 0, 175))
        y = band_top + 14
        for line in lines:
            tw = d.textlength(line, font=sf)
            d.text(((w - tw) / 2, y), line, font=sf, fill=(255, 255, 255, 255))
            y += int(sf.size * 1.35)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path, quality=90)
    return out_path

MOOD_CHORDS = {"contemplativo": (220.0, 261.63, 329.63),
               "tenso": (196.0, 233.08, 293.66),
               "esperançoso": (261.63, 329.63, 392.0),
               "melancólico": (174.61, 220.0, 261.63)}

def _run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"FFmpeg falhou: {r.stderr[-800:]}")
    return r

def make_audio(scene, duration, out_path: Path):
    """Cama musical gerada + narração TTS se TTS_COMMAND estiver configurado."""
    freqs = MOOD_CHORDS.get(scene.get("music_mood", "contemplativo"), MOOD_CHORDS["contemplativo"])
    inputs, filters = [], []
    for i, f in enumerate(freqs):
        inputs += ["-f", "lavfi", "-i", f"sine=frequency={f}:duration={duration}"]
        filters.append(f"[{i}]volume=0.05,afade=t=in:st=0:d=0.8,"
                       f"afade=t=out:st={max(0, duration-0.8)}:d=0.8[a{i}]")
    narration = None
    text = (scene.get("dialogue") or scene.get("narration") or "").strip()
    if config.TTS_COMMAND and text:
        txt = out_path.with_suffix(".txt")
        txt.write_text(text, encoding="utf-8")
        narration = out_path.with_name(out_path.stem + "_voice.wav")
        cmd = config.TTS_COMMAND.format(text_file=str(txt), out_file=str(narration),
                                        voice=scene.get("voice", "narrador_ptbr"))
        r = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=300)
        if r.returncode != 0 or not narration.exists():
            narration = None  # degrada para cama musical; QC registra ausência de voz
    if narration:
        inputs += ["-i", str(narration)]
        idx = len(freqs)
        filters.append(f"[{idx}]aresample=44100,apad,atrim=0:{duration},volume=1.0[voice]")
        mix = "".join(f"[a{i}]" for i in range(len(freqs))) + "[voice]"
        filters.append(f"{mix}amix=inputs={len(freqs)+1}:duration=first:normalize=0[out]")
    else:
        mix = "".join(f"[a{i}]" for i in range(len(freqs)))
        filters.append(f"{mix}amix=inputs={len(freqs)}:duration=first:normalize=0[out]")
    _run([config.FFMPEG, "-y", *inputs, "-filter_complex", ";".join(filters),
          "-map", "[out]", "-t", str(duration), "-ar", "44100", str(out_path)])
    return out_path, bool(narration)

class LocalPreviewEngine:
    name = "local_preview"
    label = "Previz animado local (sem GPU)"

    def health(self):
        return {"engine": self.name, "available": True,
                "detail": "Pillow + FFmpeg; storyboard animado com câmera, música e legendas"}

    def generate_clip(self, scene, characters, aspect, workdir: Path):
        w, h = SIZES.get(aspect, SIZES["16:9"])
        duration = float(scene["duration_seconds"])
        keyframe = make_keyframe(scene, characters, aspect,
                                 workdir / f"scene_{scene['idx']:03d}.jpg")
        audio, has_voice = make_audio(scene, duration, workdir / f"scene_{scene['idx']:03d}.wav")
        clip = workdir / f"scene_{scene['idx']:03d}.mp4"
        frames = max(24, int(duration * 24))
        zoom = "min(zoom+0.0012,1.18)" if scene["idx"] % 2 == 0 else "max(1.18-0.0012*on,1.0)"
        vf = (f"scale={w*2}:{h*2},zoompan=z='{zoom}':d={frames}:"
              f"x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s={w}x{h}:fps=24,"
              f"fade=t=in:st=0:d=0.4,fade=t=out:st={max(0, duration-0.4)}:d=0.4,format=yuv420p")
        _run([config.FFMPEG, "-y", "-loop", "1", "-i", str(keyframe), "-i", str(audio),
              "-vf", vf, "-t", str(duration), "-c:v", "libx264", "-preset", "veryfast",
              "-crf", "21", "-c:a", "aac", "-b:a", "128k", "-shortest", str(clip)])
        return {"clip_path": str(clip), "keyframe_path": str(keyframe), "has_voice": has_voice}

class ComfyUIEngine:
    name = "comfyui_wan"
    label = "ComfyUI + Wan 2.2 (GPU)"

    def health(self):
        try:
            r = _http.get(f"{config.COMFYUI_URL}/system_stats", timeout=5)
            ok = r.status_code == 200
            return {"engine": self.name, "available": ok,
                    "detail": f"ComfyUI em {config.COMFYUI_URL}: {'online' if ok else r.status_code}; "
                              f"workflow: {config.COMFYUI_WORKFLOW}"}
        except Exception as e:
            return {"engine": self.name, "available": False,
                    "detail": f"ComfyUI inacessível em {config.COMFYUI_URL} ({e}). "
                              "Suba o worker GPU e configure COMFYUI_URL/COMFYUI_WORKFLOW."}

    def _fill(self, node, scene, aspect):
        w, h = SIZES.get(aspect, SIZES["16:9"])
        repl = {"{{PROMPT}}": scene["prompt"], "{{NEGATIVE}}": scene["negative_prompt"],
                "{{SEED}}": str(scene["seed"]), "{{WIDTH}}": str(w), "{{HEIGHT}}": str(h),
                "{{FRAMES}}": str(max(25, int(float(scene["duration_seconds"]) * 16))),
                "{{FILENAME_PREFIX}}": f"beyond_scene_{scene['idx']:03d}"}
        if isinstance(node, dict):
            return {k: self._fill(v, scene, aspect) for k, v in node.items()}
        if isinstance(node, list):
            return [self._fill(v, scene, aspect) for v in node]
        if isinstance(node, str):
            for k, v in repl.items():
                if node == k and k in ("{{SEED}}", "{{WIDTH}}", "{{HEIGHT}}", "{{FRAMES}}"):
                    return int(v)
                node = node.replace(k, v)
            return node
        return node

    def generate_clip(self, scene, characters, aspect, workdir: Path):
        wf_path = Path(config.COMFYUI_WORKFLOW)
        if not wf_path.exists():
            raise RuntimeError(f"Workflow ComfyUI não encontrado: {wf_path}. "
                               "Exporte o workflow Wan 2.2 em formato API (ver workflows/README.md).")
        workflow = self._fill(json.loads(wf_path.read_text()), scene, aspect)
        client_id = uuid.uuid4().hex
        r = _http.post(f"{config.COMFYUI_URL}/prompt",
                       json={"prompt": workflow, "client_id": client_id}, timeout=30)
        r.raise_for_status()
        prompt_id = r.json()["prompt_id"]
        deadline = time.time() + int(os.getenv("COMFYUI_TIMEOUT", "3600"))
        while time.time() < deadline:
            hist = _http.get(f"{config.COMFYUI_URL}/history/{prompt_id}", timeout=30).json()
            if prompt_id in hist:
                outputs = hist[prompt_id].get("outputs", {})
                for node_out in outputs.values():
                    for key in ("videos", "gifs", "images"):
                        for f in node_out.get(key, []):
                            name = f["filename"]
                            if name.lower().endswith((".mp4", ".webm", ".mov", ".gif")):
                                data = _http.get(f"{config.COMFYUI_URL}/view", params={
                                    "filename": name, "subfolder": f.get("subfolder", ""),
                                    "type": f.get("type", "output")}, timeout=120).content
                                clip = workdir / f"scene_{scene['idx']:03d}.mp4"
                                clip.parent.mkdir(parents=True, exist_ok=True)
                                clip.write_bytes(data)
                                return {"clip_path": str(clip), "keyframe_path": None,
                                        "has_voice": False}
                raise RuntimeError("ComfyUI concluiu sem arquivo de vídeo na saída do workflow")
            time.sleep(5)
        raise RuntimeError("Timeout aguardando o ComfyUI gerar a cena")

ENGINES = {e.name: e for e in (LocalPreviewEngine(), ComfyUIEngine())}
