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
_comfy_token = os.getenv("COMFYUI_TOKEN", "")
_http = httpx.Client(trust_env=False, headers=(
    {"Authorization": f"Bearer {_comfy_token}"} if _comfy_token else {}))
from PIL import Image, ImageDraw, ImageFont
from . import cinematic, config

# Tamanho FINAL do previz local. (A entrada do Wan/ComfyUI é outra conta:
# o VAE do Wan 2.2 devolve o dobro do pedido — ver presets.py, que já
# compensa pedindo metade da saída desejada.)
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

def _hex(color, default=(255, 170, 60)):
    try:
        c = color.lstrip("#")
        return tuple(int(c[j:j+2], 16) for j in (0, 2, 4))
    except Exception:
        return default

def _shade(rgb, f):
    return tuple(max(0, min(255, int(v * f))) for v in rgb)

def _skin(character):
    text = (character.get("appearance") or "").lower()
    if "marrom escura" in text or "negra" in text:
        return (122, 74, 43)
    if "morena" in text or "marrom" in text:
        return (185, 122, 78)
    return (242, 201, 164)

def _is_flame(character):
    text = ((character.get("name") or "") + " " + (character.get("appearance") or "")).lower()
    return any(k in text for k in ("brasa", "espírito de fogo", "espirito de fogo", "chama viva"))

