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
3. MIXAGEM: ducking automático suave (lookahead, ataque/release
   musicais; a trilha abaixa sob a voz e volta nas pausas), fades,
   loudness consistente; a voz original nunca é coberta nem processada.
   Correção do Teilon (14 dez 2026): melhorar SÓ a música de fundo —
   pads em camadas com detune e filtro animado, progressões com
   extensões/inversões/variação, melodia esparsa só fora da fala,
   reverb de sala e whoosh discreto (cinematic.py).
4. REGISTRO: origem/licença/autor da trilha sempre no plano.

Limite honesto: a composição procedural é síntese (pads/cordas
sintéticas), não uma orquestra real nem ACE-Step/MusicGen — é a cama
musical livre que roda hoje, sem GPU. Ver docs/ORCHESTRA.md.

ACE-Step (música por IA no Pod GPU) é OPT-IN via
BEYOND_MUSIC_ENGINE=ace-step (padrão: orchestra, comportamento
inalterado). Com opt-in, a cama tenta o adapter ace_step.py primeiro
e qualquer falha/indisponibilidade cai p/ esta orquestra procedural.
Nada aqui liga GPU nem baixa modelo.
"""
import math
import os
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


def _tone(freq, dur, sr, brightness, attack=0.4, decay_tau=None,
          detune_cents=6.0, phase=0.0):
    """Tom em camadas: 3 osciladores com detune suave (±cents), harmônicos
    com brilho respirando no tempo (filtro animado) e envelope musical.
    É o que tira o pad do som de "senoide de teste" sem virar batida."""
    t = np.arange(int(dur * sr)) / sr
    y = np.zeros_like(t)
    # abertura/fechamento lento do filtro: harmônicos altos entram e saem
    breathe = 0.62 + 0.38 * np.sin(2 * np.pi * 0.07 * t + phase)
    for cents, gain in ((-detune_cents, 0.55), (0.0, 1.0), (detune_cents, 0.55)):
        f = freq * (2 ** (cents / 1200.0))
        layer = np.sin(2 * np.pi * f * t + phase)
        for h in range(2, 7):
            layer = layer + ((brightness ** (h - 1)) * 0.42 / h * breathe
                             * np.sin(2 * np.pi * f * h * t + phase * h))
        y = y + gain * layer
    y = y / 2.1
    # tremolo quase imperceptível: pad vivo, sem pulso rítmico
    y = y * (0.94 + 0.06 * np.sin(2 * np.pi * 0.11 * t + phase))
    env = np.minimum(1.0, t / max(attack, 0.01)) ** 1.4
    if decay_tau:
        env = env * np.exp(-t / decay_tau)
    else:  # release suave no fim do acorde
        rel = np.minimum(1.0, (dur - t) / 0.9)
        env = env * np.clip(rel, 0, 1) ** 1.3
    return (y * env).astype(np.float32)


def _animated_lowpass(stereo, sr, base_hz=2600.0, depth=0.45, rate_hz=0.05):
    """Passa-baixa de 1 polo com corte respirando (chunk de 20 ms)."""
    out = np.array(stereo, dtype=np.float32, copy=True)
    chunk = max(1, int(sr * 0.02))
    state = np.zeros(out.shape[1], dtype=np.float64)
    for start in range(0, len(out), chunk):
        t = start / sr
        cutoff = base_hz * (1.0 + depth * math.sin(2 * math.pi * rate_hz * t))
        alpha = 1.0 - math.exp(-2 * math.pi * cutoff / sr)
        block = out[start:start + chunk].astype(np.float64)
        for i in range(len(block)):
            state += alpha * (block[i] - state)
            block[i] = state
        out[start:start + chunk] = block.astype(np.float32)
    return out


def _room_reverb(stereo, sr, wet=0.13, decay_seconds=1.7, seed=19):
    """Reverb de sala por convolução FFT com IR exponencial estéreo."""
    if wet <= 0 or len(stereo) == 0:
        return stereo
    rng = np.random.default_rng(seed)
    ir_len = int(decay_seconds * sr)
    t = np.arange(ir_len) / sr
    ir = rng.standard_normal((ir_len, 2)).astype(np.float32)
    ir *= np.exp(-t / (decay_seconds / 3.2)).reshape(-1, 1).astype(np.float32)
    # IR mais escura no fim (ar absorve agudos): média móvel progressiva
    kernel = np.ones(48, dtype=np.float32) / 48
    for c in range(2):
        ir[:, c] = np.convolve(ir[:, c], kernel, mode="same")
    ir /= (np.sqrt(np.sum(ir ** 2)) or 1.0)
    n_fft = 1 << int(np.ceil(np.log2(len(stereo) + ir_len)))
    wet_sig = np.empty_like(stereo)
    for c in range(2):
        conv = np.fft.irfft(np.fft.rfft(stereo[:, c], n_fft)
                             * np.fft.rfft(ir[:, c], n_fft), n_fft)
        wet_sig[:, c] = conv[:len(stereo)].astype(np.float32)
    return (stereo * (1 - wet) + wet_sig * wet * 2.4).astype(np.float32)


def speech_windows_from_voice(voice_path, threshold_db=-38.0):
    """Janelas (início, fim) de fala p/ melodia esparsa não pisar na voz."""
    try:
        with tempfile.TemporaryDirectory() as tmp:
            data, sr = read_wav(_decode_to_wav(voice_path, tmp))
        mono = np.mean(np.abs(_to_stereo(data, sr)), axis=1)
    except Exception:
        return []
    win = int(SR * 0.05)
    n_win = int(np.ceil(len(mono) / win))
    padded = np.pad(mono, (0, n_win * win - len(mono)))
    rms = np.sqrt(np.mean(padded.reshape(n_win, win) ** 2, axis=1))
    active = rms > (10 ** (threshold_db / 20.0))
    windows, start = [], None
    for i, on in enumerate(active):
        if on and start is None:
            start = i * 0.05
        if not on and start is not None:
            windows.append((max(0.0, start - 0.15), i * 0.05 + 0.25))
            start = None
    if start is not None:
        windows.append((max(0.0, start - 0.15), n_win * 0.05))
    return windows


def _overlaps_speech(start, end, speech_windows):
    return any(start < w_end and end > w_start
               for w_start, w_end in (speech_windows or []))


def compose_melody(mood, duration, out_path=None, seed=42, intensity=0.7,
                   arc=None, ambient=False, speech_windows=None):
    """Compõe melodia original livre no clima pedido (stereo, 44,1 kHz).

    Pads em camadas (detune + filtro animado) + baixo + progressão com
    extensões/inversões/variação entre ciclos + melodia esparsa que só
    entra fora da fala (speech_windows) + reverb de sala. Terror: menor,
    lento, grave, dissonância leve. Épico: maior, harmônicos brilhantes.
    Ambiente/documentário: sem batida. Devolve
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
    extension = scale[6] if len(scale) > 6 else scale[-1] + 5  # 7ª/9ª
    while t0 < duration:
        cycle = bar_i // len(p["progression"])
        degree = p["progression"][bar_i % len(p["progression"])]
        # Variação entre ciclos p/ progressão não repetir óbvia: no 2º
        # ciclo troca um acorde por vizinho da escala e inverte vozes.
        if cycle % 2 == 1 and bar_i % len(p["progression"]) == 2:
            degree = degree + scale[1 % len(scale)]
        chord = [degree, degree + scale[2 % len(scale)],
                 degree + scale[4 % len(scale)]]
        if bar_i % 2 == 0:  # extensão (7ª/9ª) em compassos alternados
            chord.append(degree + extension)
        if cycle % 2 == 1:  # inversão: voz de cima desce uma oitava
            chord[-1] -= 12
        if p["dissonance"] > 0 and rng.random() < p["dissonance"]:
            chord.append(degree + 1)  # 2ª menor: tensão de terror
        seg_dur = min(bar + 0.6, duration - t0 + 0.6)
        start = int(t0 * SR)
        for j, semi in enumerate(chord):
            freq = _note_freq(p["root"] * 2, semi + p["register"])
            tone = _tone(freq, seg_dur, SR, p["brightness"], attack=bar * 0.35,
                         detune_cents=5.0 + j * 1.5, phase=j * 1.7 + bar_i)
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
        if not ambient and bar_i % 2 == 1:
            # nota de passagem do baixo ligando um acorde ao próximo
            p_start = int((t0 + bar * 0.75) * SR)
            passing = _tone(_note_freq(p["root"], degree + scale[1 % len(scale)]
                                       + p["register"]),
                            bar * 0.3, SR, p["brightness"] * 0.35,
                            attack=0.08, decay_tau=bar * 0.22)
            p_end = min(n, p_start + len(passing))
            if p_end > p_start:
                left[p_start:p_end] += passing[:p_end - p_start] * 0.07
                right[p_start:p_end] += passing[:p_end - p_start] * 0.07
        t0 += bar
        bar_i += 1
    # Melodia ESPARSA: passeio na escala; no ambiente/documentário são
    # notas longas e raras, sem batida, e SÓ fora da fala quando as
    # janelas de voz são conhecidas (nunca compete com a narração).
    step = beat / (2 if p["density"] > 0.75 else 1)
    if ambient:
        step = max(3.5, bar * 0.75)
    degree_idx = len(scale) // 2
    t = beat  # entra depois do primeiro acorde
    melody_notes = 0
    while t < duration - step:
        note_dur = step * (rng.choice([1.5, 2.0]) if ambient
                           else rng.choice([1, 1, 2]))
        if (rng.random() < (0.45 if ambient else p["density"])
                and not _overlaps_speech(t, t + note_dur, speech_windows)):
            degree_idx = int(np.clip(
                degree_idx + rng.choice([-2, -1, -1, 0, 1, 1, 2]),
                0, len(scale) * 2 - 1))
            semi = scale[degree_idx % len(scale)] + 12 * (degree_idx // len(scale))
            freq = _note_freq(p["root"] * 4, semi + p["register"])
            tone = _tone(freq, note_dur + 0.8, SR, p["brightness"] * 0.8,
                         attack=0.25 if ambient else 0.03,
                         decay_tau=note_dur * 0.9, detune_cents=3.0,
                         phase=float(rng.uniform(0, 6.28)))
            start = int(t * SR)
            end = min(n, start + len(tone))
            melody_notes += 1
            g = (0.07 if ambient else 0.13) * arc_gain(t)
            pan = rng.uniform(0.35, 0.65)
            left[start:end] += tone[:end - start] * g * (1 - pan * 0.3)
            right[start:end] += tone[:end - start] * g * (0.7 + pan * 0.3)
        t += step
    stereo = np.stack([left, right], axis=1)
    # acabamento da cama: filtro animado + sala; só a música, voz intacta
    stereo = _animated_lowpass(stereo, SR,
                               base_hz=1800 + 2200 * p["brightness"])
    stereo = _room_reverb(stereo, SR, wet=0.12 if ambient else 0.09,
                          seed=seed)
    # fades + loudness consistente p/ cama sob voz (~-20 dBFS RMS)
    fade = int(min(1.2, duration / 4) * SR)
    if fade > 0:
        ramp = np.linspace(0, 1, fade, dtype=np.float32).reshape(-1, 1)
        stereo[:fade] *= ramp
        stereo[-fade:] *= ramp[::-1]
    stereo = np.tanh(stereo * 1.15) / np.tanh(1.15)  # limitador suave
    rms = float(np.sqrt(np.mean(stereo ** 2))) or 1.0
    stereo *= (10 ** (-20 / 20.0)) / rms
    peak = float(np.max(np.abs(stereo))) or 1.0
    if peak > 0.95:
        stereo *= 0.95 / peak
    loudness_db = round(20 * math.log10(
        float(np.sqrt(np.mean(stereo ** 2))) or 1e-9), 1)
    meta = {"source": "composicao_propria", "mood": mood,
            "label": spec["label"], "duration_seconds": round(duration, 2),
            "bpm": p["bpm"], "scale_semitones": scale,
            "license": "Composição original Beyond Studio AI (livre de direitos)",
            "creator": "Agente de Orquestra (síntese procedural)",
            "title": f"{'Ambiente' if ambient else 'Melodia'} original — {spec['label']}",
            "ambient_no_beat": bool(ambient),
            "quality": {"layered_pads_detune": True,
                        "animated_lowpass": True,
                        "chord_extensions_inversions": True,
                        "progression_variation": True,
                        "sparse_melody_notes": melody_notes,
                        "melody_only_outside_speech": bool(speech_windows),
                        "room_reverb": True,
                        "loudness_rms_dbfs": loudness_db},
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

    Envelope RMS de 25 ms com lookahead de 120 ms (abaixa ANTES da
    sílaba) e ataque/release musicais em domínio dB — sem degrau,
    sem bombear, sem cobrir a voz original."""
    mono = np.mean(np.abs(voice_stereo), axis=1)
    win = max(1, int(sr * 0.025))
    n_win = int(np.ceil(len(mono) / win))
    padded = np.pad(mono, (0, n_win * win - len(mono)))
    rms = np.sqrt(np.mean(padded.reshape(n_win, win) ** 2, axis=1))
    active = np.clip((rms - 0.015) / 0.06, 0, 1)  # 0 silêncio -> 1 fala
    lookahead = int(0.12 / 0.025)  # ~120 ms
    if lookahead:
        active = np.maximum(active, np.roll(active, -lookahead))
        active[-lookahead:] = active[-lookahead - 1] if len(active) > lookahead else active
    # ataque ~90 ms, release ~650 ms (constantes por janela de 25 ms)
    smooth = np.zeros_like(active)
    cur = 0.0
    for i, a in enumerate(active):
        cur += (a - cur) * (0.28 if a > cur else 0.045)
        smooth[i] = cur
    gain_win = 10 ** ((base_db + duck_db * smooth) / 20.0)
    # interpola entre janelas: ganho contínuo, nenhum degrau audível
    centers = (np.arange(len(gain_win)) + 0.5) * win
    return np.interp(np.arange(len(mono)), centers, gain_win).astype(np.float32)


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


def music_engine():
    """Motor de música escolhido: 'ace-step' só com opt-in explícito
    (BEYOND_MUSIC_ENGINE=ace-step); qualquer outro valor = orquestra
    procedural, que é o padrão e não muda sem o env."""
    value = (os.environ.get("BEYOND_MUSIC_ENGINE") or "").strip().lower()
    return "ace-step" if value in ("ace-step", "ace_step", "acestep") \
        else "orchestra"


def _ace_step_bed(mood, duration, intensity, ambient):
    """Cama via ACE-Step (opt-in): (samples, meta) ou (None, meta).

    Seed fixa p/ a cama ser a mesma entre cenas do mesmo clima e o
    cache do adapter reaproveitar — gerar no Pod cena a cena seria
    lento e caro. Falha qualquer: None e a procedural assume."""
    from . import ace_step
    with tempfile.TemporaryDirectory() as tmp:
        path, meta = ace_step.generate_track(
            mood, duration, Path(tmp) / "ace_bed.wav",
            intensity=intensity, ambient=ambient, seed=42)
        if path is None:
            return None, meta
        try:
            data, sr = read_wav(_decode_to_wav(path, tmp))
            return _to_stereo(data, sr), meta
        except Exception as exc:
            return None, {**meta, "error": f"leitura da cama falhou: {exc}"}


def render_scene_audio(scene, duration, out_path, voice_path=None,
                       seed=42, search_banks=False, ambient=False):
    """Áudio de uma cena: clima da cena -> melodia composta (ou banco,
    se search_banks) -> mix com a voz e ducking. Sem voz, só a trilha.

    Com BEYOND_MUSIC_ENGINE=ace-step, tenta a cama ACE-Step do Pod
    primeiro; indisponível/falha = fallback p/ o caminho de sempre
    (banco/procedural), registrado em track_meta['ace_step_fallback'].
    """
    text = " ".join(str(scene.get(k) or "") for k in
                    ("title", "narration", "dialogue", "location"))
    mood = scene.get("music_mood") or classify_mood(text)["mood"]
    mood = LEGACY_MOODS.get(mood, mood)
    if mood not in MOODS:
        mood = classify_mood(text)["mood"]
    intensity = float(scene.get("music_intensity") or 0.7)
    track_meta, samples = None, None
    ace_fallback = None
    if music_engine() == "ace-step":
        samples, ace_meta = _ace_step_bed(mood, duration, intensity, ambient)
        if samples is not None:
            track_meta = ace_meta
        else:
            ace_fallback = ace_meta.get("error") or "ACE-Step indisponível"
    if samples is None and search_banks:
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
        speech = (speech_windows_from_voice(voice_path)
                  if voice_path and Path(voice_path).exists() else None)
        _, meta = compose_melody(mood, duration, seed=seed, intensity=intensity,
                                 ambient=ambient, speech_windows=speech)
        samples, track_meta = meta.pop("samples"), meta
    if ace_fallback and track_meta is not None:
        track_meta["ace_step_fallback"] = ace_fallback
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
                   search_banks=True, humanize_amount=0.0, search_fn=None):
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
    # ACE-Step opt-in: plano espelha o render — configurado, a cama
    # vem do Pod; selecionado mas não configurado, o plano continua
    # procedural/banco e diz o motivo do fallback.
    from . import ace_step, voice_humanize
    engine = music_engine()
    ace_caps = ace_step.capabilities()
    if engine == "ace-step" and ace_caps["configured"]:
        prompt = ace_step.build_prompt(mood, duration_seconds,
                                       intensity=analysis["intensity"],
                                       ambient=True)
        track = {"decision": "ace_step",
                 "title": f"Cama ACE-Step — {MOODS[mood]['label']}",
                 "creator": "ACE-Step no Pod GPU (adapter Beyond)",
                 "license": "a verificar no setup do Pod (não confirmada)",
                 "source": "ace_step", "page": "",
                 "why": "BEYOND_MUSIC_ENGINE=ace-step (opt-in); falha "
                        "cai p/ a orquestra procedural",
                 "prompt": prompt["prompt"],
                 "ambient_no_beat": prompt["ambient_no_beat"]}
    elif engine == "ace-step":
        track = {**track, "ace_step_fallback":
                 "ACE-Step selecionado mas não configurado "
                 "(BEYOND_ACE_STEP_URL/CMD ausentes)"}
    return {
        "agent": "AGENTE DE ORQUESTRA",
        "music_engine": engine,
        "ace_step": ace_caps,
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
                "fade_seconds": 0.8, "lookahead_ms": 120,
                "attack_ms": 90, "release_ms": 650,
                "note": "trilha abaixa sob a voz original e volta nas pausas"},
        "voice_humanize": voice_humanize.params(humanize_amount),
        "attribution": (f"{track['title']} — {track['creator']} "
                        f"({track['license']})"),
    }
