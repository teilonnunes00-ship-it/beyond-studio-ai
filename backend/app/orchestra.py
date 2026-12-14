"""AGENTE DE ORQUESTRA — trilha que combina com o conteúdo (Teilon, 13 dez 2026).

Regra dele: a música encaixa perfeitamente no vídeo — nunca música
animada num vídeo de terror. Como funciona, sem GPU e custo US$0:

1. ANÁLISE DE CLIMA: classificador transparente (palavras/temas nomeados,
   sem caixa-preta) lê roteiro/cenas e decide o clima — terror/suspense,
   épico espacial, calmo/natureza, alegre, triste/emocional, misterioso,
   ação, romântico ou documentário neutro — com intensidade e arco por
   cena (início/meio/clímax/fim). Clima sombrio "trava" os climas
   incompatíveis: cena nenhuma vira alegre dentro de um terror.
2. ESCOLHA DA TRILHA: primeiro bancos livres (Openverse/Freesound CC)
   pontuados por clima/tags/licença, rejeitando faixa incompatível
   (ex.: "happy upbeat" num terror é descartada, não só pontuada baixo).
   Sem faixa adequada, COMPÕE melodia original procedural (pads, baixo
   e melodia em escala/modo/tempo/timbre do clima) — 100% livre de
   direitos, registrada como composição própria.
3. MIXAGEM: ducking automático (a trilha abaixa sob a voz e volta nas
   pausas), fades, loudness alvo; a voz nunca é coberta.
4. REGISTRO: origem/licença/autor da trilha sempre no plano.

Limite honesto: a composição procedural é síntese (pads/cordas
sintéticas), não uma orquestra real nem ACE-Step/MusicGen — é a cama
musical livre que roda hoje, sem GPU. Ver docs/ORCHESTRA.md.
"""
import math
import re
import subprocess
import tempfile
import unicodedata
from pathlib import Path

import numpy as np

from . import config, stock
from .voice_humanize import read_wav, write_wav

SR = 44100
# Abaixo disso, faixa de banco não serve: compor é melhor que trilha errada.
BANK_MIN_SCORE = 0.40