def _draw_environment(d, w, h, scene, top, bottom, accent, rng):
    loc = (scene.get("location") or "").lower()
    horizon = h * 0.78
    if "corredor" in loc:
        # corredor em perspectiva com luz quente (madeira)
        d.rectangle([0, 0, w, h], fill=(58, 34, 22, 255))
        bx0, bx1, by0, by1 = w*0.30, w*0.72, h*0.16, h*0.72
        d.polygon([(0, 0), (bx0, by0), (bx0, by1), (0, h)], fill=(84, 50, 30, 255))
        d.polygon([(w, 0), (bx1, by0), (bx1, by1), (w, h)], fill=(74, 42, 26, 255))
        d.polygon([(0, 0), (w, 0), (bx1, by0), (bx0, by0)], fill=(46, 26, 16, 255))
        d.polygon([(0, h), (bx0, by1), (bx1, by1), (w, h)], fill=(66, 38, 22, 255))
        d.rectangle([bx0, by0, bx1, by1], fill=(104, 64, 38, 255))
        d.rectangle([w*0.44, h*0.30, w*0.58, by1], fill=(52, 30, 18, 255))  # porta ao fundo
        d.ellipse([w*0.545, h*0.52, w*0.565, h*0.54], fill=accent + (255,))
        for t in (0.18, 0.45, 0.72):  # portas laterais + arandelas
            lx = w * 0.30 * t
            d.polygon([(lx, h*(0.16+0.5*t)), (lx+w*0.07, h*(0.20+0.44*t)),
                       (lx+w*0.07, h*(0.72-0.1*t)), (lx, h*(0.78-0.06*t))],
                      fill=(62, 36, 20, 255))
            gx, gy = w*(0.10+0.16*t), h*(0.24+0.10*t)
            d.ellipse([gx-46, gy-46, gx+46, gy+46], fill=accent + (46,))
            d.ellipse([gx-9, gy-13, gx+9, gy+13], fill=(255, 214, 140, 255))
            gx2 = w - gx
            d.ellipse([gx2-46, gy-46, gx2+46, gy+46], fill=accent + (40,))
            d.ellipse([gx2-9, gy-13, gx2+9, gy+13], fill=(255, 214, 140, 255))
        for i in range(7):  # tábuas do piso em perspectiva
            y = by1 + (h - by1) * (i / 7) ** 1.6
            d.line([(0, y), (w, y)], fill=(40, 22, 12, 160), width=3)
        return horizon
    if "floresta" in loc:
        for layer, (col, base, th) in enumerate(
                [((18, 44, 40), 0.66, 0.42), ((10, 32, 30), 0.78, 0.55), ((5, 20, 20), 0.92, 0.7)]):
            x = -40
            while x < w + 40:
                tw = rng.uniform(w*0.05, w*0.10)
                top_y = h * (base - th) + rng.uniform(-20, 30)
                d.rectangle([x+tw*0.42, top_y+h*0.18, x+tw*0.58, h*base], fill=col + (255,))
                for _ in range(5):
                    cx, cy = x + tw/2 + rng.uniform(-tw*0.5, tw*0.5), top_y + rng.uniform(0, h*0.16)
                    r = tw * rng.uniform(0.55, 0.95)
                    d.ellipse([cx-r, cy-r*0.8, cx+r, cy+r*0.8], fill=col + (255,))
                x += tw * rng.uniform(0.75, 1.15)
            d.rectangle([0, h*base, w, h], fill=col + (255,))
        for i in range(4):  # névoa
            y = h * (0.55 + 0.11 * i)
            d.rectangle([0, y, w, y + h*0.045], fill=(220, 235, 230, 34))
        return horizon
    if "ponte" in loc or "rio" in loc:
        d.rectangle([0, horizon, w, h], fill=(10, 26, 48, 255))
        for _ in range(70):  # reflexos na água
            x, y = rng.uniform(0, w), rng.uniform(horizon+8, h-10)
            ln = rng.uniform(14, 60)
            d.line([(x, y), (x+ln, y)], fill=accent + (rng.randint(50, 170),), width=3)
        deck = h * 0.66
        d.rectangle([0, deck, w, deck+14], fill=(8, 10, 20, 255))
        for px in (w*0.22, w*0.78):
            d.rectangle([px-8, h*0.30, px+8, deck], fill=(8, 10, 20, 255))
            for t in [i/12 for i in range(13)]:
                x = w * t
                y = deck - (deck - h*0.30) * math.exp(-((x-px)/(w*0.30))**2)
                d.line([(px, h*0.30), (x, deck)], fill=(200, 210, 235, 110), width=2)
        for x in range(0, int(w), 46):
            d.ellipse([x, deck-8, x+7, deck-1], fill=accent + (255,))
        return horizon
    if "esta" in loc:  # estação
        d.rectangle([0, h*0.30, w, horizon], fill=(16, 20, 38, 255))
        train_y = h * 0.44
        d.rounded_rectangle([-30, train_y, w*0.86, h*0.70], radius=26, fill=(34, 44, 78, 255))
        d.rectangle([-30, train_y+h*0.16, w*0.86, train_y+h*0.19], fill=accent + (255,))
        for i in range(6):
            x = w * (0.04 + 0.13 * i)
            d.rounded_rectangle([x, train_y+h*0.045, x+w*0.095, train_y+h*0.14],
                                radius=10, fill=(255, 224, 160, 235))
        d.rectangle([0, horizon, w, h], fill=(8, 10, 20, 255))
        d.rectangle([0, horizon, w, horizon+8], fill=accent + (200,))
        for px in (w*0.12, w*0.88):
            d.rectangle([px-10, h*0.14, px+10, horizon], fill=(10, 12, 26, 255))
        d.rounded_rectangle([w*0.34, h*0.18, w*0.66, h*0.25], radius=10, fill=(8, 10, 22, 240))
        return horizon
    if any(k in loc for k in ("café", "cafe", "mercado", "praça", "praca")):
        for i in range(3):  # barracas / toldos listrados
            x0 = w * (0.02 + 0.33 * i)
            awn_y = h * (0.52 + 0.03 * (i % 2))
            for s in range(6):
                col = accent if s % 2 == 0 else (240, 235, 220)
                d.polygon([(x0 + s*w*0.05, awn_y), (x0 + (s+1)*w*0.05, awn_y),
                           (x0 + (s+1)*w*0.055, awn_y + h*0.055),
                           (x0 + s*w*0.055, awn_y + h*0.055)], fill=col + (255,))
            d.rectangle([x0+w*0.02, awn_y+h*0.055, x0+w*0.28, horizon], fill=(14, 14, 28, 255))
            for _ in range(14):
                x, y = rng.uniform(x0+w*0.04, x0+w*0.26), rng.uniform(awn_y+h*0.09, horizon-14)
                d.ellipse([x, y, x+12, y+12], fill=(rng.randint(150,255), rng.randint(90,200),
                                                    rng.randint(40,120), 255))
        # cordão de luzes
        pts = [(w*t, h*0.30 + math.sin(t*math.pi)*h*0.07) for t in [i/40 for i in range(41)]]
        d.line(pts, fill=(20, 20, 30, 255), width=3)
        for x, y in pts[::3]:
            d.ellipse([x-16, y-2, x+16, y+30], fill=accent + (52,))
            d.ellipse([x-5, y+4, x+5, y+16], fill=(255, 220, 150, 255))
        d.rectangle([0, horizon, w, h], fill=(7, 8, 18, 255))
        return horizon
    if "quarto" in loc:
        d.rectangle([0, 0, w, horizon], fill=(30, 26, 48, 255))
        d.rounded_rectangle([w*0.58, h*0.14, w*0.90, h*0.46], radius=12, fill=(14, 22, 52, 255),
                            outline=(70, 60, 90, 255), width=8)
        d.ellipse([w*0.76, h*0.19, w*0.84, h*0.27], fill=(245, 240, 215, 255))
        d.line([(w*0.74, h*0.14), (w*0.74, h*0.46)], fill=(70, 60, 90, 255), width=6)
        d.rounded_rectangle([w*0.06, h*0.60, w*0.62, horizon], radius=18, fill=(52, 36, 66, 255))
        d.rounded_rectangle([w*0.09, h*0.565, w*0.30, h*0.64], radius=16, fill=(232, 226, 240, 255))
        gx, gy = w*0.16, h*0.44
        d.ellipse([gx-70, gy-70, gx+70, gy+70], fill=accent + (48,))
        d.polygon([(gx-26, gy+18), (gx+26, gy+18), (gx+14, gy-22), (gx-14, gy-22)],
                  fill=(255, 214, 140, 255))
        d.rectangle([0, horizon, w, h], fill=(16, 12, 28, 255))
        return horizon
    # cidade / rua / telhado (padrão): skyline em duas camadas
    for col, base, maxh, alpha in [(_shade(bottom, 0.75), 0.74, 0.40, 255),
                                   ((6, 8, 20), 0.84, 0.34, 255)]:
        x = -20
        while x < w + 20:
            bw, bh = rng.uniform(w*0.07, w*0.16), rng.uniform(h*0.10, h*maxh)
            d.rectangle([x, h*base-bh, x+bw, h*base], fill=col + (alpha,))
            for _ in range(int(bw*bh/6500)):
                wx, wy = rng.uniform(x+6, x+bw-12), rng.uniform(h*base-bh+8, h*base-16)
                d.rectangle([wx, wy, wx+6, wy+9], fill=accent + (rng.randint(80, 230),))
            x += bw + rng.uniform(4, 18)
        d.rectangle([0, h*base, w, h], fill=col + (alpha,))
    for px in (w*0.10, w*0.90):  # postes de luz
        d.line([(px, horizon), (px, h*0.52)], fill=(8, 8, 16, 255), width=7)
        d.ellipse([px-52, h*0.52-52, px+52, h*0.52+52], fill=accent + (44,))
        d.ellipse([px-10, h*0.52-10, px+10, h*0.52+10], fill=(255, 222, 150, 255))
    return horizon

