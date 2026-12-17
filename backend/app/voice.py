"""Preset de voz "emocional limpa" — menos ruído + toques de emoção.

Pedido do Teilon (16 dez 2026), inspirado na atualização do ElevenLabs
(v3: tags de emoção inline tipo [whispers]/[excited], pontuação como
direção de atuação, estabilidade criativa/natural/robusta). Equivalente
aberto e viável em CPU, sem API comercial e sem trocar o padrão:

* LIMPEZA mensurável: redução de ruído por portão espectral (perfil de
  ruído estimado dos trechos silenciosos), de-esser dinâmico, corte de
  graves, EQ de presença e compressão suave — com SNR/piso de ruído
  medidos antes/depois para o supervisor validar.
* EMOÇÃO por clima da cena (diretor de clima existente, orchestra.MOODS):
  prosódia — ritmo, pitch, energia e pausas variam com o clima
  (suspense mais lento e grave com pausas longas; descoberta/revelação
  mais energia e pitch; contemplativo calmo), ênfase em números e
  perguntas, queda de entonação no fim das afirmações. É o equivalente
  honesto das tags: direção de entrega, não atuação humana nem clonagem.

Padrão continua Kokoro ORIGINAL (decisão de 14 dez): este preset só entra
com BEYOND_VOICE_PRESET=emocional_limpa ou opção explícita da produção,
para o Teilon aprovar ouvindo o A/B. Só numpy + stdlib, custo US$0.
"""
import math
import re
from pathlib import Path

import numpy as np

from . import voice_humanize as _vh
from .voice_humanize import read_wav, write_wav

PRESET = "emocional_limpa"
ALIASES = {"emocional_limpa", "emocional-limpa", "clean_emotional"}

# Direção de entrega por clima (equivalente aberto das tags do Eleven v3):
# rate: fator de ritmo/pitch por frase (tape-style, ±poucos %);
# energy_db: ganho de presença; pause: multiplicador das pausas naturais;
# pitch_drift: variação de entonação entre frases; tag: leitura humana.
MOOD_DELIVERY = {
    "terror_suspense": {"rate": 0.96, "energy_db": -1.0, "pause": 1.6,
                        "pitch_drift": 0.006, "tag": "[whispers] suspense"},
    "misterioso": {"rate": 0.97, "energy_db": -0.5, "pause": 1.4,
                   "pitch_drift": 0.008, "tag": "[curious] mistério"},
    "epico_espacial": {"rate": 0.99, "energy_db": 1.0, "pause": 1.15,
                       "pitch_drift": 0.012, "tag": "[amazed] descoberta"},
    "acao": {"rate": 1.04, "energy_db": 1.5, "pause": 0.7,
             "pitch_drift": 0.014, "tag": "[excited] ação"},
    "alegre": {"rate": 1.03, "energy_db": 1.2, "pause": 0.8,
               "pitch_drift": 0.014, "tag": "[cheerfully] alegre"},
    "calmo_natureza": {"rate": 0.97, "energy_db": -0.3, "pause": 1.3,
                       "pitch_drift": 0.007, "tag": "[calmly] contemplativo"},
    "triste_emocional": {"rate": 0.95, "energy_db": -0.8, "pause": 1.5,
                         "pitch_drift": 0.006, "tag": "[thoughtful] emocional"},
    "romantico": {"rate": 0.97, "energy_db": -0.2, "pause": 1.25,
                  "pitch_drift": 0.009, "tag": "[warmly] romântico"},
    "documentario_neutro": {"rate": 1.0, "energy_db": 0.4, "pause": 1.0,
                            "pitch_drift": 0.010, "tag": "[confident] documentário"},
}
LEGACY = {"contemplativo": "calmo_natureza", "tenso": "misterioso",
          "esperançoso": "epico_espacial", "esperancoso": "epico_espacial",
          "melancólico": "triste_emocional", "melancolico": "triste_emocional",
          "suspense": "terror_suspense", "descoberta": "epico_espacial",
          "revelacao": "epico_espacial", "revelação": "epico_espacial"}


def normalize_mood(mood):
    m = (mood or "documentario_neutro").strip().lower()
    m = LEGACY.get(m, m)
    return m if m in MOOD_DELIVERY else "documentario_neutro"


def is_preset(name):
    return (name or "").strip().lower() in ALIASES


# ------------------------------------------------------------------ medição
def _mono(data):
    x = np.asarray(data, dtype=np.float32)
    return x.mean(axis=1) if x.ndim > 1 else x