# ---------------------------------------------------------------- climas
# keywords: sinais no roteiro (pt/en, sem acento). bank_query: busca no
# banco. forbidden: termos que REJEITAM uma faixa de banco neste clima.
# music: parâmetros da composição procedural (root em Hz, escala em
# semitons, bpm, progressão de graus, brilho harmônico, densidade).
MOODS = {
    "terror_suspense": {
        "label": "Terror / suspense",
        "keywords": "terror medo assombrado fantasma monstro pesadelo escuro "
                    "sombrio morte morto sangue grito maldicao demônio demonio "
                    "horror haunted ghost nightmare dark scary creepy dread "
                    "shadow shadows whisper whispers",
        "bank_query": "dark horror ambient drone suspense",
        "bank_good": "dark horror suspense drone ambient eerie tension",
        "forbidden": "happy upbeat cheerful sunny funny playful joyful "
                     "alegre animada divertida",
        "music": {"root": 55.0, "scale": [0, 1, 3, 6, 7, 10], "bpm": 52,
                  "progression": [0, 0, 6, 1], "brightness": 0.25,
                  "density": 0.35, "register": -12, "dissonance": 0.5},
    },
    "epico_espacial": {
        "label": "Épico espacial",
        "keywords": "universo galaxia estrela estrelas planeta sol terra lua "
                    "cosmos espacial orbita infinito eternidade descoberta "
                    "jornada destino humanidade futuro cosmos universe galaxy "
                    "star stars planet sun earth moon space cosmic eternity",
        "bank_query": "epic cinematic space orchestral",
        "bank_good": "epic cinematic orchestral space inspiring grand",
        "forbidden": "funny comedy silly playful cartoon",
        "music": {"root": 65.41, "scale": [0, 2, 4, 5, 7, 9, 11], "bpm": 72,
                  "progression": [0, 7, 9, 5], "brightness": 0.8,
                  "density": 0.8, "register": 0, "dissonance": 0.0},
    },
    "calmo_natureza": {
        "label": "Calmo / natureza",
        "keywords": "natureza floresta oceano mar rio peixe peixes coral "
                    "recife praia montanha vento chuva jardim passaros "
                    "tranquilo sereno paz nature forest ocean sea fish reef "
                    "beach mountain calm peaceful gentle",
        "bank_query": "calm ambient nature piano gentle",
        "bank_good": "calm ambient gentle peaceful nature soft piano",
        "forbidden": "horror dark scary aggressive metal intense",
        "music": {"root": 87.31, "scale": [0, 2, 4, 7, 9], "bpm": 60,
                  "progression": [0, 9, 5, 7], "brightness": 0.55,
                  "density": 0.55, "register": 0, "dissonance": 0.0},
    },
    "alegre": {
        "label": "Alegre",
        "keywords": "alegria feliz festa diversao engracado risada celebracao "
                    "vitoria conquista sucesso aniversario happy joy fun "
                    "celebration party funny laugh victory",
        "bank_query": "happy upbeat cheerful acoustic",
        "bank_good": "happy upbeat cheerful joyful bright acoustic",
        "forbidden": "horror dark sad melancholic funeral",
        "music": {"root": 98.0, "scale": [0, 2, 4, 5, 7, 9, 11], "bpm": 104,
                  "progression": [0, 7, 9, 5], "brightness": 0.9,
                  "density": 0.9, "register": 12, "dissonance": 0.0},
    },
    "triste_emocional": {
        "label": "Triste / emocional",
        "keywords": "triste saudade perda luto choro solidao despedida "
                    "memoria ausencia dor coracao partido sad grief loss "
                    "lonely tears goodbye sorrow emotional",
        "bank_query": "sad emotional piano melancholic",
        "bank_good": "sad emotional melancholic piano slow strings",
        "forbidden": "happy upbeat party funny dance",
        "music": {"root": 73.42, "scale": [0, 2, 3, 5, 7, 8, 10], "bpm": 58,
                  "progression": [0, 8, 3, 10], "brightness": 0.4,
                  "density": 0.5, "register": 0, "dissonance": 0.05},
    },
    "misterioso": {
        "label": "Misterioso",
        "keywords": "misterio segredo enigma desconhecido sinal desapareceu "
                    "sumiu estranho inexplicavel oculto mystery secret "
                    "unknown signal vanished strange unexplained hidden",
        "bank_query": "mysterious ambient cinematic enigma",
        "bank_good": "mysterious ambient enigma dark cinematic curious",
        "forbidden": "happy cheerful funny party",
        "music": {"root": 61.74, "scale": [0, 2, 3, 6, 7, 9, 10], "bpm": 64,
                  "progression": [0, 3, 10, 6], "brightness": 0.45,
                  "density": 0.5, "register": 0, "dissonance": 0.15},
    },
    "acao": {
        "label": "Ação",
        "keywords": "batalha guerra luta corrida explosao velocidade perigo "
                    "ataque heroi missao adrenalina battle war fight chase "
                    "explosion danger attack mission adrenaline",
        "bank_query": "intense action cinematic drums",
        "bank_good": "intense action powerful drums epic battle",
        "forbidden": "calm sleep lullaby gentle sad",
        "music": {"root": 73.42, "scale": [0, 2, 3, 5, 7, 8, 10], "bpm": 118,
                  "progression": [0, 0, 8, 10], "brightness": 0.75,
                  "density": 1.0, "register": 0, "dissonance": 0.1},
    },
    "romantico": {
        "label": "Romântico",
        "keywords": "amor apaixonado romance beijo casal namoro carinho "
                    "love romantic kiss couple affection heart",
        "bank_query": "romantic piano love gentle",
        "bank_good": "romantic love piano gentle warm strings",
        "forbidden": "horror dark aggressive battle",
        "music": {"root": 87.31, "scale": [0, 2, 4, 5, 7, 9, 11], "bpm": 66,
                  "progression": [0, 9, 5, 7], "brightness": 0.6,
                  "density": 0.6, "register": 0, "dissonance": 0.0},
    },
    "documentario_neutro": {
        "label": "Documentário neutro",
        "keywords": "historia ciencia fato pesquisa estudo dados segundo "
                    "pesquisadores descoberta explicacao history science "
                    "fact research study data explained",
        "bank_query": "documentary ambient piano neutral",
        "bank_good": "documentary ambient piano neutral background",
        "forbidden": "horror party funny aggressive",
        "music": {"root": 82.41, "scale": [0, 2, 4, 7, 9], "bpm": 68,
                  "progression": [0, 5, 9, 7], "brightness": 0.5,
                  "density": 0.5, "register": 0, "dissonance": 0.0},
    },
}
# Climas que nunca podem aparecer dentro de outro (regra do Teilon).
INCOMPATIBLE = {
    "terror_suspense": {"alegre", "romantico", "calmo_natureza"},
    "triste_emocional": {"alegre", "acao"},
    "alegre": {"terror_suspense", "triste_emocional"},
    "calmo_natureza": {"terror_suspense", "acao"},
    "romantico": {"terror_suspense", "acao"},
}
# Compatibilidade com os music_mood antigos do pipeline.
LEGACY_MOODS = {"contemplativo": "calmo_natureza", "tenso": "misterioso",
                "esperançoso": "epico_espacial", "esperancoso": "epico_espacial",
                "melancólico": "triste_emocional", "melancolico": "triste_emocional"}


