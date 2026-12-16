"""Agente de Sincronia de Legendas — enquadra a legenda com o áudio.

Em vez de estimar o tempo de cada palavra proporcionalmente, este agente
ouve a narração gerada com o Whisper (faster-whisper, base CPU int8,
word timestamps) e alinha o texto do ROTEIRO às palavras reconhecidas:
o texto exibido é sempre o do roteiro (o Whisper pode errar a palavra),
mas os tempos vêm da voz real. Casamento por alinhamento de sequências
(SequenceMatcher sobre palavras normalizadas), tolerante a palavra
reconhecida errada, inserida ou comida; palavras sem par têm o tempo
interpolado entre os vizinhos casados.

Robustez (15 dez 2026): na produção do buraco negro o Whisper caiu
com "Server disconnected" — o faster-whisper tentava conferir o
modelo no HuggingFace (rede) mesmo com o modelo já em cache local, e
uma única transcrição de 10 min sem retry derrubava tudo p/ o
proporcional. Agora: modelo LOCAL primeiro (local_files_only, zero
rede), áudio em blocos de ~90 s com retry por bloco e fallback p/ o
modelo tiny local; um bloco que falhar não derruba os outros.
Fallback honesto final: alinhamento fraco -> estimativa proporcional
de subtitles.word_timings, registrando o método. Desligar:
BEYOND_CAPTION_SYNC=0.
"""
import hashlib, json, os, re, subprocess, tempfile, unicodedata
from difflib import SequenceMatcher
from pathlib import Path

from . import config

ENABLED = os.getenv("BEYOND_CAPTION_SYNC", "1") not in ("0", "false", "no")
MODEL = os.getenv("BEYOND_WHISPER_MODEL", "base")
# beam 1 (greedy): medido 18% mais rápido que o padrão 5, mesmas
# palavras no material de teste; p/ alinhar tempo de palavra do
# roteiro, busca larga não muda o resultado. BEYOND_WHISPER_BEAM=5 volta.
BEAM_SIZE = int(os.getenv("BEYOND_WHISPER_BEAM", "1") or "1")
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


_MODEL_CACHE = {}


def _load_model(name):
    """Modelo do cache local SEM rede; só baixa se não houver cache."""
    if name in _MODEL_CACHE:
        return _MODEL_CACHE[name]
    from faster_whisper import WhisperModel
    root = str(config.ROOT / "models" / "whisper")
    try:
        model = WhisperModel(name, device="cpu", compute_type="int8",
                             download_root=root, local_files_only=True)
    except Exception:
        model = WhisperModel(name, device="cpu", compute_type="int8",
                             download_root=root)
    _MODEL_CACHE[name] = model
    return model


def _transcribe_chunk(model, audio, offset, language):
    segments, _info = model.transcribe(
        audio, language=language, vad_filter=True, word_timestamps=True,
        beam_size=BEAM_SIZE)
    heard = []
    for seg in segments:
        for w in seg.words or []:
            if w.word.strip():
                heard.append((w.word.strip(), offset + float(w.start),
                              offset + float(w.end)))
    return heard


def _transcript_cache_path(audio_path, language, chunk_seconds):
    """Cache de transcrição por CONTEÚDO do áudio (sha256).

    Re-render do editor com a mesma base não retranscreve: Whisper
    custava ~0,5 s por segundo de vídeo a cada montagem."""
    digest = hashlib.sha256()
    with open(audio_path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            digest.update(block)
    key = hashlib.sha256(
        f"{digest.hexdigest()}|{MODEL}|{language}|{chunk_seconds}"
        f"|beam{BEAM_SIZE}".encode()).hexdigest()[:24]
    return config.DATA_DIR / "caption_cache" / f"{key}.json"


def transcribe_words(audio_path, language=None, chunk_seconds=90):
    """Palavras ouvidas [(texto, ini, fim)] via faster-whisper local.

    Blocos de ~90 s (overlap de 2 s, dedupe por tempo), retry por
    bloco e fallback base->tiny local. Resultado cacheado por hash
    do áudio. Levanta só se nada funcionar.
    """
    audio_path = Path(audio_path)
    cache_path = None
    if os.getenv("BEYOND_CAPTION_CACHE", "1") != "0":
        try:
            cache_path = _transcript_cache_path(
                audio_path, language, chunk_seconds)
            if cache_path.exists():
                cached = json.loads(cache_path.read_text(
                    encoding="utf-8"))
                return [(w, float(i), float(f)) for w, i, f in cached]
        except Exception:
            cache_path = None  # cache é otimização, nunca bloqueia
    with tempfile.TemporaryDirectory() as tmp:
        wav = str(Path(tmp) / "audio16k.wav")
        r = subprocess.run(
            [config.FFMPEG, "-y", "-v", "error", "-i", str(audio_path),
             "-ar", "16000", "-ac", "1", wav], capture_output=True, text=True)
        if r.returncode != 0:
            raise RuntimeError(f"ffmpeg p/ Whisper falhou: {r.stderr[-300:]}")
        import soundfile as sf
        audio, sr = sf.read(wav, dtype="float32")
    if getattr(audio, "ndim", 1) > 1:
        audio = audio[:, 0]
    duration = len(audio) / sr
    models = [MODEL] + (["tiny"] if MODEL != "tiny" else [])
    last_exc = None
    for name in models:
        try:
            model = _load_model(name)
        except Exception as exc:
            last_exc = exc
            continue
        heard, failed = [], 0
        step = max(10, int(chunk_seconds))
        starts = list(range(0, max(1, int(duration)), step)) or [0]
        for start_s in starts:
            chunk = audio[int(start_s * sr):int((start_s + step + 2) * sr)]
            if len(chunk) < sr // 4:
                continue
            for attempt in range(2):
                try:
                    heard.extend(_transcribe_chunk(model, chunk,
                                                   float(start_s), language))
                    break
                except Exception as exc:
                    last_exc = exc
                    if attempt == 1:
                        failed += 1
        if heard:
            # dedupe do overlap: mesma palavra em tempos quase iguais
            heard.sort(key=lambda w: w[1])
            deduped = []
            for w in heard:
                if deduped and abs(w[1] - deduped[-1][1]) < 0.35 \
                        and normalize_word(w[0]) == normalize_word(deduped[-1][0]):
                    continue
                deduped.append(w)
            if cache_path is not None:
                try:
                    cache_path.parent.mkdir(parents=True, exist_ok=True)
                    cache_path.write_text(
                        json.dumps(deduped, ensure_ascii=False),
                        encoding="utf-8")
                except OSError:
                    pass
            return deduped
    raise RuntimeError(f"Whisper local falhou: {last_exc}")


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