def _draw_human(d, cx, ground, scale, character, scene_idx):
    """Busto estilizado a partir da ficha: pele, cabelo, figurino, expressão."""
    skin = _skin(character)
    cloth = _hex(character.get("color") or "#7a1f2b")
    text = ((character.get("appearance") or "") + " " + (character.get("wardrobe") or "")).lower()
    head_r = scale * 0.165
    head_cy = ground - scale * 0.86
    # sombra e tronco (moletom/jaqueta)
    d.ellipse([cx-scale*0.42, ground-14, cx+scale*0.42, ground+16], fill=(0, 0, 0, 110))
    d.polygon([(cx-scale*0.37, ground), (cx-scale*0.32, head_cy+head_r*1.15),
               (cx-scale*0.13, head_cy+head_r*0.82), (cx+scale*0.13, head_cy+head_r*0.82),
               (cx+scale*0.32, head_cy+head_r*1.15), (cx+scale*0.37, ground)],
              fill=cloth + (255,))
    d.polygon([(cx-scale*0.37, ground), (cx-scale*0.32, head_cy+head_r*1.15),
               (cx-scale*0.24, head_cy+head_r*1.05), (cx-scale*0.24, ground)],
              fill=_shade(cloth, 0.72) + (255,))  # sombra lateral
    d.polygon([(cx-scale*0.13, head_cy+head_r*0.86), (cx+scale*0.13, head_cy+head_r*0.86),
               (cx, head_cy+head_r*1.55)], fill=(18, 16, 22, 255))  # camiseta
    d.line([(cx, head_cy+head_r*1.5), (cx, ground)], fill=_shade(cloth, 0.55) + (255,), width=5)
    for sx in (-1, 1):  # costuras das mangas + bolsos
        d.line([(cx+sx*scale*0.30, head_cy+head_r*1.35), (cx+sx*scale*0.34, ground-scale*0.10)],
               fill=_shade(cloth, 0.68) + (255,), width=5)
        d.rounded_rectangle([cx+sx*scale*0.27-scale*0.055, ground-scale*0.20,
                             cx+sx*scale*0.27+scale*0.055, ground-scale*0.10],
                            radius=8, outline=_shade(cloth, 0.62) + (255,), width=4)
    d.arc([cx-scale*0.20, head_cy+head_r*0.45, cx+scale*0.20, head_cy+head_r*1.65],
          start=20, end=160, fill=_shade(cloth, 0.78) + (255,), width=16)  # capuz
    if "colar" in text:  # colar com pingente
        d.arc([cx-scale*0.15, head_cy+head_r*0.55, cx+scale*0.15, head_cy+head_r*1.75],
              start=15, end=165, fill=(210, 210, 220, 255), width=4)
        px, py = cx, head_cy + head_r*1.62
        d.ellipse([px-13, py-13, px+13, py+13], fill=(238, 234, 224, 255))
        d.ellipse([px-5, py-4, px-1, py+2], fill=(30, 26, 24, 255))
        d.ellipse([px+2, py-4, px+6, py+2], fill=(30, 26, 24, 255))
        d.arc([px-22, py-16, px-4, py+4], start=90, end=300, fill=(238, 234, 224, 255), width=5)
        d.arc([px+4, py-16, px+22, py+4], start=240, end=90, fill=(238, 234, 224, 255), width=5)
    # pescoço e cabeça
    d.rectangle([cx-head_r*0.32, head_cy+head_r*0.55, cx+head_r*0.32, head_cy+head_r*1.05],
                fill=_shade(skin, 0.88) + (255,))
    d.ellipse([cx-head_r, head_cy-head_r*1.08, cx+head_r, head_cy+head_r*1.08], fill=skin + (255,))
    for sx in (-1, 1):  # orelhas + argola/brinco
        ex = cx + sx * head_r * 0.98
        d.ellipse([ex-11, head_cy-8, ex+11, head_cy+20], fill=skin + (255,))
        if "argola" in text or "brinco" in text:
            d.ellipse([ex-8, head_cy+16, ex+8, head_cy+34], outline=(230, 230, 240, 255), width=4)
    # cabelo
    hair = (46, 30, 22) if "castanho" in text or "escuro" in text else (30, 24, 20)
    if "trança" in text or "tranca" in text:
        d.pieslice([cx-head_r*1.04, head_cy-head_r*1.22, cx+head_r*1.04, head_cy+head_r*0.55],
                   start=180, end=360, fill=hair + (255,))
        for sx in (-1, 1):
            for i in range(6):
                bx = cx + sx * head_r * (0.92 - 0.03 * i)
                by = head_cy + i * head_r * 0.27
                d.ellipse([bx-13, by-11, bx+13, by+15], fill=_shade(hair, 0.85 + 0.08*(i % 2)) + (255,))
    else:  # ondulado bagunçado: cachos sobrepostos
        d.pieslice([cx-head_r, head_cy-head_r*1.14, cx+head_r, head_cy-head_r*0.05],
                   start=180, end=360, fill=hair + (255,))
        rng_h = random.Random(character.get("name", "x"))
        for i in range(13):
            t = i / 12
            hx = cx - head_r*0.80 + t * head_r*1.60
            hy = head_cy - head_r*0.78 - math.sin(t*math.pi) * head_r*0.34 + rng_h.uniform(-8, 8)
            r = head_r * rng_h.uniform(0.30, 0.44)
            d.ellipse([hx-r, hy-r*0.82, hx+r, hy+r*0.82], fill=_shade(hair, rng_h.uniform(0.8, 1.2)) + (255,))
    if "barba" in text:  # barba rala
        d.pieslice([cx-head_r*0.82, head_cy-head_r*0.15, cx+head_r*0.82, head_cy+head_r*1.12],
                   start=25, end=155, fill=(70, 48, 36, 88))
    # rosto: expressão varia com a cena (preocupado / determinado / leve)
    mood = scene_idx % 3
    eye_y = head_cy + head_r * 0.02
    for sx in (-1, 1):
        ex = cx + sx * head_r * 0.38
        d.ellipse([ex-13, eye_y-9, ex+13, eye_y+10], fill=(255, 255, 255, 255))
        d.ellipse([ex-6, eye_y-7, ex+6, eye_y+8], fill=(34, 24, 18, 255))
        brow_dy = -8 if mood == 0 else 2
        d.line([(ex-17, eye_y-head_r*0.30 + (brow_dy if sx < 0 else -brow_dy if mood == 0 else brow_dy)),
                (ex+17, eye_y-head_r*0.34 + (-brow_dy if mood == 0 and sx < 0 else brow_dy))],
               fill=hair + (255,), width=7)
    d.line([(cx, eye_y+head_r*0.10), (cx-head_r*0.07, eye_y+head_r*0.34)],
           fill=_shade(skin, 0.78) + (255,), width=5)
    mouth_y = head_cy + head_r * 0.58
    if mood == 2:
        d.arc([cx-head_r*0.30, mouth_y-head_r*0.22, cx+head_r*0.30, mouth_y+head_r*0.20],
              start=15, end=165, fill=(120, 62, 48, 255), width=6)
    elif mood == 0:
        d.line([(cx-head_r*0.20, mouth_y), (cx+head_r*0.20, mouth_y-4)],
               fill=(120, 62, 48, 255), width=6)
    else:
        d.line([(cx-head_r*0.22, mouth_y), (cx+head_r*0.22, mouth_y)],
               fill=(120, 62, 48, 255), width=6)
    return head_cy - head_r