def _norm(text):
    text = unicodedata.normalize("NFKD", (text or "").lower())
    return "".join(c for c in text if not unicodedata.combining(c))


def _words(text):
    return re.findall(r"[a-z0-9]+", _norm(text))


def mood_scores(text):
    """Pontuação transparente por clima + palavras que casaram."""
    words = _words(text)
    counts = {}
    for w in words:
        counts[w] = counts.get(w, 0) + 1
    scores = {}
    for mood, spec in MOODS.items():
        hits = [k for k in spec["keywords"].split() if _norm(k) in counts]
        scores[mood] = {"score": sum(counts[_norm(k)] for k in hits),
                        "matched": sorted(set(hits))}
    return scores


def classify_mood(text, scenes=None):
    """Clima dominante + intensidade (0–1) + arco por cena.

    Cenas: cada uma ganha clima próprio só se o sinal for forte E
    compatível com o clima global; senão herda o global (a trilha não
    troca de humor no meio de um terror). Fase do arco pela posição:
    início/meio/clímax/fim, com multiplicador de intensidade.
    """
    scene_texts = []
    for s in scenes or []:
        if isinstance(s, dict):
            scene_texts.append(" ".join(str(s.get(k) or "") for k in
                                        ("title", "narration", "dialogue",
                                         "location", "prompt")))
        else:
            scene_texts.append(str(s))
    full = (text or "") + " " + " ".join(scene_texts)
    scores = mood_scores(full)
    ranked = sorted(scores.items(), key=lambda kv: -kv[1]["score"])
    top_mood, top = ranked[0]
    if top["score"] == 0:
        top_mood = "documentario_neutro"
    total_hits = sum(v["score"] for v in scores.values()) or 1
    intensity = round(min(1.0, 0.35 + 0.65 * top["score"] / max(total_hits, 4)), 2)
    arc = []
    n = len(scene_texts)
    for i, stext in enumerate(scene_texts):
        pos = i / max(n - 1, 1) if n > 1 else 0.0
        phase, mult = (("inicio", 0.75) if pos < 0.25 else
                       ("meio", 0.9) if pos < 0.65 else
                       ("climax", 1.15) if pos < 0.9 else ("fim", 0.7))
        s_scores = mood_scores(stext)
        s_top, s_val = max(s_scores.items(), key=lambda kv: kv[1]["score"])
        mood = top_mood
        if (s_val["score"] >= 2 and s_top != top_mood
                and s_top not in INCOMPATIBLE.get(top_mood, set())):
            mood = s_top
        arc.append({"scene": i, "phase": phase, "mood": mood,
                    "intensity": round(min(1.0, intensity * mult), 2),
                    "matched": s_val["matched"] if mood == s_top else []})
    return {"mood": top_mood, "label": MOODS[top_mood]["label"],
            "intensity": intensity,
            "matched": top["matched"],
            "scores": {m: v["score"] for m, v in scores.items() if v["score"]},
            "arc": arc,
            "incompatible_blocked": sorted(INCOMPATIBLE.get(top_mood, set()))}


