"""Preset de voz "emocional limpa" — menos ruído + toques de emoção.

Pedido do Teilon (16 dez 2026), inspirado na atualização do ElevenLabs
(v3: tags de emoção inline tipo [whispers]/[excited], pontuação como
direção de atuação, estabilidade criativa/natural/robusta). Equivalente
aberto e viável em CPU, sem API comercial:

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

Decisão do Teilon (17 dez 2026): a v2 deste preset foi APROVADA ouvindo
o A/B/C e virou o PADRÃO — narrador masculino emocional para ciência,
narradora feminina (af_heart) para mistério/emoção. O Kokoro original
continua como opção EXPLÍCITA (BEYOND_VOICE_PRESET=original ou
voice_preset="original" na cena/produção), sem processamento nenhum.
Só numpy + stdlib, custo US$0.
"""
import math
import re
from pathlib import Path

import numpy as np

from . import voice_humanize as _vh
from .voice_humanize import read_wav, write_wav

PRESET = "emocional_limpa"
PRESET_VERSION = "v2"  # aprovada pelo Teilon em 17 dez 2026 (A/B/C)
DEFAULT_PRESET = PRESET
ALIASES = {"emocional_limpa", "emocional-limpa", "clean_emotional",
           "emocional_limpa_v2", "emocional-limpa-v2"}
# Kokoro original: só com pedido explícito (nunca é mais o padrão).
ORIGINAL = "original"
ORIGINAL_ALIASES = {"original", "kokoro_original", "kokoro-original",
                    "sem_preset", "sem-preset", "none", "off",
                    "desligado", "raw"}

# Narradores do preset aprovado: masculino p/ ciência, feminino
# (af_heart) p/ mistério/emoção. A escolha é da PRODUÇÃO inteira
# (clima dominante), nunca alterna no meio do vídeo.
NARRATOR_VOICES = {
    "masculino": {"en": "am_michael", "pt": "pm_alex",
                  "scene_voice": {"en": "en_us_michael",
                                  "pt": "narrador_ptbr"}},
    "feminino": {"en": "af_heart", "pt": "pf_dora",
                 "scene_voice": {"en": "af_heart", "pt": "pf_dora"}},
}
FEMALE_MOODS = {"misterioso", "terror_suspense", "triste_emocional",
                "romantico"}
_NARRATOR_ALIASES = {
    "masculino": "masculino", "male": "masculino", "michael": "masculino",
    "am_michael": "masculino", "pm_alex": "masculino",
    "feminino": "feminino", "feminina": "feminino", "female": "feminino",
    "af_heart": "feminino", "heart": "feminino", "pf_dora": "feminino",
    "auto": "auto", "automatico": "auto", "automático": "auto",
    "original": "masculino",  # voz original histórica = narrador masculino
}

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


# Siglas que o Kokoro lê errado no contexto (TNT virava "T and T" na
# abertura da Voyager): grafia fonética que ele acerta.
_TTS_SPELL = {"TNT": "tee en tee", "NASA": "Nasa", "DNA": "dee en ay",
              "AI": "A.I.", "GPS": "gee pee ess", "ISS": "I.S.S."}
_ONES = ["zero", "one", "two", "three", "four", "five", "six", "seven",
         "eight", "nine", "ten", "eleven", "twelve", "thirteen",
         "fourteen", "fifteen", "sixteen", "seventeen", "eighteen",
         "nineteen"]
_TENS = ["", "", "twenty", "thirty", "forty", "fifty", "sixty",
         "seventy", "eighty", "ninety"]