def _draw_flame(d, cx, cy, scale, scene_idx):
    """Espírito de fogo (Brasa): chamas em camadas, chifres, cauda, brilho."""
    mood = scene_idx % 3
    size = scale * (0.92 if mood == 0 else 1.08 if mood == 1 else 1.0)
    d.ellipse([cx-size*1.05, cy-size*1.15, cx+size*1.05, cy+size*0.95], fill=(255, 130, 40, 38))
    d.ellipse([cx-size*0.8, cy-size*0.9, cx+size*0.8, cy+size*0.75], fill=(255, 170, 60, 60))
    def flame(r, col, dy=0):
        pts = []
        for i in range(41):
            ang = 2 * math.pi * i / 40
            sa, ca = math.sin(ang), math.cos(ang)
            taper = 1 + sa * 0.42 if sa < 0 else 1  # ponta no topo
            wob = 1 + 0.07 * math.sin(ang * 5 + scene_idx)
            x = cx + ca * r * 0.74 * taper * wob
            y = cy + dy + sa * r * (1.18 if sa < 0 else 0.80)
            pts.append((x, y))
        d.polygon(pts, fill=col)
    flame(size, (232, 84, 28, 255))
    flame(size*0.76, (255, 140, 36, 255), size*0.10)
    flame(size*0.50, (255, 196, 64, 255), size*0.20)
    flame(size*0.27, (255, 232, 150, 255), size*0.30)
    # cauda de fogo
    tail = [(cx+size*0.45+size*0.16*math.sin(i/3), cy+size*0.55+i*size*0.14) for i in range(6)]
    d.line(tail, fill=(255, 140, 36, 255), width=max(6, int(size*0.16)))
    # chifres de carneiro
    for sx in (-1, 1):
        hx, hy = cx + sx*size*0.52, cy - size*0.62
        d.arc([hx-size*0.34, hy-size*0.34, hx+size*0.34, hy+size*0.34],
              start=300 if sx < 0 else 160, end=140 if sx < 0 else 20,
              fill=(240, 232, 214, 255), width=max(6, int(size*0.13)))
    # bracinhos (cruzados quando preocupado)
    if mood == 0:
        d.line([(cx-size*0.42, cy+size*0.28), (cx+size*0.40, cy+size*0.46)],
               fill=(232, 100, 30, 255), width=max(6, int(size*0.15)))
        d.line([(cx+size*0.42, cy+size*0.28), (cx-size*0.40, cy+size*0.46)],
               fill=(255, 140, 36, 255), width=max(6, int(size*0.15)))
    else:
        for sx in (-1, 1):
            d.line([(cx+sx*size*0.55, cy+size*0.25), (cx+sx*size*0.88, cy+size*0.05)],
                   fill=(255, 140, 36, 255), width=max(6, int(size*0.15)))
    # olhos grandes expressivos + boca
    eye_y = cy - size*0.08
    for sx in (-1, 1):
        ex = cx + sx * size * 0.30
        d.ellipse([ex-size*0.17, eye_y-size*0.21, ex+size*0.17, eye_y+size*0.21],
                  fill=(255, 255, 255, 255))
        look = size*0.05 if mood == 0 else 0
        d.ellipse([ex-size*0.08+look, eye_y-size*0.10, ex+size*0.08+look, eye_y+size*0.12],
                  fill=(40, 22, 14, 255))
        d.ellipse([ex-size*0.03+look, eye_y-size*0.08, ex+size*0.03+look, eye_y-size*0.02],
                  fill=(255, 255, 255, 255))
    if mood == 2:
        d.arc([cx-size*0.22, cy+size*0.16, cx+size*0.22, cy+size*0.48],
              start=15, end=165, fill=(140, 52, 20, 255), width=6)
    else:
        d.line([(cx-size*0.16, cy+size*0.34), (cx+size*0.16, cy+size*0.30)],
               fill=(140, 52, 20, 255), width=6)
    return cy - size