# ------------------------------------------------------------- bancos
def _license_ok(license_text):
    lic = _norm(license_text)
    if not lic or "ver pagina" in lic:
        return False
    if any(bad in lic for bad in ("nc", "nd", "noncommercial", "no deriv")):
        # "CC BY-NC"/"BY-ND" fora; cuidado p/ não barrar "cc by" puro
        if re.search(r"\b(nc|nd)\b|-nc|-nd", lic):
            return False
    return any(ok in lic for ok in
               ("cc0", "cc by", "public", "dominio", "pixabay", "pexels",
                "freesound", "creative commons"))


def score_bank_track(item, mood):
    """0–1; faixa incompatível com o clima = 0 (rejeitada, não penalizada)."""
    spec = MOODS[mood]
    hay = _norm(" ".join(str(item.get(k) or "") for k in
                         ("title", "creator", "source")))
    if any(re.search(rf"\b{re.escape(_norm(f))}\b", hay)
           for f in spec["forbidden"].split()):
        return 0.0, "incompativel com o clima"
    if not _license_ok(item.get("license") or ""):
        return 0.0, "licenca nao confirmada/comercial"
    good = [g for g in spec["bank_good"].split()
            if re.search(rf"\b{re.escape(g)}\b", hay)]
    score = 0.35 + 0.16 * len(good)
    return round(min(score, 1.0), 3), f"tags do clima: {', '.join(good) or 'nenhuma'}"


def choose_bank_track(mood, search_fn=None, limit=8):
    """Melhor faixa livre do clima, ou None (aí compõe). Nunca levanta."""
    search_fn = search_fn or (lambda q: stock.search("audio", q, limit=limit))
    try:
        results = search_fn(MOODS[mood]["bank_query"]).get("results", [])
    except Exception:
        return None, []
    scored = []
    for item in results:
        score, why = score_bank_track(item, mood)
        scored.append({**item, "score": score, "why": why})
    scored.sort(key=lambda x: -x["score"])
    best = scored[0] if scored and scored[0]["score"] >= BANK_MIN_SCORE else None
    return best, scored


# ------------------------------------------------- composição procedural
def _note_freq(root, semitones):
    return root * (2 ** (semitones / 12.0))


def _tone(freq, dur, sr, brightness, attack=0.4, decay_tau=None):
    """Tom sintetizado: fundamental + harmônicos (brilho) com envelope."""
    t = np.arange(int(dur * sr)) / sr
    y = np.sin(2 * np.pi * freq * t)
    for h in range(2, 6):
        y = y + (brightness ** (h - 1)) * 0.45 / h * np.sin(2 * np.pi * freq * h * t)
    env = np.minimum(1.0, t / max(attack, 0.01))
    if decay_tau:
        env = env * np.exp(-t / decay_tau)
    else:  # release suave no fim do acorde
        rel = np.minimum(1.0, (dur - t) / 0.6)
        env = env * np.clip(rel, 0, 1)
    return (y * env).astype(np.float32)