def measure(data, sr):
    """Medições objetivas p/ supervisor e A/B: piso de ruído (percentil
    baixo da energia por janela), RMS da fala, SNR estimado, pico."""
    x = _mono(data)
    if len(x) == 0:
        return {"duration_s": 0.0, "rms_db": -120.0, "noise_floor_db": -120.0,
                "snr_db": 0.0, "peak_db": -120.0}
    win = max(1, int(sr * 0.02))
    n = len(x) // win
    frames = x[:n * win].reshape(n, win) if n else x.reshape(1, -1)
    rms = np.sqrt(np.mean(frames ** 2, axis=1) + 1e-12)
    rms_db_frames = 20 * np.log10(rms + 1e-9)
    noise = float(np.percentile(rms_db_frames, 10))
    speech = float(np.percentile(rms_db_frames, 90))
    total_rms = float(np.sqrt(np.mean(x ** 2) + 1e-12))
    peak = float(np.max(np.abs(x)) or 1e-9)
    return {"duration_s": round(len(x) / sr, 3),
            "rms_db": round(20 * math.log10(total_rms + 1e-9), 2),
            "noise_floor_db": round(noise, 2),
            "speech_rms_db": round(speech, 2),
            "snr_db": round(speech - noise, 2),
            "peak_db": round(20 * math.log10(peak), 2)}


# ------------------------------------------------------------------ limpeza
def _stft(x, n_fft=1024, hop=256):
    window = np.hanning(n_fft).astype(np.float32)
    frames = []
    for start in range(0, max(1, len(x) - n_fft + 1), hop):
        frames.append(np.fft.rfft(x[start:start + n_fft] * window))
    if not frames:
        frames = [np.fft.rfft(np.pad(x, (0, n_fft - len(x))) * window)]
    return np.array(frames), window


def _istft(spec, window, hop, length):
    n_fft = (spec.shape[1] - 1) * 2
    out = np.zeros(length + n_fft, dtype=np.float64)
    norm = np.zeros(length + n_fft, dtype=np.float64)
    for i, frame in enumerate(spec):
        seg = np.fft.irfft(frame, n_fft) * window
        s = i * hop
        out[s:s + n_fft] += seg
        norm[s:s + n_fft] += window ** 2
    norm[norm < 1e-8] = 1.0
    return (out / norm)[:length].astype(np.float32)


def denoise(data, sr, strength=1.0):
    """Portão espectral: perfil de ruído = mediana dos 15% quadros mais
    silenciosos; ganho suave com piso (nunca zera -> sem artefato musical
    agressivo). strength 1 = referência."""
    mono = np.asarray(data).ndim == 1
    x = np.asarray(data, dtype=np.float32)
    cols = [x] if mono else [x[:, c] for c in range(x.shape[1])]
    outs = []
    for col in cols:
        if len(col) < 2048:
            outs.append(col)
            continue
        spec, window = _stft(col)
        mag = np.abs(spec)
        energy = mag.mean(axis=1)
        k = max(1, int(len(energy) * 0.15))
        quiet = np.argsort(energy)[:k]
        noise = np.median(mag[quiet], axis=0) * (1.6 * strength)
        gain = np.maximum(1.0 - (noise / (mag + 1e-9)) ** 2, 0.12)
        # suaviza o ganho no tempo p/ não bombear
        kernel = np.ones(3, dtype=np.float32) / 3
        gain = np.apply_along_axis(
            lambda g: np.convolve(g, kernel, mode="same"), 0, gain)
        outs.append(_istft(spec * gain, window, 256, len(col)))
    return outs[0] if mono else np.stack(outs, axis=1)


def de_esser(data, sr, threshold_db=-28.0, max_reduction_db=6.0):
    """Reduz sibilância (5,5–9 kHz) só quando ela dispara acima do limiar
    em relação à banda da voz — de-esser dinâmico, não corte fixo."""
    mono = np.asarray(data).ndim == 1
    x = np.asarray(data, dtype=np.float32)
    cols = [x] if mono else [x[:, c] for c in range(x.shape[1])]
    outs = []
    for col in cols:
        if len(col) < 2048:
            outs.append(col)
            continue
        spec, window = _stft(col)
        freqs = np.fft.rfftfreq(1024, 1.0 / sr)
        sib = (freqs >= 5500) & (freqs <= 9000)
        voice = (freqs >= 300) & (freqs <= 3400)
        mag = np.abs(spec)
        sib_e = np.sqrt(np.mean(mag[:, sib] ** 2, axis=1) + 1e-12)
        voice_e = np.sqrt(np.mean(mag[:, voice] ** 2, axis=1) + 1e-12)
        ratio_db = 20 * np.log10(sib_e / (voice_e + 1e-9))
        over = np.clip((ratio_db - threshold_db) / 12.0, 0, 1)
        gain_sib = 10 ** (-max_reduction_db * over / 20.0)
        gain = np.ones_like(mag)
        gain[:, sib] = gain_sib[:, None]
        outs.append(_istft(spec * gain, window, 256, len(col)))
    return outs[0] if mono else np.stack(outs, axis=1)