def _spell_number(n):
    if n < 20:
        return _ONES[n]
    if n < 100:
        return _TENS[n // 10] + (f"-{_ONES[n % 10]}" if n % 10 else "")
    if n < 1000:
        rest = n % 100
        return f"{_ONES[n // 100]} hundred" + (
            f" {_spell_number(rest)}" if rest else "")
    if n < 10000 and n % 100 == 0:  # 1,500 -> fifteen hundred
        return f"{_spell_number(n // 100)} hundred"
    return None


def normalize_text_for_tts(text):
    """Texto do roteiro -> texto que o TTS fala sem tropeçar.

    Evidência do A/B/C: "TNT" saía "T and T" no masculino; travessão
    virava pausa longa no meio da frase; número com vírgula de milhar
    ("1,500") saía hesitante. Números redondos por extenso, sigla com
    grafia fonética, travessão vira vírgula. O roteiro/legenda não
    mudam — só a entrada do TTS."""
    t = str(text or "")
    t = t.replace("—", ", ").replace("–", ", ").replace("…", ".")
    t = re.sub(r"\s+", " ", t).strip()
    t = re.sub(r"\s+([,.;:!?])", r"\1", t)

    def _num(m):
        raw = m.group(0)
        try:
            n = int(raw.replace(",", ""))
        except ValueError:
            return raw
        spelled = _spell_number(n) if n >= 10 else None
        return spelled if spelled else raw

    t = re.sub(r"\b\d{1,3}(?:,\d{3})+\b|\b\d{2,4}\b", _num, t)
    for sigla, grafia in _TTS_SPELL.items():
        t = re.sub(rf"\b{sigla}\b", grafia, t)
    return t


def normalize_mood(mood):
    m = (mood or "documentario_neutro").strip().lower()
    m = LEGACY.get(m, m)
    return m if m in MOOD_DELIVERY else "documentario_neutro"


def is_preset(name):
    return (name or "").strip().lower() in ALIASES


def is_original(name):
    return (name or "").strip().lower() in ORIGINAL_ALIASES


def resolve_preset(name=None):
    """Preset efetivo da produção.

    Sem pedido (None/vazio) = preset emocional limpa v2, o padrão
    aprovado em 17 dez 2026. "original" explícito = Kokoro sem
    processamento. Valor desconhecido não quebra a produção: cai para
    original (sem processamento), nunca aplica efeito não pedido.
    """
    key = (name or "").strip().lower()
    if not key or key in ALIASES:
        return PRESET
    return ORIGINAL


def normalize_narrator(requested=None):
    """Pedido de narrador -> masculino|feminino|auto (padrão auto)."""
    key = (requested or "").strip().lower()
    if not key:
        return "auto"
    return _NARRATOR_ALIASES.get(key, "auto")


def choose_narrator(mood=None, requested=None, language="en"):
    """Narrador da produção inteira, pelo clima dominante.

    auto (padrão): mistério/emoção -> narradora feminina (af_heart);
    ciência/documentário/ação -> narrador masculino emocional.
    Pedido explícito masculino|feminino sempre vence o clima.
    """
    lang = "pt" if str(language or "en").lower().startswith("pt") else "en"
    mood_key = normalize_mood(mood)
    req = normalize_narrator(requested)
    if req in ("masculino", "feminino"):
        narrator, reason = req, f"pedido explícito da produção ({req})"
    elif mood_key in FEMALE_MOODS:
        narrator = "feminino"
        reason = (f"clima {mood_key} (mistério/emoção) -> narradora "
                  "feminina, decisão de 17 dez 2026")
    else:
        narrator = "masculino"
        reason = (f"clima {mood_key} (ciência/documentário) -> narrador "
                  "masculino emocional, decisão de 17 dez 2026")
    spec = NARRATOR_VOICES[narrator]
    return {"narrator": narrator, "requested": req, "mood": mood_key,
            "language": lang, "kokoro_voice": spec[lang],
            "scene_voice": spec["scene_voice"][lang], "reason": reason}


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
        # conservador: voz sintética já nasce limpa; portão forte só
        # criava artefato musical e PIORAVA o SNR medido (44->41 dB)
        noise = np.median(mag[quiet], axis=0) * (1.15 * strength)
        gain = np.maximum(1.0 - (noise / (mag + 1e-9)) ** 2, 0.35)
        # suaviza o ganho no tempo E na frequência p/ não bombear
        kernel = np.ones(5, dtype=np.float32) / 5
        gain = np.apply_along_axis(
            lambda g: np.convolve(g, kernel, mode="same"), 0, gain)
        gain = np.apply_along_axis(
            lambda g: np.convolve(g, kernel, mode="same"), 1, gain)
        outs.append(_istft(spec * gain, window, 256, len(col)))
    return outs[0] if mono else np.stack(outs, axis=1)


def de_esser(data, sr, threshold_db=-22.0, max_reduction_db=3.0):
    # limiar/redução suaves: a versão anterior tirava ~6 dB da banda
    # de sibilância e comia o "s" (distance/dust/faster soavam moles)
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


def trim_long_pauses(data, sr, max_pause_s=0.50):
    """Encurta silêncios longos demais (lista "distance, fuel, energy"
    vinha com 0,5–0,8 s entre itens — fala picotada). Mantém respiro
    natural até o teto; nunca corta fala, só silêncio medido."""
    x = np.asarray(data, dtype=np.float32)
    gaps = _vh._silence_gaps(x, sr, min_gap_s=max_pause_s)
    if not gaps:
        return x
    keep = int(sr * max_pause_s)
    pieces, pos = [], 0
    for ini, fim in gaps:
        if fim - ini <= keep:
            continue
        cut_ini = ini + keep // 2
        cut_fim = fim - (keep - keep // 2)
        pieces.append(x[pos:cut_ini])
        pos = cut_fim
    pieces.append(x[pos:])
    return np.concatenate([p for p in pieces if len(p)])


def emotional_prosody(data, sr, text="", mood="documentario_neutro",
                      amount=1.0, seed=17):
    """Prosódia por clima: ritmo/pitch/energia/pausa por frase.

    Conservadora depois do A/B/C: cortes só em silêncio real (nunca
    dentro da palavra), variação de ritmo limitada a ±2,5%, ganho por
    frase com fade nas bordas e pausa extra com teto — emoção sem
    quebrar a fala."""
    spec = MOOD_DELIVERY[normalize_mood(mood)]
    x = np.asarray(data, dtype=np.float32)
    if len(x) == 0 or amount <= 0:
        return x
    rng = np.random.default_rng(seed)
    pieces = []
    for start, end, phrase in _vh._phrase_bounds_audio(x, sr, text):
        seg = x[start:end]
        if len(seg) == 0:
            continue
        drift = rng.uniform(-spec["pitch_drift"], spec["pitch_drift"]) / 2
        tail = phrase.rstrip()[-1:] if phrase.strip() else ""
        if tail in ".…":
            drift -= 0.004          # queda afirmativa
        elif tail == "?":
            drift += 0.006          # subida de pergunta
        rate = 1.0 + (spec["rate"] - 1.0) * amount + drift * amount
        rate = float(np.clip(rate, 0.975, 1.025))
        seg = _vh._resample_segment(seg, rate)
        gain_db = (spec["energy_db"] * 0.6
                   + 0.7 * _emphasis(phrase)) * amount
        seg = seg * float(10 ** (gain_db / 20.0))
        pieces.append(_vh._fade_edges(seg, sr))
        if end < len(x):
            # pausa extra só alonga o silêncio que já existe, com teto
            extra = int(_vh._pause_after(phrase, sr, 1.0)
                        * max(0.0, (spec["pause"] - 1.0)) * amount)
            extra = min(extra, int(sr * 0.12))
            if extra > 0:
                shape = (extra,) if x.ndim == 1 else (extra, x.shape[1])
                pieces.append(np.zeros(shape, dtype=np.float32))
    return np.concatenate(pieces) if pieces else x


def apply_preset(data, sr, text="", mood="documentario_neutro", amount=1.0):
    """Preset completo. Devolve (áudio, relatório de medições)."""
    x = np.asarray(data, dtype=np.float32)
    before = measure(x, sr)
    # limpeza só quando há ruído de verdade: em voz sintética limpa
    # (piso < -52 dB) o portão espectral só adicionava artefato
    denoised = before["noise_floor_db"] > -52.0
    y = denoise(x, sr, strength=amount) if denoised else x
    y = de_esser(y, sr)
    y = _vh._eq(y, sr, 0.4 * amount)          # presença leve
    y = emotional_prosody(y, sr, text=text, mood=mood, amount=amount)
    mood_key = normalize_mood(mood)
    max_pause = 0.65 if mood_key in ("terror_suspense", "misterioso",
                                     "triste_emocional") else 0.45
    y = trim_long_pauses(y, sr, max_pause_s=max_pause)
    y = _vh._compress(y, 0.6 * amount)
    peak = float(np.max(np.abs(y)) or 1.0)
    if peak > 0.98:
        y = y * (0.98 / peak)
    after = measure(y, sr)
    report = {"preset": PRESET, "preset_version": PRESET_VERSION,
              "mood": normalize_mood(mood),
              "denoised": denoised,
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
        "preset_version": PRESET_VERSION,
        "default": "preset emocional limpa v2 (aprovado pelo Teilon em "
                   "17 dez 2026 ouvindo o A/B/C); Kokoro original só com "
                   "pedido explícito BEYOND_VOICE_PRESET=original ou "
                   "voice_preset='original' na produção/cena",
        "inspiration": "ElevenLabs v3: tags de emoção inline, pontuação "
                       "como direção, estabilidade criativa/natural — "
                       "equivalente aberto em CPU, sem API comercial",
        "cleaning": ["portão espectral com perfil de ruído dos silêncios",
                     "de-esser dinâmico 5,5–9 kHz", "EQ de presença",
                     "compressão suave", "medição SNR/piso antes/depois"],
        "emotion_by_mood": {m: s["tag"] for m, s in MOOD_DELIVERY.items()},
        "narrators": {"masculino": "am_michael emocional p/ ciência "
                                  "(pt-BR: pm_alex)",
                      "feminino": "af_heart p/ mistério/emoção (Kokoro "
                                  "en-US, a mais natural do modelo p/ "
                                  "documentário; pt-BR: pf_dora; af_bella "
                                  "como alternativa registrada)",
                      "select": "BEYOND_VOICE_NARRATOR=auto|masculino|"
                                "feminino por produção; padrão auto = "
                                "clima dominante decide (mistério/emoção "
                                "-> feminino, ciência -> masculino), "
                                "sem alternar no meio do vídeo",
                      "female_moods": sorted(FEMALE_MOODS)},
        "validation": "supervisor valida piso de ruído/SNR do relatório "
                      "de voz e o agente de áudio confere fala x roteiro",
        "limits": ["emoção é prosódia/pós-processo, não atuação humana",
                   "não é clonagem de voz",
                   "sem risada/sussurro gerado como o Eleven v3"],
    }
