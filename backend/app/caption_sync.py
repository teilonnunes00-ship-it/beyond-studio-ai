"""Agente de Sincronia de Legendas — enquadra a legenda com o áudio.

Em vez de estimar o tempo de cada palavra proporcionalmente, este agente
ouve a narração gerada com o Whisper (faster-whisper, base CPU int8,
word timestamps) e alinha o texto do ROTEIRO às palavras reconhecidas:
o texto exibido é sempre o do roteiro (o Whisper pode errar a palavra),
mas os tempos vêm da voz real. Casamento por alinhamento de sequências
(SequenceMatcher sobre palavras normalizadas), tolerante a palavra
reconhecida errada, inserida ou comida; palavras sem par têm o tempo
interpolado entre os vizinhos casados.

Fallback honesto: Whisper indisponível, áudio sem voz reconhecível ou
alinhamento fraco demais -> devolve None e o pipeline usa a estimativa
proporcional de subtitles.word_timings, registrando o método usado.
Desligar: BEYOND_CAPTION_SYNC=0.
"""
import os, re, subprocess, tempfile, unicodedata
from difflib import SequenceMatcher
from pathlib import Path

from . import config

ENABLED = os.getenv("BEYOND_CAPTION_SYNC", "1") not in ("0", "false", "no")
MODEL = os.getenv("BEYOND_WHISPER_MODEL", "base")
MIN_MATCH_RATIO = 0.45  # abaixo disso o alinhamento não é confiável


def normalize_word(word):
    word = unicodedata.normalize("NFKD", str(word).lower())
    word = "".join(c for c in word if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]", "", word)


def align_words(script_words, heard):
    """Alinha palavras do roteiro [(texto)] às ouvidas [(texto, ini, fim)].

    Retorna (timings, ratio): timings = [(palavra_roteiro, ini, fim)]
    monotônicos, cobrindo todas as palavras do roteiro; ratio = fração
    de palavras do roteiro casadas diretamente com uma ouvida.
    """
    if not script_words:
        return [], 0.0
    if not heard:
        return [], 0.0
    a = [normalize_word(w) for w in script_words]
    b = [normalize_word(w) for w, _, _ in heard]
    matcher = SequenceMatcher(a=a, b=b, autojunk=False)
    anchors = {}  # índice no roteiro -> (ini, fim) ouvido
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            for k in range(i2 - i1):
                anchors[i1 + k] = (heard[j1 + k][1], heard[j1 + k][2])
        elif tag == "replace" and (i2 - i1) == (j2 - j1):
            # mesmo nº de palavras: provavelmente erro de reconhecimento
            # (ex.: "bloop" ouvido como "blue") — usa o tempo mesmo assim
            for k in range(i2 - i1):
                anchors[i1 + k] = (heard[j1 + k][1], heard[j1 + k][2])
    ratio = len(anchors) / len(script_words)
    if not anchors:
        return [], ratio
    # Interpola/extrapola os tempos das palavras sem par.
    times = [None] * len(script_words)
    for i, (ini, fim) in anchors.items():
        times[i] = [ini, max(fim, ini + 0.05)]
    known = sorted(anchors)
    first, last = known[0], known[-1]
    avg = sum(times[i][1] - times[i][0] for i in known) / len(known)
    avg = max(0.12, min(avg, 0.8))
    for i in range(first - 1, -1, -1):  # antes do 1º par: volta no tempo
        fim = times[i + 1][0]
        times[i] = [max(0.0, fim - avg), max(0.05, fim)]
    for i in range(last + 1, len(times)):  # depois do último: avança
        ini = times[i - 1][1]
        times[i] = [ini, ini + avg]
    i = first
    while i < last:  # buracos no meio: divide o intervalo igualmente
        if times[i] is not None and times[i + 1] is None:
            j = i + 1
            while times[j] is None:
                j += 1
            ini, fim = times[i][1], times[j][0]
            span = max(fim - ini, 0.05 * (j - i))
            step = span / (j - i)
            for k in range(i + 1, j):
                times[k] = [ini + step * (k - i - 1), ini + step * (k - i)]
            i = j
        else:
            i += 1
    # Monotonicidade e duração mínima por palavra.
    out, prev = [], 0.0
    for word, (ini, fim) in zip(script_words, times):
        ini = max(ini, prev)
        fim = max(fim, ini + 0.05)
        out.append((word, round(ini, 3), round(fim, 3)))
        prev = ini
    return out, ratio


def transcribe_words(audio_path, language=None):
    """Palavras ouvidas [(texto, ini, fim)] via faster-whisper local.

    Levanta exceção se o Whisper/modelo não estiver disponível — quem
    chama decide o fallback. Não baixa modelo novo se já houver cache.
    """
    audio_path = Path(audio_path)
    with tempfile.TemporaryDirectory() as tmp:
        wav = str(Path(tmp) / "audio16k.wav")
        r = subprocess.run(
            [config.FFMPEG, "-y", "-v", "error", "-i", str(audio_path),
             "-ar", "16000", "-ac", "1", wav], capture_output=True, text=True)
        if r.returncode != 0:
            raise RuntimeError(f"ffmpeg p/ Whisper falhou: {r.stderr[-300:]}")
        import soundfile as sf
        audio, _ = sf.read(wav, dtype="float32")
    from faster_whisper import WhisperModel
    model = WhisperModel(MODEL, device="cpu", compute_type="int8",
                         download_root=str(config.ROOT / "models" / "whisper"))
    segments, _info = model.transcribe(
        audio, language=language, vad_filter=True, word_timestamps=True)
    heard = []
    for seg in segments:
        for w in seg.words or []:
            if w.word.strip():
                heard.append((w.word.strip(), float(w.start), float(w.end)))
    return heard


def sync_scenes(scenes, audio_path, language=None):
    """Tempos reais por cena a partir do áudio final da produção.

    Retorna (timings_por_cena, relatorio) ou (None, relatorio) quando o
    fallback proporcional deve ser usado. timings_por_cena é lista
    paralela a `scenes`, cada item [(palavra, ini, fim)] em tempo
    absoluto do vídeo (ou [] para cena sem fala).
    """
    report = {"method": "estimativa_proporcional", "matched_ratio": 0.0,
              "words": 0, "heard_words": 0, "detail": ""}
    if not ENABLED:
        report["detail"] = "BEYOND_CAPTION_SYNC=0"
        return None, report
    per_scene_words = []
    for scene in scenes:
        text = (scene.get("dialogue") or scene.get("narration") or "").strip()
        per_scene_words.append(text.split())
    script_words = [w for words in per_scene_words for w in words]
    report["words"] = len(script_words)
    if not script_words or not audio_path or not Path(audio_path).exists():
        report["detail"] = "sem roteiro ou sem áudio"
        return None, report
    try:
        heard = transcribe_words(audio_path, language=language)
    except Exception as exc:  # Whisper/modelo indisponível: fallback
        report["detail"] = f"Whisper indisponível: {exc}"[:200]
        return None, report
    report["heard_words"] = len(heard)
    timings, ratio = align_words(script_words, heard)
    report["matched_ratio"] = round(ratio, 3)
    if not timings or ratio < MIN_MATCH_RATIO:
        report["detail"] = (f"alinhamento fraco ({ratio:.0%} das palavras "
                            "casadas); usando estimativa")
        return None, report
    out, pos = [], 0
    for words in per_scene_words:
        out.append(timings[pos:pos + len(words)])
        pos += len(words)
    report["method"] = "whisper_word_timestamps"
    report["detail"] = (f"{ratio:.0%} das palavras casadas com a voz "
                        f"({len(heard)} ouvidas)")
    return out, report