def make_keyframe(scene, characters, aspect, out_path: Path, burn_caption=True):
    from PIL import ImageFilter
    w, h = SIZES.get(aspect, SIZES["16:9"])
    top, bottom, accent = _palette(scene["location"] + scene.get("sequence_name", ""))
    img = Image.new("RGB", (w, h))
    d = ImageDraw.Draw(img, "RGBA")
    for y in range(h):
        t = y / h
        d.line([(0, y), (w, y)], fill=tuple(int(top[i] + (bottom[i] - top[i]) * t) for i in range(3)))
    rng = random.Random(scene["seed"])
    for _ in range(110):  # estrelas / partículas
        x, y, r = rng.uniform(0, w), rng.uniform(0, h * 0.55), rng.uniform(1, 3)
        d.ellipse([x, y, x + r, y + r], fill=(255, 255, 255, rng.randint(50, 190)))
    cx, cy, cr = w * rng.uniform(0.68, 0.84), h * 0.20, min(w, h) * 0.075
    d.ellipse([cx-cr*2.6, cy-cr*2.6, cx+cr*2.6, cy+cr*2.6], fill=accent + (36,))
    d.ellipse([cx-cr, cy-cr, cx+cr, cy+cr], fill=accent + (235,))
    horizon = h * 0.78
    stock_used = False
    if config.STOCK_BACKGROUND:
        try:
            from . import stock as _stock
            bg_path, _item = _stock.background_for_location(scene["location"])
            if bg_path:
                from PIL import ImageFilter as _IF
                bg = Image.open(bg_path).convert("RGB")
                scale_bg = max(w / bg.width, h / bg.height)
                bg = bg.resize((int(bg.width*scale_bg)+1, int(bg.height*scale_bg)+1))
                left, top_px = (bg.width-w)//2, (bg.height-h)//2
                bg = bg.crop((left, top_px, left+w, top_px+h)).filter(_IF.GaussianBlur(2))
                img = Image.blend(img, bg, 0.82)
                img = Image.blend(img, Image.new("RGB", (w, h), (8, 8, 20)), 0.38)
                d = ImageDraw.Draw(img, "RGBA")
                stock_used = True
        except Exception:
            stock_used = False
    if not stock_used:
        horizon = _draw_environment(d, w, h, scene, top, bottom, accent, rng)

    # Só vídeo narrado: previz nunca desenha boneco/personagem.
    # _draw_human/_draw_flame ficam só p/ a flag legada BEYOND_CHARACTERS=1.
    chars = (characters or []) if config.characters_enabled() else []
    humans = [c for c in chars if not _is_flame(c)][:3]
    flames = [c for c in chars if _is_flame(c)][:2]
    ground = h * 0.815
    scale = min(w, h) * (0.62 if len(humans) <= 1 else 0.52)
    if aspect == "9:16":
        scale = h * (0.56 if len(humans) <= 1 else 0.50)
    positions = {1: [0.50], 2: [0.34, 0.68], 3: [0.24, 0.52, 0.79]}.get(len(humans), [0.5])
    hero_top = None
    for i, c in enumerate(humans):
        px = w * positions[i]
        top_y = _draw_human(d, px, ground, scale, c, scene["idx"] + i)
        if i == 0:
            hero_top = (px, top_y)
        # placa com o nome
        nf = _font(max(16, int(min(w, h) * 0.030)))
        tw = d.textlength(c["name"], font=nf)
        d.rounded_rectangle([px-tw/2-14, ground+8, px+tw/2+14, ground+8+nf.size+14],
                            radius=12, fill=(0, 0, 0, 150))
        d.text((px-tw/2, ground+15), c["name"], font=nf, fill=(255, 255, 255, 245))
    for i, c in enumerate(flames):
        if hero_top:  # flutua sobre o ombro esquerdo do herói
            fx, fy = max(w*0.15, hero_top[0] - scale*0.40), hero_top[1] + scale*0.20
        else:
            fx, fy = w * (0.35 + 0.3*i), h * 0.45
        _draw_flame(d, fx, fy, scale*0.155, scene["idx"])
        nf = _font(max(15, int(min(w, h) * 0.027)))
        tw = d.textlength(c["name"], font=nf)
        d.rounded_rectangle([fx-tw/2-12, fy+scale*0.20, fx+tw/2+12, fy+scale*0.20+nf.size+12],
                            radius=11, fill=(0, 0, 0, 150))
        d.text((fx-tw/2, fy+scale*0.20+6), c["name"], font=nf, fill=(255, 214, 150, 255))

    # vinheta cinematográfica + grão
    vig = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    vd = ImageDraw.Draw(vig)
    vd.ellipse([-w*0.35, -h*0.30, w*1.35, h*1.30], fill=(0, 0, 0, 0))
    vig = vig.filter(ImageFilter.GaussianBlur(60))
    # escurece as bordas invertendo: desenha moldura suave
    frame = Image.new("RGBA", (w, h), (0, 0, 0, 120))
    fd = ImageDraw.Draw(frame)
    fd.ellipse([-w*0.22, -h*0.18, w*1.22, h*1.18], fill=(0, 0, 0, 0))
    frame = frame.filter(ImageFilter.GaussianBlur(70))
    img = Image.alpha_composite(img.convert("RGBA"), frame)
    d = ImageDraw.Draw(img, "RGBA")
    for _ in range(900):
        x, y = rng.uniform(0, w), rng.uniform(0, h)
        d.point((x, y), fill=(255, 255, 255, rng.randint(8, 34)))

    # título da cena com barra de destaque (área segura p/ o zoom)
    tx, ty = int(w*0.11), int(h*0.055)
    tf = _font(max(20, int(min(w, h) * 0.040)))
    title = f"{scene['idx']+1:02d} · {scene['title']}"
    d.rounded_rectangle([tx-16, ty-12, tx+d.textlength(title, font=tf)+18, ty+tf.size+16],
                        radius=14, fill=(0, 0, 0, 140))
    d.rectangle([tx-16, ty-12, tx-8, ty+tf.size+16], fill=accent + (255,))
    d.text((tx, ty), title, font=tf, fill=(255, 255, 255, 248))
    lf = _font(max(15, int(min(w, h) * 0.027)))
    loc = scene["location"]
    ly = ty + tf.size + 26
    d.rounded_rectangle([tx-16, ly-7, tx+d.textlength(loc, font=lf)+16, ly+lf.size+9],
                        radius=11, fill=(0, 0, 0, 120))
    d.text((tx, ly), loc, font=lf, fill=accent + (255,))

    # legenda (narração/diálogo)
    text = (scene.get("dialogue") or scene.get("narration") or "").strip()
    if text and burn_caption:
        sf = _font(max(18, int(min(w, h) * 0.034)))
        lines = textwrap.wrap(text, width=max(20, int(w * 0.78 / (sf.size * 0.52))))[:3]
        band_h = len(lines) * int(sf.size * 1.35) + 30
        band_top = int(h * 0.94) - band_h
        d.rounded_rectangle([int(w*0.07), band_top, int(w*0.93), band_top+band_h],
                            radius=18, fill=(0, 0, 0, 178))
        y = band_top + 15
        for line in lines:
            tw = d.textlength(line, font=sf)
            d.text(((w - tw) / 2, y), line, font=sf, fill=(255, 255, 255, 255))
            y += int(sf.size * 1.35)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.convert("RGB").save(out_path, quality=92)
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