# ------------------------------------------------------------------ emoção
def _emphasis(phrase):
    """Ênfase de entrega: número, pergunta ou palavra forte = +energia."""
    score = 0.0
    if re.search(r"\d", phrase):
        score += 0.5
    if phrase.rstrip().endswith("?"):
        score += 0.4
    if phrase.rstrip().endswith("!"):
        score += 0.5
    if re.search(r"\b(never|impossible|first|only|forever|nunca|"
                 r"impossível|primeiro|único)\b", phrase, re.I):
        score += 0.3
    return min(score, 1.0)


def emotional_prosody(data, sr, text="", mood="documentario_neutro",
                      amount=1.0, seed=17):
    """Prosódia por clima: ritmo/pitch/energia/pausa por frase."""
    spec = MOOD_DELIVERY[normalize_mood(mood)]
    x = np.asarray(data, dtype=np.float32)
    if len(x) == 0 or amount <= 0:
        return x
    rng = np.random.default_rng(seed)
    pieces = []
    for start, end, phrase in _vh._phrase_bounds(len(x), text):
        seg = x[start:end]
        if len(seg) == 0:
            continue
        drift = rng.uniform(-spec["pitch_drift"], spec["pitch_drift"])
        tail = phrase.rstrip()[-1:] if phrase.strip() else ""
        if tail in ".…":
            drift -= 0.007          # queda afirmativa
        elif tail == "?":
            drift += 0.010          # subida de pergunta
        rate = 1.0 + (spec["rate"] - 1.0) * amount + drift * amount
        seg = _vh._resample_segment(seg, rate)
        gain_db = (spec["energy_db"] + 1.2 * _emphasis(phrase)) * amount
        seg = seg * float(10 ** (gain_db / 20.0))
        pieces.append(seg)
        if end < len(x):
            pause = int(_vh._pause_after(phrase, sr, 1.0)
                        * (1.0 + (spec["pause"] - 1.0) * amount))
            if pause > 0:
                shape = (pause,) if x.ndim == 1 else (pause, x.shape[1])
                pieces.append(np.zeros(shape, dtype=np.float32))
    return np.concatenate(pieces) if pieces else x


def apply_preset(data, sr, text="", mood="documentario_neutro", amount=1.0):
    """Preset completo. Devolve (áudio, relatório de medições)."""
    x = np.asarray(data, dtype=np.float32)
    before = measure(x, sr)
    y = denoise(x, sr, strength=amount)
    y = de_esser(y, sr)
    y = _vh._eq(y, sr, 0.8 * amount)          # presença + corte de graves
    y = emotional_prosody(y, sr, text=text, mood=mood, amount=amount)
    y = _vh._compress(y, 0.9 * amount)
    peak = float(np.max(np.abs(y)) or 1.0)
    if peak > 0.98:
        y = y * (0.98 / peak)
    after = measure(y, sr)
    report = {"preset": PRESET, "mood": normalize_mood(mood),
              "delivery_tag": MOOD_DELIVERY[normalize_mood(mood)]["tag"],
              "before": before, "after": after,
              "noise_reduction_db": round(
                  before["noise_floor_db"] - after["noise_floor_db"], 2),
              "snr_gain_db": round(after["snr_db"] - before["snr_db"], 2)}
    return y.astype(np.float32), report


def apply_preset_file(in_path, out_path=None, text="",
                      mood="documentario_neutro", amount=1.0):
    in_path = Path(in_path)
    out_path = Path(out_path) if out_path else in_path
    data, sr = read_wav(in_path)
    y, report = apply_preset(data, sr, text=text, mood=mood, amount=amount)
    write_wav(out_path, y, sr)
    report["file"] = str(out_path)
    return report


def capabilities():
    return {
        "module": "VOZ — preset emocional limpa",
        "preset": PRESET,
        "default": "Kokoro original, sem processamento (decisão 14 dez); "
                   "preset só com BEYOND_VOICE_PRESET=emocional_limpa ou "
                   "opção explícita da produção, até o Teilon aprovar",
        "inspiration": "ElevenLabs v3: tags de emoção inline, pontuação "
                       "como direção, estabilidade criativa/natural — "
                       "equivalente aberto em CPU, sem API comercial",
        "cleaning": ["portão espectral com perfil de ruído dos silêncios",
                     "de-esser dinâmico 5,5–9 kHz", "EQ de presença",
                     "compressão suave", "medição SNR/piso antes/depois"],
        "emotion_by_mood": {m: s["tag"] for m, s in MOOD_DELIVERY.items()},
        "narrators": {"masculino": "am_michael (atual)",
                      "feminino": "af_heart (Kokoro en-US, a mais natural "
                                  "do modelo p/ documentário; af_bella "
                                  "como alternativa)",
                      "select": "BEYOND_VOICE_NARRATOR=masculino|feminino "
                                "por produção; padrão masculino"},
        "limits": ["emoção é prosódia/pós-processo, não atuação humana",
                   "não é clonagem de voz",
                   "sem risada/sussurro gerado como o Eleven v3"],
    }
