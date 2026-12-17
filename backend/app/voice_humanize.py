"""Humanização leve da voz TTS (Kokoro) — pedido do Teilon: "~10% mais humana".

Pós-processamento conservador, sem mudar a identidade da voz:
- microvariação de pitch/ritmo por frase (reescala suave por trecho,
  como a entonação natural que o TTS achata);
- pausas naturais inseridas em pontuação (. , ; : ! ? …);
- EQ de presença (realce leve 2–5 kHz, corte de graves <80 Hz e de
  aspereza 6,5–9 kHz);
- compressão suave (joelho macio) p/ nivelar sem esmagar;
- reverberação de sala muito sutil (IR exponencial curta, wet baixo).

``amount=0.10`` é o padrão ("10%"); 0 desliga (devolve o original) e
valores maiores intensificam proporcionalmente (teto interno de
segurança). Só numpy + stdlib: roda sem GPU, custo US$0.
"""
import math
import re
import wave
from pathlib import Path

import numpy as np

DEFAULT_AMOUNT = 0.10
MAX_AMOUNT = 0.30


def _strength(amount):
    """0.10 -> 1.0 (referência); limitado p/ nunca distorcer a voz."""
    return max(0.0, min(float(amount), MAX_AMOUNT)) / DEFAULT_AMOUNT


def read_wav(path):
    """Lê WAV PCM (8/16/24/32 bits) -> (float32 mono/stereo [-1,1], sr)."""
    with wave.open(str(path), "rb") as w:
        sr, ch, width, n = (w.getframerate(), w.getnchannels(),
                            w.getsampwidth(), w.getnframes())
        raw = w.readframes(n)
    if width == 2:
        data = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    elif width == 4:
        data = np.frombuffer(raw, dtype=np.int32).astype(np.float32) / 2147483648.0
    elif width == 1:
        data = (np.frombuffer(raw, dtype=np.uint8).astype(np.float32) - 128) / 128.0
    elif width == 3:
        b = np.frombuffer(raw, dtype=np.uint8).reshape(-1, 3)
        v = b[:, 0].astype(np.int32) | (b[:, 1].astype(np.int32) << 8) \
            | (b[:, 2].astype(np.int32) << 16)
        v = np.where(v >= 1 << 23, v - (1 << 24), v)
        data = v.astype(np.float32) / 8388608.0
    else:
        raise ValueError(f"WAV com {width} bytes/amostra não suportado")
    if ch > 1:
        data = data.reshape(-1, ch)
    return data, sr


def write_wav(path, data, sr):
    data = np.asarray(data, dtype=np.float32)
    if data.ndim == 1:
        data = data.reshape(-1, 1)
    pcm = (np.clip(data, -1.0, 1.0) * 32767).astype(np.int16)
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(data.shape[1])
        w.setsampwidth(2)
        w.setframerate(int(sr))
        w.writeframes(pcm.tobytes())
    return Path(path)