def _tts_voice(scene, duration, out_path):
    """Narração via TTS_COMMAND com o preset emocional limpa v2 por
    padrão (aprovado pelo Teilon em 17 dez 2026): narrador masculino
    emocional p/ ciência, narradora feminina (af_heart) p/
    mistério/emoção. Kokoro original só com pedido explícito
    (voice_preset="original" na cena ou BEYOND_VOICE_PRESET=original),
    sem processamento. Grava <cena>_voice_report.json p/ o supervisor
    validar ruído/SNR. None se sem TTS/falha."""
    text = (scene.get("dialogue") or scene.get("narration") or "").strip()
    if not (config.TTS_COMMAND and text):
        return None
    # entrada do TTS normalizada (número por extenso, sigla fonética,
    # travessão sem pausa longa) — roteiro/legenda não mudam
    from . import voice as _voice
    text = _voice.normalize_text_for_tts(text)
    preset = _voice.resolve_preset(
        scene.get("voice_preset", getattr(config, "VOICE_PRESET", None)))
    voice_id = scene.get("voice") or "narrador_ptbr"
    narrator_choice = None
    # Só a voz padrão do narrador segue a política auto/clima; voz
    # explícita de personagem/cena (ex.: pf_dora, brasa) fica intacta.
    if voice_id in ("narrador_ptbr", "en_us_michael") \
            and not scene.get("voice_explicit"):
        language = scene.get("language") or (
            "en" if voice_id == "en_us_michael" else "pt")
        narrator_choice = _voice.choose_narrator(
            mood=scene.get("music_mood"),
            requested=scene.get("narrator",
                                getattr(config, "VOICE_NARRATOR", "auto")),
            language=language)
        voice_id = narrator_choice["scene_voice"]
    txt = out_path.with_suffix(".txt")
    txt.write_text(text, encoding="utf-8")
    narration = out_path.with_name(out_path.stem + "_voice.wav")
    cmd = config.TTS_COMMAND.format(text_file=str(txt), out_file=str(narration),
                                    voice=voice_id, duration=duration)
    r = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=300)
    if r.returncode != 0 or not narration.exists():
        return None  # degrada p/ só trilha; QC registra ausência de voz
    if narrator_choice is None:
        narrator_choice = {"narrator": (
            "feminino" if voice_id in ("af_heart", "pf_dora")
            else "masculino" if voice_id in (
                "en_us_michael", "am_michael", "narrador_ptbr", "pm_alex")
            else None), "scene_voice": voice_id}
    report = {"preset": preset, "voice": voice_id,
              "narrator": narrator_choice}
    try:
        if preset == _voice.PRESET:
            report.update(_voice.apply_preset_file(
                narration, text=text,
                mood=scene.get("music_mood") or "documentario_neutro"))
        elif config.VOICE_HUMANIZE > 0:
            # humanização legada: só junto do original explícito
            from . import voice_humanize
            voice_humanize.humanize_file(
                narration, amount=config.VOICE_HUMANIZE, text=text)
            report["humanize_amount"] = config.VOICE_HUMANIZE
        if "after" not in report:
            # original também é medido: supervisor valida ruído/SNR igual
            from .voice_humanize import read_wav
            data, sr = read_wav(narration)
            measured = _voice.measure(data, sr)
            report.update({"before": measured, "after": measured,
                           "noise_reduction_db": 0.0, "snr_gain_db": 0.0})
    except Exception:
        pass  # preset/medição é melhoria: nunca derruba a produção
    try:
        narration.with_name(out_path.stem + "_voice_report.json").write_text(
            json.dumps(report, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass
    return narration

_MUSIC_COMMAND_FAILED = False  # disjuntor: 1 falha = orquestra no resto


def _music_command_bed(scene, duration, out_path):
    """Cama do MUSIC_COMMAND legado, com cache e disjuntor.

    Antes: cada cena chamava o comando (busca/download de banco) com
    timeout de 180 s SEM captura — um travamento de rede derrubava a
    produção inteira (visto na demo de 15 dez 2026) e, se só falhasse,
    repetia a espera cena a cena. Agora: sucesso cacheado por
    clima+duração, falha/timeout abre o disjuntor p/ o processo e a
    orquestra procedural assume sem travar."""
    global _MUSIC_COMMAND_FAILED
    if not config.MUSIC_COMMAND or _MUSIC_COMMAND_FAILED:
        return None
    mood = scene.get("music_mood", "contemplativo")
    cache = (config.DATA_DIR / "music_command_cache"
             / f"{mood}-{float(duration):.1f}s.wav")
    if cache.exists() and cache.stat().st_size > 0:
        return cache
    music = out_path.with_name(out_path.stem + "_music.wav")
    cmd = config.MUSIC_COMMAND.format(mood=mood, duration=duration,
                                      out_file=str(music))
    timeout = float(os.getenv("BEYOND_MUSIC_COMMAND_TIMEOUT", "60"))
    try:
        r = subprocess.run(cmd, shell=True, capture_output=True,
                           text=True, timeout=timeout)
    except Exception:
        _MUSIC_COMMAND_FAILED = True
        return None
    if r.returncode != 0 or not music.exists():
        _MUSIC_COMMAND_FAILED = True
        return None
    try:
        cache.parent.mkdir(parents=True, exist_ok=True)
        import shutil
        shutil.copyfile(music, cache)
    except OSError:
        pass
    return music


def make_audio(scene, duration, out_path: Path):
    """Agente de Orquestra: melodia livre no clima da cena (banco livre
    se BEYOND_ORCHESTRA_BANKS=1, senão composição própria) + voz
    original com ducking. MUSIC_COMMAND legado continua valendo."""
    music = _music_command_bed(scene, duration, out_path)
    if music is not None:
        return _mix_voice(scene, duration, out_path, music)
    narration = _tts_voice(scene, duration, out_path)
    try:
        from . import orchestra
        orchestra.render_scene_audio(
            scene, duration, out_path, voice_path=narration,
            seed=int(scene.get("seed") or 42),
            search_banks=config.ORCHESTRA_BANKS,
            ambient=cinematic.normalize_options().get("ambient_music", True))
        return out_path, bool(narration)
    except Exception:
        return _chord_bed(scene, duration, out_path, narration=narration)

def _mix_voice(scene, duration, out_path, music_path):
    narration = _tts_voice(scene, duration, out_path)
    if narration:
        try:
            from . import orchestra
            orchestra.mix_with_ducking(narration, music_path, out_path,
                                       duration=duration)
            return out_path, True
        except Exception:
            pass
        _run([config.FFMPEG, "-y", "-i", str(music_path), "-i", str(narration),
              "-filter_complex",
              "[1]aresample=44100,apad,atrim=0:%s,volume=1.0[voice];"
              "[0][voice]amix=inputs=2:duration=first:normalize=0[out]" % duration,
              "-map", "[out]", "-t", str(duration), "-ar", "44100", str(out_path)])
        return out_path, True
    _run([config.FFMPEG, "-y", "-i", str(music_path), "-t", str(duration),
          "-ar", "44100", str(out_path)])
    return out_path, False

def _chord_bed(scene, duration, out_path: Path, narration=None):
    """Fallback antigo (cama de acordes) se a orquestra falhar."""
    freqs = MOOD_CHORDS.get(scene.get("music_mood", "contemplativo"), MOOD_CHORDS["contemplativo"])
    inputs, filters = [], []
    for i, f in enumerate(freqs):
        inputs += ["-f", "lavfi", "-i", f"sine=frequency={f}:duration={duration}"]
        filters.append(f"[{i}]volume=0.05,afade=t=in:st=0:d=0.8,"
                       f"afade=t=out:st={max(0, duration-0.8)}:d=0.8[a{i}]")
    if narration is None:
        narration = _tts_voice(scene, duration, out_path)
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

    def generate_clip(self, scene, characters, aspect, workdir: Path, preset=None, use_keyframe=False, burn_caption=True):
        w, h = SIZES.get(aspect, SIZES["16:9"])
        duration = float(scene["duration_seconds"])
        keyframe = make_keyframe(scene, characters, aspect,
                                 workdir / f"scene_{scene['idx']:03d}.jpg",
                                 burn_caption=burn_caption)
        audio, has_voice = make_audio(scene, duration, workdir / f"scene_{scene['idx']:03d}.wav")
        clip = workdir / f"scene_{scene['idx']:03d}.mp4"
        # Ken Burns em todas as imagens (zoom in/out, panorâmicas);
        # transições/grade são assadas na montagem (cinematic.py).
        movement = scene.get("movement") or cinematic.movement_for_scene(
            scene, scene["idx"])
        vf = (cinematic.cover_scale_filter(w, h) + ","
              + cinematic.ken_burns_filter(
                  w, h, duration, movement,
                  intensity=float(scene.get("movement_intensity") or 1.0))
              + ",format=yuv420p")
        _run([config.FFMPEG, "-y", "-loop", "1", "-i", str(keyframe), "-i", str(audio),
              "-vf", vf, "-t", str(duration), "-c:v", "libx264", "-preset", "veryfast",
              "-crf", "21", "-c:a", "aac", "-b:a", "128k", "-shortest", str(clip)])
        return {"clip_path": str(clip), "keyframe_path": str(keyframe), "has_voice": has_voice}

class ComfyWorker:
    """Um endpoint ComfyUI (um Pod/placa). Pool = vários workers."""
    def __init__(self, url, http=None):
        self.url = url.rstrip("/")
        self.http = http or _http

    def health(self):
        try:
            r = self.http.get(f"{self.url}/system_stats", timeout=5)
            return r.status_code == 200
        except Exception:
            return False

    def upload_image(self, image_path):
        """POST /upload/image -> nome do arquivo no servidor ComfyUI."""
        image_path = Path(image_path)
        with open(image_path, "rb") as fh:
            r = self.http.post(f"{self.url}/upload/image",
                               files={"image": (image_path.name, fh, "image/jpeg")},
                               data={"overwrite": "true"}, timeout=60)
        r.raise_for_status()
        data = r.json()
        return data.get("name") or image_path.name

    def run_workflow(self, workflow, timeout=None):
        """Envia workflow API, aguarda e retorna lista de arquivos de saída."""
        workflow = {k: v for k, v in workflow.items() if not k.startswith("_")}
        client_id = uuid.uuid4().hex
        r = self.http.post(f"{self.url}/prompt",
                           json={"prompt": workflow, "client_id": client_id}, timeout=30)
        r.raise_for_status()
        prompt_id = r.json()["prompt_id"]
        deadline = time.time() + (timeout or int(os.getenv("COMFYUI_TIMEOUT", "3600")))
        while time.time() < deadline:
            hist = self.http.get(f"{self.url}/history/{prompt_id}", timeout=30).json()
            if prompt_id in hist:
                status = hist[prompt_id].get("status", {})
                if status.get("status_str") == "error":
                    raise RuntimeError(f"ComfyUI retornou erro: {str(status)[:400]}")
                files = []
                for node_out in hist[prompt_id].get("outputs", {}).values():
                    for key in ("videos", "gifs", "images"):
                        files.extend(node_out.get(key, []))
                return files
            time.sleep(5)
        raise RuntimeError("Timeout aguardando o ComfyUI gerar a cena")

    def download(self, file_info, dest: Path):
        data = self.http.get(f"{self.url}/view", params={
            "filename": file_info["filename"],
            "subfolder": file_info.get("subfolder", ""),
            "type": file_info.get("type", "output")}, timeout=120).content
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
        return dest


class WorkerPool:
    """Distribui cenas entre workers livres (round-robin com trava).

    Falha de um worker não derruba a produção: a cena tenta o próximo
    worker saudável; só falha se todos falharem.
    """
    def __init__(self, urls=None, workers=None):
        self.workers = workers if workers is not None else \
            [ComfyWorker(u) for u in (urls or config.COMFYUI_URLS)]
        self._idx = 0
        self._lock = __import__("threading").Lock()

    def __len__(self):
        return len(self.workers)

    def healthy(self):
        return [w for w in self.workers if w.health()]

    def status(self):
        return [{"url": w.url, "available": w.health()} for w in self.workers]

    def ordered(self):
        """Workers em ordem rotativa (espalha a carga entre placas)."""
        with self._lock:
            start = self._idx
            self._idx += 1
        n = len(self.workers)
        return [self.workers[(start + i) % n] for i in range(n)] if n else []


class ComfyUIEngine:
    """Motor de difusão via ComfyUI, parametrizado por modelo e preset.

    Cada modelo (Wan, LTX, CogVideoX, SkyReels, Hunyuan) tem seu workflow
    exportado; o backend substitui os mesmos placeholders em todos.
    Suporta pool de workers (COMFYUI_URLS) e keyframe FLUX -> Wan I2V.
    """
    def __init__(self, name="comfyui_wan", label="ComfyUI + Wan 2.2 (GPU)",
                 workflow_env="COMFYUI_WORKFLOW_WAN", model_id="wan22", pool=None):
        self.name, self.label = name, label
        self.workflow_env, self.model_id = workflow_env, model_id
        self.pool = pool or WorkerPool()

    @property
    def workflow_path(self):
        env_val = os.getenv(self.workflow_env, "")
        if env_val:
            return Path(env_val)
        if self.model_id == "wan22" and config.COMFYUI_WORKFLOW:
            return Path(config.COMFYUI_WORKFLOW)
        return config.ROOT / "workflows" / f"{self.model_id}_api_workflow.json"

    @property
    def i2v_workflow_path(self):
        env_val = os.getenv("COMFYUI_WORKFLOW_WAN_I2V", "")
        return Path(env_val) if env_val else \
            config.ROOT / "workflows" / "wan22_i2v_api_workflow.json"

    @property
    def flux_workflow_path(self):
        return Path(config.COMFYUI_WORKFLOW_FLUX)

    def health(self):
        wf = self.workflow_path
        workers = self.pool.status()
        online = sum(1 for w in workers if w["available"])
        ok = online > 0 and wf.exists()
        return {"engine": self.name, "available": ok, "workers": workers,
                "detail": f"ComfyUI: {online}/{len(workers)} worker(s) online "
                          f"({', '.join(w['url'] for w in workers)}); "
                          f"workflow {wf.name}: {'ok' if wf.exists() else 'não exportado ainda'}"}

    def _fill(self, node, scene, aspect, preset=None, start_image=None):
        from .presets import get_preset
        p = get_preset(preset)
        w, h = p["input_sizes"].get(aspect, p["input_sizes"]["16:9"])
        repl = {"{{PROMPT}}": scene["prompt"], "{{NEGATIVE}}": scene["negative_prompt"],
                "{{SEED}}": str(scene["seed"]), "{{WIDTH}}": str(w), "{{HEIGHT}}": str(h),
                "{{FRAMES}}": str(p["frames"]), "{{STEPS}}": str(p["steps"]),
                "{{CFG}}": str(p["cfg"]), "{{SAMPLER}}": p["sampler"],
                "{{SCHEDULER}}": p["scheduler"],
                "{{START_IMAGE}}": start_image or "",
                "{{FILENAME_PREFIX}}": f"beyond_scene_{scene['idx']:03d}"}
        numeric = ("{{SEED}}", "{{WIDTH}}", "{{HEIGHT}}", "{{FRAMES}}", "{{STEPS}}", "{{CFG}}")
        if isinstance(node, dict):
            return {k: self._fill(v, scene, aspect, preset, start_image)
                    for k, v in node.items()}
        if isinstance(node, list):
            return [self._fill(v, scene, aspect, preset, start_image) for v in node]
        if isinstance(node, str):
            for k, v in repl.items():
                if node == k and k in numeric:
                    return float(v) if k == "{{CFG}}" else int(v)
                node = node.replace(k, v)
            return node
        return node

    def _keyframe_for(self, worker, scene, characters, aspect, preset, workdir):
        """Imagem inicial da cena: keyframe FLUX do tema narrado
        (referência de personagem só com a flag legada ligada).

        Retorna (nome_no_servidor, caminho_local) ou (None, None) p/ cair
        no text-to-video. Nunca inventa: sem referência e sem workflow
        FLUX, o caminho atual T2V segue intacto.
        """
        for c in (characters or []) if config.characters_enabled() else []:
            ref = (c.get("reference_image") or "").strip()
            if ref and Path(ref).exists():
                return worker.upload_image(ref), ref
        flux_wf = self.flux_workflow_path
        if not flux_wf.exists():
            return None, None
        workflow = self._fill(json.loads(flux_wf.read_text()), scene, aspect, preset)
        files = worker.run_workflow(workflow)
        images = [f for f in files
                  if f["filename"].lower().endswith((".png", ".jpg", ".jpeg", ".webp"))]
        if not images:
            return None, None
        local = workdir / f"scene_{scene['idx']:03d}_keyframe.png"
        worker.download(images[0], local)
        return worker.upload_image(local), str(local)

    def _generate_on(self, worker, scene, characters, aspect, workdir, preset, use_keyframe):
        start_image, keyframe_path = None, None
        if use_keyframe and self.model_id == "wan22":
            start_image, keyframe_path = self._keyframe_for(
                worker, scene, characters, aspect, preset, workdir)
        wf_path = self.i2v_workflow_path if start_image else self.workflow_path
        if not wf_path.exists():
            raise RuntimeError(f"Workflow ComfyUI não encontrado: {wf_path}. "
                               "Exporte o workflow Wan 2.2 em formato API (ver workflows/README.md).")
        workflow = self._fill(json.loads(wf_path.read_text()), scene, aspect,
                              preset, start_image)
        files = worker.run_workflow(workflow)
        for f in files:
            if f["filename"].lower().endswith((".mp4", ".webm", ".mov", ".gif")):
                clip = workdir / f"scene_{scene['idx']:03d}.mp4"
                worker.download(f, clip)
                return {"clip_path": str(clip), "keyframe_path": keyframe_path,
                        "has_voice": False, "worker": worker.url}
        raise RuntimeError("ComfyUI concluiu sem arquivo de vídeo na saída do workflow")

    def generate_clip(self, scene, characters, aspect, workdir: Path,
                      preset=None, use_keyframe=False, burn_caption=True):
        # Clipes de difusão não têm legenda queimada: burn_caption é
        # aplicado na montagem (ASS), não aqui.
        errors = []
        for worker in self.pool.ordered():
            if not worker.health():
                errors.append(f"{worker.url}: offline")
                continue
            try:
                return self._generate_on(worker, scene, characters, aspect,
                                         workdir, preset, use_keyframe)
            except Exception as e:
                errors.append(f"{worker.url}: {e}")
        raise RuntimeError("Todos os workers ComfyUI falharam: " + " | ".join(errors))


ENGINES = {e.name: e for e in (
    LocalPreviewEngine(),
    ComfyUIEngine(),
    ComfyUIEngine("comfyui_ltx", "ComfyUI + LTX-2.x (GPU)", "COMFYUI_WORKFLOW_LTX", "ltx"),
    ComfyUIEngine("comfyui_cogvideox", "ComfyUI + CogVideoX-2B (GPU, rascunho)",
                  "COMFYUI_WORKFLOW_COGVIDEOX", "cogvideox2b"),
    ComfyUIEngine("comfyui_skyreels", "ComfyUI + SkyReels-V2 (GPU)",
                  "COMFYUI_WORKFLOW_SKYREELS", "skyreels"),
    ComfyUIEngine("comfyui_hunyuan", "ComfyUI + HunyuanVideo 1.5 (GPU)",
                  "COMFYUI_WORKFLOW_HUNYUAN", "hunyuan15"),
)}