def compose_melody(mood, duration, out_path=None, seed=42, intensity=0.7,
                   arc=None, ambient=False):
    """Compõe melodia original livre no clima pedido (stereo, 44,1 kHz).

    Pads de acorde + baixo + melodia em passeio aleatório semeado dentro
    da escala do clima. Terror: menor, lento, grave, dissonância leve.
    Épico: maior, arpejos ascendentes, harmônicos brilhantes. Devolve
    (caminho, metadados) ou só metadados se out_path for None (amostras
    em ``samples`` p/ testes/mixagem sem arquivo)."""
    mood = LEGACY_MOODS.get(mood, mood)
    spec = MOODS.get(mood, MOODS["documentario_neutro"])
    p = spec["music"]
    duration = max(2.0, float(duration))
    rng = np.random.default_rng(seed)
    n = int(duration * SR)
    left = np.zeros(n, dtype=np.float32)
    right = np.zeros(n, dtype=np.float32)
    beat = 60.0 / p["bpm"]
    bar = beat * 4
    if ambient:
        # Ambiente sem batida: acordes longos que respiram, sem melodia
        # ritmada nem pulso de baixo (pedido do Teilon, 14 dez 2026).
        bar = max(bar * 2, 8.0)
    scale = p["scale"]
    # arco: intensidade por trecho (início suave -> clímax -> fim suave)
    def arc_gain(t):
        if arc:
            idx = min(len(arc) - 1, int(t / duration * len(arc)))
            return 0.55 + 0.65 * arc[idx].get("intensity", intensity)
        pos = t / duration
        return 0.7 + 0.5 * math.sin(math.pi * min(pos * 1.15, 1.0)) * intensity
    # pads + baixo por compasso
    t0, bar_i = 0.0, 0
    while t0 < duration:
        degree = p["progression"][bar_i % len(p["progression"])]
        chord = [degree, degree + scale[2 % len(scale)],
                 degree + scale[4 % len(scale)]]
        if p["dissonance"] > 0 and rng.random() < p["dissonance"]:
            chord.append(degree + 1)  # 2ª menor: tensão de terror
        seg_dur = min(bar + 0.6, duration - t0 + 0.6)
        start = int(t0 * SR)
        for j, semi in enumerate(chord):
            freq = _note_freq(p["root"] * 2, semi + p["register"])
            tone = _tone(freq, seg_dur, SR, p["brightness"], attack=bar * 0.35)
            end = min(n, start + len(tone))
            pan = 0.35 + 0.3 * (j / max(len(chord) - 1, 1))
            g = 0.10 * arc_gain(t0)
            left[start:end] += tone[:end - start] * g * (1 - pan * 0.4)
            right[start:end] += tone[:end - start] * g * (0.6 + pan * 0.4)
        bass = _tone(_note_freq(p["root"], degree + p["register"]),
                     seg_dur, SR, p["brightness"] * 0.4, attack=0.25)
        end = min(n, start + len(bass))
        left[start:end] += bass[:end - start] * 0.16 * arc_gain(t0)
        right[start:end] += bass[:end - start] * 0.16 * arc_gain(t0)
        t0 += bar
        bar_i += 1
    # melodia: passeio na escala, ritmo por densidade do clima
    # (no modo ambiente não há melodia: só pads longos, sem batida)
    step = beat / (2 if p["density"] > 0.75 else 1)
    if ambient:
        step = duration + 1  # pula o laço da melodia
    degree_idx = len(scale) // 2
    t = beat  # entra depois do primeiro acorde
    while t < duration - step:
        if rng.random() < p["density"]:
            degree_idx = int(np.clip(
                degree_idx + rng.choice([-2, -1, -1, 0, 1, 1, 2]),
                0, len(scale) * 2 - 1))
            semi = scale[degree_idx % len(scale)] + 12 * (degree_idx // len(scale))
            freq = _note_freq(p["root"] * 4, semi + p["register"])
            note_dur = step * rng.choice([1, 1, 2])
            tone = _tone(freq, note_dur + 0.4, SR, p["brightness"],
                         attack=0.03, decay_tau=note_dur * 0.9)
            start = int(t * SR)
            end = min(n, start + len(tone))
            g = 0.13 * arc_gain(t)
            pan = rng.uniform(0.35, 0.65)
            left[start:end] += tone[:end - start] * g * (1 - pan * 0.3)
            right[start:end] += tone[:end - start] * g * (0.7 + pan * 0.3)
        t += step
    stereo = np.stack([left, right], axis=1)
    # fades + normalização p/ cama sob voz (~-20 dBFS RMS)
    fade = int(min(1.2, duration / 4) * SR)
    if fade > 0:
        ramp = np.linspace(0, 1, fade, dtype=np.float32).reshape(-1, 1)
        stereo[:fade] *= ramp
        stereo[-fade:] *= ramp[::-1]
    rms = float(np.sqrt(np.mean(stereo ** 2))) or 1.0
    stereo *= (10 ** (-20 / 20.0)) / rms
    peak = float(np.max(np.abs(stereo))) or 1.0
    if peak > 0.95:
        stereo *= 0.95 / peak
    meta = {"source": "composicao_propria", "mood": mood,
            "label": spec["label"], "duration_seconds": round(duration, 2),
            "bpm": p["bpm"], "scale_semitones": scale,
            "license": "Composição original Beyond Studio AI (livre de direitos)",
            "creator": "Agente de Orquestra (síntese procedural)",
            "title": f"{'Ambiente' if ambient else 'Melodia'} original — {spec['label']}",
            "ambient_no_beat": bool(ambient),
            "page": "", "seed": seed, "intensity": intensity}
    if out_path:
        write_wav(out_path, stereo, SR)
        meta["path"] = str(out_path)
        return Path(out_path), meta
    meta["samples"] = stereo
    return None, meta


# ------------------------------------------------------------- mixagem
def _decode_to_wav(path, tmpdir):
    path = Path(path)
    if path.suffix.lower() == ".wav":
        return path
    out = Path(tmpdir) / (path.stem + "_decoded.wav")
    subprocess.run([config.FFMPEG, "-y", "-v", "error", "-i", str(path),
                    "-ar", str(SR), str(out)], check=True,
                   capture_output=True, text=True)
    return out


def _to_stereo(data, sr):
    if sr != SR:  # reamostra simples (voz Kokoro vem a 24 kHz)
        n_out = int(len(data) * SR / sr)
        x_old = np.linspace(0, 1, len(data))
        x_new = np.linspace(0, 1, n_out)
        if data.ndim == 1:
            data = np.interp(x_new, x_old, data).astype(np.float32)
        else:
            data = np.stack([np.interp(x_new, x_old, data[:, c])
                             for c in range(data.shape[1])], axis=1)
    if data.ndim == 1:
        return np.stack([data, data], axis=1).astype(np.float32)
    if data.shape[1] == 1:
        return np.repeat(data, 2, axis=1).astype(np.float32)
    return data[:, :2].astype(np.float32)


def ducking_gain(voice_stereo, base_db=-16.0, duck_db=-9.0, sr=SR):
    """Ganho da trilha por amostra: base sob silêncio, abaixa sob a voz.

    Envelope RMS em janelas de 50 ms, suavizado (ataque rápido p/ não
    cobrir a primeira sílaba, release lento p/ não bombear)."""
    mono = np.mean(np.abs(voice_stereo), axis=1)
    win = max(1, int(sr * 0.05))
    n_win = int(np.ceil(len(mono) / win))
    padded = np.pad(mono, (0, n_win * win - len(mono)))
    rms = np.sqrt(np.mean(padded.reshape(n_win, win) ** 2, axis=1))
    active = np.clip((rms - 0.015) / 0.06, 0, 1)  # 0 silêncio -> 1 fala
    # suavização assimétrica
    smooth = np.zeros_like(active)
    cur = 0.0
    for i, a in enumerate(active):
        cur += (a - cur) * (0.65 if a > cur else 0.12)
        smooth[i] = cur
    gain_win = 10 ** ((base_db + duck_db * smooth) / 20.0)
    return np.repeat(gain_win, win)[:len(mono)].astype(np.float32)


def mix_with_ducking(voice_path, music, out_path, duration=None,
                     base_db=-16.0, duck_db=-9.0, fade_seconds=0.8,
                     quiet_windows=None, quiet_db=-24.0):
    """Voz + trilha (arquivo ou amostras stereo) com ducking e fades.

    A voz manda: trilha em ``base_db`` nas pausas e ``base+duck`` dB
    durante a fala. Saída WAV (ou MP3 se out_path terminar .mp3)."""
    with tempfile.TemporaryDirectory() as tmp:
        voice, vsr = read_wav(_decode_to_wav(voice_path, tmp))
        voice = _to_stereo(voice, vsr)
        if isinstance(music, (str, Path)):
            mdata, msr = read_wav(_decode_to_wav(music, tmp))
            music = _to_stereo(mdata, msr)
        else:
            music = _to_stereo(np.asarray(music, dtype=np.float32), SR)
    n = int(duration * SR) if duration else len(voice)
    if len(voice) < n:
        voice = np.pad(voice, ((0, n - len(voice)), (0, 0)))
    voice = voice[:n]
    if len(music) < n:  # loop com crossfade curto p/ não clicar
        reps = int(np.ceil(n / max(len(music), 1)))
        music = np.tile(music, (reps, 1))
    music = music[:n]
    gain = ducking_gain(voice, base_db=base_db, duck_db=duck_db)
    for win_start, win_end in (quiet_windows or []):
        # Duck especial (ex.: pale blue dot): música quase some, com
        # entrada/saída suaves de 1,5s para não cortar de repente.
        i0, i1 = int(win_start * SR), min(n, int(win_end * SR))
        if i1 <= i0:
            continue
        target = gain[i0:i1] * (10 ** (quiet_db / 20.0))  # relativo à base
        ramp = int(1.0 * SR)
        env = np.ones(i1 - i0, dtype=np.float32)
        env[:ramp] = np.linspace(1, 0, min(ramp, len(env)))
        env[-ramp:] = np.linspace(0, 1, min(ramp, len(env)))
        gain[i0:i1] = gain[i0:i1] * (1 - env) + target * env
    mix = voice + music * gain.reshape(-1, 1)
    fade = int(min(fade_seconds, n / SR / 4) * SR)
    if fade > 0:
        ramp = np.linspace(0, 1, fade, dtype=np.float32).reshape(-1, 1)
        mix[:fade] *= ramp
        mix[-fade:] *= ramp[::-1]
    peak = float(np.max(np.abs(mix))) or 1.0
    if peak > 0.98:
        mix *= 0.98 / peak
    out_path = Path(out_path)
    if out_path.suffix.lower() == ".mp3":
        wav_tmp = out_path.with_suffix(".tmp.wav")
        write_wav(wav_tmp, mix, SR)
        subprocess.run([config.FFMPEG, "-y", "-v", "error", "-i", str(wav_tmp),
                        "-codec:a", "libmp3lame", "-b:a", "160k",
                        str(out_path)], check=True, capture_output=True, text=True)
        wav_tmp.unlink(missing_ok=True)
    else:
        write_wav(out_path, mix, SR)
    return out_path


def render_scene_audio(scene, duration, out_path, voice_path=None,
                       seed=42, search_banks=False, ambient=False):
    """Áudio de uma cena: clima da cena -> melodia composta (ou banco,
    se search_banks) -> mix com a voz e ducking. Sem voz, só a trilha."""
    text = " ".join(str(scene.get(k) or "") for k in
                    ("title", "narration", "dialogue", "location"))
    mood = scene.get("music_mood") or classify_mood(text)["mood"]
    mood = LEGACY_MOODS.get(mood, mood)
    if mood not in MOODS:
        mood = classify_mood(text)["mood"]
    intensity = float(scene.get("music_intensity") or 0.7)
    track_meta, samples = None, None
    if search_banks:
        best, _ = choose_bank_track(mood)
        if best:
            try:
                src = stock.download_cached(best["url"], ".mp3")
                with tempfile.TemporaryDirectory() as tmp:
                    data, sr = read_wav(_decode_to_wav(src, tmp))
                samples = _to_stereo(data, sr)
                track_meta = {"source": "banco_livre", "mood": mood,
                              "title": best.get("title"), "creator": best.get("creator"),
                              "license": best.get("license"),
                              "page": best.get("page"), "score": best["score"]}
            except Exception:
                samples = None
    if samples is None:
        _, meta = compose_melody(mood, duration, seed=seed, intensity=intensity,
                                 ambient=ambient)
        samples, track_meta = meta.pop("samples"), meta
    if voice_path and Path(voice_path).exists():
        mix_with_ducking(voice_path, samples, out_path, duration=duration)
    else:
        n = int(duration * SR)
        bed = samples[:n] if len(samples) >= n else np.pad(
            samples, ((0, n - len(samples)), (0, 0)))
        gain = 10 ** (-6 / 20.0)  # sem voz, trilha um pouco mais presente
        write_wav(out_path, bed * gain, SR)
    return Path(out_path), track_meta


# ---------------------------------------------------------------- plano
def plan_orchestra(script, scenes=None, duration_seconds=60,
                   search_banks=True, humanize_amount=0.10, search_fn=None):
    """Plano do agente: clima/arco, trilha escolhida ou composição,
    parâmetros de mixagem e de humanização da voz. Não renderiza."""
    analysis = classify_mood(script, scenes)
    mood = analysis["mood"]
    chosen, candidates = (None, [])
    if search_banks:
        chosen, candidates = choose_bank_track(mood, search_fn=search_fn)
    if chosen:
        track = {"decision": "banco_livre", "title": chosen.get("title"),
                 "creator": chosen.get("creator"), "license": chosen.get("license"),
                 "source": chosen.get("source"), "page": chosen.get("page"),
                 "url": chosen.get("url"), "score": chosen["score"],
                 "why": chosen["why"]}
    else:
        p = MOODS[mood]["music"]
        track = {"decision": "composicao_propria",
                 "title": f"Melodia original — {MOODS[mood]['label']}",
                 "creator": "Agente de Orquestra (síntese procedural)",
                 "license": "Composição original Beyond Studio AI (livre de direitos)",
                 "source": "composicao_propria", "page": "",
                 "why": ("nenhuma faixa de banco adequada ao clima "
                         f"(mínimo {BANK_MIN_SCORE})" if search_banks
                         else "busca em bancos desligada"),
                 "composition": {"bpm": p["bpm"], "scale_semitones": p["scale"],
                                 "progression": p["progression"],
                                 "brightness": p["brightness"],
                                 "density": p["density"],
                                 "dissonance": p["dissonance"]}}
    from . import voice_humanize
    return {
        "agent": "AGENTE DE ORQUESTRA",
        "rule": "a música encaixa no conteúdo; clima incompatível é rejeitado",
        "mood": mood, "label": analysis["label"],
        "intensity": analysis["intensity"], "matched": analysis["matched"],
        "scores": analysis["scores"], "arc": analysis["arc"],
        "incompatible_blocked": analysis["incompatible_blocked"],
        "duration_seconds": duration_seconds,
        "track": track,
        "bank_query": MOODS[mood]["bank_query"],
        "candidates": [{k: c.get(k) for k in
                        ("title", "creator", "license", "source", "page",
                         "score", "why")} for c in candidates[:8]],
        "mix": {"ducking": True, "music_base_db": -16, "duck_db": -9,
                "fade_seconds": 0.8,
                "note": "trilha abaixa sob a voz e volta nas pausas"},
        "voice_humanize": voice_humanize.params(humanize_amount),
        "attribution": (f"{track['title']} — {track['creator']} "
                        f"({track['license']})"),
    }