def _resample_segment(seg, factor):
    """Reescala um trecho (pitch+ritmo juntos, como fita): factor>1 =
    mais agudo e mais curto. Reamostragem por FFT (trunca/preenche o
    espectro) em vez de interpolação linear, que aliasava os agudos e
    deixava a fala áspera — uma das "falhas nas falas" do A/B/C."""
    if len(seg) < 64 or abs(factor - 1.0) < 1e-4:
        return seg
    n_out = max(2, int(round(len(seg) / factor)))
    mono = seg.ndim == 1
    cols = [seg] if mono else [seg[:, c] for c in range(seg.shape[1])]
    outs = []
    for col in cols:
        spec = np.fft.rfft(col.astype(np.float64))
        new = np.zeros(n_out // 2 + 1, dtype=np.complex128)
        k = min(len(spec), len(new))
        new[:k] = spec[:k]
        outs.append((np.fft.irfft(new, n_out) * (n_out / len(col)))
                    .astype(np.float32))
    return outs[0] if mono else np.stack(outs, axis=1)


def _fade_edges(seg, sr, fade_ms=12.0):
    """Fade curto nas bordas do trecho p/ a emenda não clicar."""
    n = min(len(seg) // 2, int(sr * fade_ms / 1000.0))
    if n < 2:
        return seg
    ramp = (0.5 - 0.5 * np.cos(np.linspace(0, np.pi, n))).astype(np.float32)
    out = np.array(seg, dtype=np.float32, copy=True)
    if out.ndim == 1:
        out[:n] *= ramp
        out[-n:] *= ramp[::-1]
    else:
        out[:n] *= ramp[:, None]
        out[-n:] *= ramp[::-1, None]
    return out


def _silence_gaps(x, sr, min_gap_s=0.10):
    """Intervalos de silêncio (ini, fim) em amostras: energia 20 ms
    abaixo de -48 dB ou 38 dB sob o percentil alto da fala."""
    mono = x.mean(axis=1) if x.ndim > 1 else x
    win = max(1, int(sr * 0.02))
    n = len(mono) // win
    if n < 2:
        return []
    frames = mono[:n * win].reshape(n, win)
    rms_db = 20 * np.log10(np.sqrt(np.mean(frames ** 2, axis=1)) + 1e-9)
    thr = min(-48.0, float(np.percentile(rms_db, 90)) - 38.0)
    quiet = rms_db < thr
    gaps, start = [], None
    for i, q in enumerate(quiet):
        if q and start is None:
            start = i
        if not q and start is not None:
            if (i - start) * win >= sr * min_gap_s:
                gaps.append((start * win, i * win))
            start = None
    if start is not None and (n - start) * win >= sr * min_gap_s:
        gaps.append((start * win, n * win))
    return gaps


def _phrase_bounds_audio(x, sr, text):
    """Fronteiras das frases ENCAIXADAS no silêncio real do áudio.

    A versão proporcional aos caracteres cortava dentro da palavra
    (no A/B/C, o corte caía em cima de "Because" e inseria pausa no
    meio da frase). Aqui cada fronteira proporcional é movida para o
    centro do silêncio mais próximo; sem silêncio perto, as frases se
    fundem e NÃO há corte — melhor sem variação do que fala quebrada.
    """
    n = len(x)
    rough = _phrase_bounds(n, text)
    if len(rough) <= 1:
        return rough
    gaps = _silence_gaps(x, sr)
    bounds = []
    start = 0
    for i, (_, rough_end, phrase) in enumerate(rough):
        if i == len(rough) - 1:
            bounds.append((start, n, phrase))
            break
        window = max(int(sr * 1.2), int((rough_end - start) * 0.35))
        near = [g for g in gaps
                if abs((g[0] + g[1]) // 2 - rough_end) <= window
                and (g[0] + g[1]) // 2 > start + int(sr * 0.4)]
        if not near:
            # sem silêncio: funde com a próxima frase, sem corte
            rough[i + 1] = (start, rough[i + 1][1],
                            phrase + " " + rough[i + 1][2])
            continue
        cut = min(near, key=lambda g: abs((g[0] + g[1]) // 2 - rough_end))
        end = (cut[0] + cut[1]) // 2
        bounds.append((start, end, phrase))
        start = end
    return [(s, e, p) for s, e, p in bounds if e > s]


def _phrase_bounds(n, text):
    """Fronteiras aproximadas das frases (proporcional aos caracteres)."""
    if not text:
        return [(0, n, "")]
    parts = re.split(r"(?<=[.!?…])\s+", text.strip())
    parts = [p for p in parts if p]
    if len(parts) <= 1:
        return [(0, n, parts[0] if parts else "")]
    total = sum(len(p) for p in parts) or 1
    bounds, pos = [], 0
    for i, p in enumerate(parts):
        end = n if i == len(parts) - 1 else pos + int(n * len(p) / total)
        bounds.append((pos, max(pos + 1, end), p))
        pos = end
    return bounds


def _pause_after(phrase, sr, strength):
    """Pausa natural após a frase, conforme a pontuação final."""
    tail = phrase.rstrip()[-1:] if phrase.strip() else ""
    base = {".": 0.16, "!": 0.18, "?": 0.20, "…": 0.26,
            ",": 0.07, ";": 0.11, ":": 0.11}.get(tail, 0.05)
    return int(sr * base * min(strength, 1.5))


def _eq(data, sr, strength):
    """EQ via FFT: presença +2,5 dB (2–5 kHz), aspereza −2 dB
    (6,5–9 kHz), graves <80 Hz cortados. Escala com a intensidade."""
    mono = data.ndim == 1
    x = data.reshape(-1, 1) if mono else data
    n = len(x)
    freqs = np.fft.rfftfreq(n, 1.0 / sr)
    def shelf(lo, hi, db):
        g = np.ones_like(freqs)
        band = (freqs >= lo) & (freqs <= hi)
        # bordas suaves (cosseno) p/ não criar artefato
        edge = np.minimum((freqs - lo) / max(lo * 0.5, 1), 1.0) * \
            np.minimum((hi - freqs) / max(hi * 0.3, 1), 1.0)
        g[band] = 10 ** ((db * strength * np.clip(edge[band], 0, 1)) / 20.0)
        return g
    gain = shelf(2000, 5000, 2.5) * shelf(6500, 9000, -2.0)
    gain[freqs < 80] *= 0.25
    out = np.empty_like(x)
    for c in range(x.shape[1]):
        out[:, c] = np.fft.irfft(np.fft.rfft(x[:, c]) * gain, n)
    return out[:, 0] if mono else out


def _compress(data, strength):
    """Compressor de joelho macio (threshold −18 dB, razão ~2:1)."""
    thr = 10 ** (-18 / 20.0)
    ratio = 1.0 + 1.0 * min(strength, 1.5)  # 2:1 na referência
    x = np.asarray(data, dtype=np.float32)
    mag = np.abs(x)
    over = mag > thr
    if not over.any():
        return x
    reduced = thr + (mag - thr) / ratio
    gain = np.where(over, reduced / np.maximum(mag, 1e-9), 1.0)
    # suaviza o ganho (ataque/release simples) p/ não bombear
    k = max(1, int(0.005 * 44100))
    kernel = np.ones(k, dtype=np.float32) / k
    if gain.ndim == 1:
        gain = np.convolve(gain, kernel, mode="same")
    else:
        gain = np.stack([np.convolve(gain[:, c], kernel, mode="same")
                         for c in range(gain.shape[1])], axis=1)
    y = x * gain
    peak = np.max(np.abs(y)) or 1.0
    return y * min(1.0, 0.98 / peak)


def _room_reverb(data, sr, strength, seed=7):
    """Sala pequena e sutil: IR de ruído com decaimento ~0,25 s,
    wet ~4% na referência. Não é catedral — é 'quarto de verdade'."""
    mono = data.ndim == 1
    x = data.reshape(-1, 1) if mono else data
    rng = np.random.default_rng(seed)
    ir_len = int(sr * 0.25)
    t = np.arange(ir_len) / sr
    ir = (rng.standard_normal(ir_len) * np.exp(-t * 14.0)).astype(np.float32)
    ir[:int(sr * 0.012)] = 0  # pré-delay: separa voz direta da sala
    ir /= (np.max(np.abs(ir)) or 1.0)
    wet_level = 0.04 * min(strength, 1.5)
    out = np.empty_like(x)
    n_fft = 1 << int(np.ceil(np.log2(len(x) + ir_len)))
    ir_f = np.fft.rfft(ir, n_fft)
    for c in range(x.shape[1]):
        wet = np.fft.irfft(np.fft.rfft(x[:, c], n_fft) * ir_f, n_fft)[:len(x)]
        wet /= (np.max(np.abs(wet)) or 1.0)
        ref = np.max(np.abs(x[:, c])) or 1.0
        out[:, c] = x[:, c] + wet * ref * wet_level
    return out[:, 0] if mono else out


def humanize_samples(data, sr, amount=DEFAULT_AMOUNT, text="", seed=11):
    """Aplica a humanização em amostras float [-1,1] (mono ou stereo)."""
    strength = _strength(amount)
    x = np.asarray(data, dtype=np.float32)
    if strength <= 0 or len(x) == 0:
        return x
    rng = np.random.default_rng(seed)
    # 1) microvariação de pitch/ritmo por frase (±~1,2% na referência,
    #    com leve queda no fim das frases afirmativas — entonação)
    pieces = []
    for start, end, phrase in _phrase_bounds_audio(x, sr, text):
        seg = x[start:end]
        if len(seg) == 0:
            continue
        drift = rng.uniform(-0.012, 0.012) * strength
        if phrase.rstrip().endswith((".", "…")):
            drift -= 0.006 * strength
        elif phrase.rstrip().endswith("?"):
            drift += 0.008 * strength
        pieces.append(_fade_edges(_resample_segment(seg, 1.0 + drift), sr))
        pause = _pause_after(phrase, sr, strength)
        if pause > 0 and end < len(x):
            shape = (pause,) if x.ndim == 1 else (pause, x.shape[1])
            pieces.append(np.zeros(shape, dtype=np.float32))
    y = np.concatenate(pieces) if pieces else x
    # 2) presença + 3) compressão + 4) sala sutil
    y = _eq(y, sr, strength)
    y = _compress(y, strength)
    y = _room_reverb(y, sr, strength)
    peak = np.max(np.abs(y)) or 1.0
    if peak > 0.98:
        y = y * (0.98 / peak)
    return y.astype(np.float32)


def humanize_file(in_path, out_path=None, amount=DEFAULT_AMOUNT, text=""):
    """Humaniza um WAV. amount=0 devolve o arquivo intacto (cópia)."""
    in_path = Path(in_path)
    out_path = Path(out_path) if out_path else in_path
    data, sr = read_wav(in_path)
    y = humanize_samples(data, sr, amount=amount, text=text)
    return write_wav(out_path, y, sr)


def params(amount=DEFAULT_AMOUNT):
    s = _strength(amount)
    return {"amount": float(amount), "strength": round(s, 2),
            "pitch_ritmo_variacao_pct": round(1.2 * s, 2),
            "pausa_frase_ms": int(160 * min(s, 1.5)),
            "eq_presenca_db": round(2.5 * s, 2),
            "compressao": f"{1 + min(s, 1.5):.1f}:1 acima de -18 dB",
            "reverb_sala_wet_pct": round(4 * min(s, 1.5), 1)}
