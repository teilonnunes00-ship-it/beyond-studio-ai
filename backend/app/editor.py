"""Editor de timeline: troca de cena por vídeo de banco livre.

Fluxo (pedido do usuário): vídeo gerado → selecionar cena na timeline →
buscar vídeo em banco livre → definir ponto de início do recorte (in-point)
e duração da cena substituta → pré-visualizar → substituir → re-renderizar
mantendo narração/trilha da produção (áudio original da cena, ajustado à
nova duração) e legendas deslocadas conforme o novo timing. A cena
original fica guardada (backup) para desfazer.

Re-render rápido (ITEM 5): assemble_cached renderiza cada cena 1x em
1080p (16:9) com cache por hash em scene_cache/, monta a base por
concat demuxer com stream copy e trata a queima de legenda como etapa
separada/declarada — trocar 1 cena não re-renderiza as outras.

Comportamento de sincronia quando a duração muda:
- A cena nova entra com exatamente a duração definida; cenas seguintes
  deslocam (legendas SRT recalculadas pelos novos timings).
- O áudio da cena substituída é o áudio ORIGINAL da cena (narração+trilha
  já mixados no clipe): se a cena nova for mais longa, silêncio completa o
  fim; se for mais curta, o áudio é cortado — por isso o ideal é duração
  >= narração. O áudio do vídeo de banco é sempre removido.
"""
import hashlib, json, os, re, shutil, subprocess, threading, time
from pathlib import Path
from . import (caption_sync, cinematic, config, db, effects, pipeline,
               retention, smart_placement, stickers, stock, subtitles)
from .engines import SIZES, make_audio

_executor_lock = threading.Lock()
_editing = set()

MIN_DURATION, MAX_DURATION = 1.0, 30.0

# ---------------------------------------------------------- editor rápido
# ITEM 5 (14 dez 2026): re-render só da cena alterada, final 1080p.
# Antes, _rerender chamava pipeline.assemble: TODAS as cenas eram
# normalizadas de novo (720p em 16:9), o concat re-encodava o vídeo
# inteiro e a queima de legenda re-encodava outra vez — num importado
# de 15 min/90 cenas, ~35 min de CPU por troca de 1 cena.
# Agora (assemble_cached):
# 1. cada cena é renderizada 1x na resolução alvo (1920x1080 em 16:9;
#    demais aspectos mantêm o tamanho atual do estúdio) com parâmetros
#    de encode UNIFORMES e guardada em
#    data/storage/<produção>/scene_cache/<hash>.mp4, onde o hash cobre
#    conteúdo da fonte + duração + aspecto + filtergraph (transições/
#    grade) + parâmetros de encode (+ narração/voz quando o clipe é
#    mudo e o áudio é gerado). Cena inalterada = cache hit, sem render.
# 2. a base final é montada por concat demuxer com STREAM COPY quando
#    as assinaturas (codec/resolução/pix_fmt/fps/time_base/áudio) dos
#    segmentos são uniformes; re-encode só como fallback declarado.
# 3. narração/música vêm do áudio já mixado de cada clipe (como no
#    caminho atual); whoosh, quando ligado, é remux só de áudio.
# 4. legenda queimada (ASS) continua exigindo re-encode do vídeo
#    inteiro — ela é uma ETAPA SEPARADA E DECLARADA nas stats
#    (caption_burn/caption_burn_seconds), sobre a base montada por
#    copy. Trocar só o estilo de legenda não re-renderiza cena alguma,
#    mas a queima em si ainda custa proporcional à duração total.
# Desligar: BEYOND_EDITOR_CACHE=0 volta ao pipeline.assemble antigo.
TARGET_SIZES = {"16:9": (1920, 1080), "9:16": (720, 1280), "1:1": (960, 960)}
RENDER_VERSION = 1
ENCODE = {"vcodec": "libx264", "preset": "veryfast", "crf": 20,
          "fps": cinematic.FPS, "pix_fmt": "yuv420p",
          "acodec": "aac", "audio_bitrate": "160k",
          "sample_rate": 48000, "channels": 2, "gop": 48}
_last_render_stats = {}


def target_size(aspect):
    """Resolução alvo do editor: 1080p em 16:9, aspecto respeitado."""
    return TARGET_SIZES.get(aspect or "9:16", TARGET_SIZES["9:16"])


def cache_enabled():
    return os.getenv("BEYOND_EDITOR_CACHE", "1") not in ("0", "false", "no")


def scene_cache_dir(pid):
    return config.STORAGE_DIR / pid / "scene_cache"


def scene_cache_key(params):
    """Hash estável de fonte+parâmetros+duração+aspecto da cena."""
    blob = json.dumps(params, sort_keys=True, ensure_ascii=False,
                      default=str).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()[:32]


_SHA_CACHE = {}


def _sha256_file(path):
    """Hash de conteúdo com cache por (caminho, tamanho, mtime).

    O editor re-hasheava TODOS os clipes-fonte a cada montagem, mesmo
    com cache de cena quente; arquivo inalterado não é relido."""
    path = Path(path)
    stat = path.stat()
    key = (str(path.resolve()), stat.st_size, stat.st_mtime_ns)
    if key in _SHA_CACHE:
        return _SHA_CACHE[key]
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    digest = h.hexdigest()
    if len(_SHA_CACHE) > 512:
        _SHA_CACHE.clear()
    _SHA_CACHE[key] = digest
    return digest


def _probe(path):
    r = subprocess.run([config.FFPROBE, "-v", "quiet", "-print_format",
                        "json", "-show_format", "-show_streams", str(path)],
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"ffprobe falhou em {path}: {r.stderr[-300:]}")
    return json.loads(r.stdout)


def _segment_signature(info):
    streams = info.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video"), {})
    audio = next((s for s in streams if s.get("codec_type") == "audio"), {})
    return {"vcodec": video.get("codec_name"), "width": video.get("width"),
            "height": video.get("height"), "pix_fmt": video.get("pix_fmt"),
            "avg_frame_rate": video.get("avg_frame_rate"),
            "time_base": video.get("time_base"),
            "acodec": audio.get("codec_name"),
            "sample_rate": audio.get("sample_rate"),
            "channels": audio.get("channels")}


def capabilities():
    return {
        "module": "EDITOR RÁPIDO 1080p (cache por cena)",
        "features": [
            "cache por cena em data/storage/<produção>/scene_cache/ "
            "(hash de conteúdo da fonte + duração + aspecto + "
            "filtergraph de transição/grade + parâmetros de encode; "
            "narração/voz entram no hash quando o clipe é mudo)",
            "cena renderizada 1x na resolução alvo: 1920x1080 em 16:9 "
            "(9:16 mantém 720x1280 e 1:1 mantém 960x960, como hoje)",
            "montagem final por concat demuxer com stream copy quando "
            "os segmentos são uniformes; re-encode só como fallback "
            "declarado nas stats (concat_mode/concat_fallback_reason)",
            "trocar/restaurar 1 cena re-renderiza só ela (e vizinhas "
            "cuja transição de ponta mudar); o resto é cache hit",
            "narração/música preservadas do áudio mixado de cada clipe; "
            "whoosh é remux só de áudio (vídeo copy)",
            "legenda queimada é etapa separada e declarada "
            "(caption_burn_seconds): base por copy + queima ASS",
        ],
        "target_sizes": {k: list(v) for k, v in TARGET_SIZES.items()},
        "encode": ENCODE,
        "env_off": "BEYOND_EDITOR_CACHE=0 volta ao pipeline.assemble "
                   "antigo (re-render total, 720p em 16:9)",
        "limits": [
            "queima de legenda ASS ainda re-encoda o vídeo inteiro "
            "(custo proporcional à duração total); trocar só o estilo "
            "não re-renderiza cenas, mas paga a queima",
            "caption_sync (Whisper) re-roda sobre o áudio da base a "
            "cada queima, como no caminho atual",
            "primeiro re-render de uma produção antiga/importada é "
            "cache frio: renderiza todas as cenas 1x em 1080p",
            "cache sem evicção automática: cresce com as variantes de "
            "cena (ver cache_stats); apagar scene_cache/ é seguro",
            "pipeline.assemble (geração inicial) não mudou: continua "
            "720p em 16:9; o 1080p vale para o re-render do editor",
        ],
    }


def cache_stats(pid):
    """Entradas/tamanho do cache da produção + stats do último render."""
    cache_dir = scene_cache_dir(pid)
    entries = sorted(cache_dir.glob("*.mp4")) if cache_dir.exists() else []
    last = _last_render_stats.get(pid)
    if last is None and (cache_dir / "last_render.json").exists():
        try:
            last = json.loads((cache_dir / "last_render.json")
                              .read_text(encoding="utf-8"))
        except (ValueError, OSError):
            last = None
    return {"production_id": pid, "cache_dir": str(cache_dir),
            "entries": len(entries),
            "bytes": sum(p.stat().st_size for p in entries),
            "last_render": last}


def timeline(pid):
    """Cenas com timings acumulados para a timeline do editor."""
    scenes = db.q("SELECT * FROM scenes WHERE production_id=? ORDER BY idx", (pid,))
    out, t = [], 0.0
    for s in scenes:
        dur = float(s["duration_seconds"] or 0)
        out.append({
            "scene_id": s["id"], "idx": s["idx"], "title": s["title"],
            "location": s["location"], "status": s["status"],
            "start": round(t, 3), "end": round(t + dur, 3), "duration": dur,
            "prompt": s["prompt"], "dialogue": s["dialogue"],
            "narration": s["narration"],
            "origin": s.get("origin") or "generated",
            "origin_meta": db.loads(s.get("origin_meta"), None),
            "can_restore": bool(s.get("backup_clip_path")),
            "keyframe_url": f"/api/productions/{pid}/scenes/{s['id']}/keyframe"
                            if s.get("keyframe_path") else None,
        })
        t += dur
    return {"production_id": pid, "total_duration": round(t, 3), "scenes": out}


def shifted_srt(scenes):
    """SRT recalculado pelos timings atuais (legendas deslocam com a troca)."""
    return pipeline.make_srt(scenes)


def _probe_duration(path):
    r = subprocess.run([config.FFPROBE, "-v", "quiet", "-print_format", "json",
                        "-show_format", str(path)], capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"ffprobe falhou em {path}: {r.stderr[-300:]}")
    return float(json.loads(r.stdout)["format"]["duration"])


def trim_stock_clip(source: Path, in_point: float, duration: float, aspect: str,
                    out_path: Path, audio_from: Path = None):
    """Recorta [in_point, in_point+duration] do vídeo de banco, adapta ao
    formato da produção (crop central + escala, 30fps) e troca o áudio pelo
    áudio original da cena (pad/trim para a nova duração) ou silêncio."""
    if not (MIN_DURATION <= duration <= MAX_DURATION):
        raise ValueError(f"Duração deve ficar entre {MIN_DURATION} e {MAX_DURATION}s")
    if in_point < 0:
        raise ValueError("Ponto de início não pode ser negativo")
    src_dur = _probe_duration(source)
    if in_point >= src_dur:
        raise ValueError(f"Ponto de início {in_point}s além do fim do vídeo ({src_dur:.1f}s)")
    duration = min(duration, src_dur - in_point)
    # Resolução alvo do editor (1080p em 16:9): a cena substituta já
    # nasce no tamanho final, sem upscale no re-render.
    w, h = target_size(aspect)
    vf = (f"scale={w}:{h}:force_original_aspect_ratio=increase,"
          f"crop={w}:{h},fps=30,format=yuv420p")
    cmd = [config.FFMPEG, "-y", "-ss", str(in_point), "-t", str(duration),
           "-i", str(source)]
    if audio_from and Path(audio_from).exists():
        # áudio original da cena: completa com silêncio ou corta p/ nova duração
        cmd += ["-i", str(audio_from),
                "-filter_complex",
                f"[0:v]{vf}[v];[1:a]apad,atrim=0:{duration},asetpts=PTS-STARTPTS[a]",
                "-map", "[v]", "-map", "[a]"]
    else:
        cmd += ["-f", "lavfi", "-t", str(duration),
                "-i", "anullsrc=channel_layout=stereo:sample_rate=48000",
                "-filter_complex", f"[0:v]{vf}[v]",
                "-map", "[v]", "-map", "1:a"]
    cmd += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
            "-c:a", "aac", "-b:a", "160k", "-t", str(duration),
            "-movflags", "+faststart", str(out_path)]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0 or not out_path.exists():
        raise RuntimeError(f"Recorte FFmpeg falhou: {r.stderr[-800:]}")
    return out_path, duration


def _encode_args():
    return ["-c:v", ENCODE["vcodec"], "-preset", ENCODE["preset"],
            "-crf", str(ENCODE["crf"]), "-pix_fmt", ENCODE["pix_fmt"],
            "-r", str(ENCODE["fps"]), "-g", str(ENCODE["gop"]),
            "-keyint_min", str(ENCODE["gop"]), "-sc_threshold", "0",
            "-c:a", ENCODE["acodec"], "-b:a", ENCODE["audio_bitrate"],
            "-ar", str(ENCODE["sample_rate"]), "-ac", str(ENCODE["channels"])]


def _render_scene_segment(pid, scene, prod, kind_in, kind_out, cine_opts,
                          english, workdir, effect=None, hook_zoom=0.0):
    """Segmento normalizado da cena (resolução alvo, encode uniforme),
    do cache quando nada mudou. Devolve (path, hit, segundos, assinatura).

    Espelha a normalização do pipeline.assemble (stretch p/ a duração
    alvo, transições/grade assadas nas pontas, áudio original com
    pad/trim ou make_audio quando o clipe é mudo), só que 1x por
    variante da cena."""
    aspect = prod.get("aspect") or "9:16"
    width, height = target_size(aspect)
    dur = float(scene["duration_seconds"])
    src = Path(scene["clip_path"])
    info = _probe(src)
    clip_dur = float(info.get("format", {}).get("duration", dur) or dur)
    has_audio = any(st.get("codec_type") == "audio"
                    for st in info.get("streams", []))
    factor = max(0.25, dur / max(0.1, clip_dur))
    graph = cinematic.video_filtergraph(width, height, dur, kind_in,
                                        kind_out, cine_opts,
                                        apply_grade=True, effect=effect,
                                        hook_zoom=hook_zoom)
    graph = graph.replace("[0:v]", f"[0:v]setpts={factor:.4f}*PTS,", 1)
    params = {"v": RENDER_VERSION, "source_sha256": _sha256_file(src),
              "source_bytes": src.stat().st_size, "aspect": aspect,
              "width": width, "height": height, "duration": round(dur, 3),
              "clip_duration": round(clip_dur, 3), "filtergraph": graph,
              "encode": ENCODE, "has_audio": has_audio}
    if not has_audio:
        # Áudio gerado depende da narração/voz/seed: entram no hash.
        params["generated_audio"] = {
            "narration": scene.get("narration") or "",
            "dialogue": scene.get("dialogue") or "",
            "voice": "en_us_michael" if english else "narrador_ptbr",
            "seed": scene.get("seed"), "music_mood": scene.get("music_mood")}
    key = scene_cache_key(params)
    cache_dir = scene_cache_dir(pid)
    cache_dir.mkdir(parents=True, exist_ok=True)
    segment = cache_dir / f"{key}.mp4"
    sidecar = cache_dir / f"{key}.json"
    if segment.exists() and segment.stat().st_size > 0:
        signature = None
        if sidecar.exists():
            try:
                signature = json.loads(sidecar.read_text(
                    encoding="utf-8")).get("signature")
            except (ValueError, OSError):
                signature = None
        if not signature:
            signature = _segment_signature(_probe(segment))
            sidecar.write_text(json.dumps(
                {"key": key, "signature": signature, "params": params},
                ensure_ascii=False), encoding="utf-8")
        if (signature.get("width"), signature.get("height")) == (width, height):
            return segment, True, 0.0, signature
        # Sidecar/segmento fora do alvo (cache adulterado/legado): refaz.
    started = time.perf_counter()
    audio_chain = (f"aresample={ENCODE['sample_rate']},apad,"
                   f"atrim=0:{dur},asetpts=PTS-STARTPTS")
    tmp = cache_dir / f"{key}.tmp-{os.getpid()}.mp4"
    cmd = [config.FFMPEG, "-y", "-v", "error", "-i", str(src)]
    if has_audio:
        cmd += ["-filter_complex", f"{graph};[0:a]{audio_chain}[a]",
                "-map", "[v]", "-map", "[a]"]
    else:
        scene_audio = dict(scene)
        scene_audio["voice"] = "en_us_michael" if english else "narrador_ptbr"
        audio, _voice = make_audio(
            scene_audio, dur, workdir / f"scene_{scene['idx']:03d}_audio.wav")
        cmd += ["-i", str(audio),
                "-filter_complex", f"{graph};[1:a]{audio_chain}[a]",
                "-map", "[v]", "-map", "[a]"]
    cmd += ["-t", str(dur)] + _encode_args() + [str(tmp)]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0 or not tmp.exists():
        tmp.unlink(missing_ok=True)
        raise RuntimeError(f"Render da cena {scene['idx']+1} falhou: "
                           f"{r.stderr[-500:]}")
    tmp.replace(segment)
    signature = _segment_signature(_probe(segment))
    sidecar.write_text(json.dumps(
        {"key": key, "signature": signature, "params": params},
        ensure_ascii=False), encoding="utf-8")
    return segment, False, time.perf_counter() - started, signature


def _concat_segments(segments, signatures, list_file, base,
                     width=None, height=None):
    """Concat demuxer: stream copy se uniforme, senão re-encode.
    Devolve (modo, motivo_do_fallback_ou_None)."""
    list_file.write_text("".join(f"file '{Path(p).resolve()}'\n"
                                 for p in segments))
    uniform = len({json.dumps(s, sort_keys=True) for s in signatures}) == 1
    if uniform:
        r = subprocess.run(
            [config.FFMPEG, "-y", "-v", "error", "-f", "concat", "-safe",
             "0", "-i", str(list_file), "-c", "copy",
             "-movflags", "+faststart", str(base)],
            capture_output=True, text=True)
        if r.returncode == 0 and base.exists() and base.stat().st_size > 0:
            return "copy", None
        reason = f"concat copy falhou: {r.stderr[-300:]}"
    else:
        reason = f"segmentos não uniformes: {signatures}"
    # Fallback re-encode via concat FILTER normalizando cada segmento
    # ao alvo: o demuxer com mudança de resolução/fps no meio duplica
    # frames e infla a duração (medido: 1,5s -> 1,92s).
    width = width or max(s.get("width") or 0 for s in signatures)
    height = height or max(s.get("height") or 0 for s in signatures)
    cmd = [config.FFMPEG, "-y", "-v", "error"]
    for segment in segments:
        cmd += ["-i", str(segment)]
    chains, labels = [], []
    for i in range(len(segments)):
        chains.append(
            f"[{i}:v]scale={width}:{height}:"
            f"force_original_aspect_ratio=increase,crop={width}:{height},"
            f"fps={ENCODE['fps']},format={ENCODE['pix_fmt']},setsar=1[v{i}]")
        chains.append(f"[{i}:a]aresample={ENCODE['sample_rate']},"
                      f"asetpts=PTS-STARTPTS[a{i}]")
        labels.append(f"[v{i}][a{i}]")
    chains.append("".join(labels)
                  + f"concat=n={len(segments)}:v=1:a=1[v][a]")
    cmd += ["-filter_complex", ";".join(chains), "-map", "[v]",
            "-map", "[a]"] + _encode_args() + \
        ["-movflags", "+faststart", str(base)]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0 or not base.exists():
        raise RuntimeError(f"Montagem FFmpeg falhou: {r.stderr[-800:]}")
    return "reencode", reason


def _apply_whoosh(pid, base, workdir, trans_plan, cine_opts,
                  ret_plan=None, ret_opts=None):
    """Whoosh nas transições + impactos de retenção (boom do gancho,
    sting do reengate): remux só de áudio, vídeo copy (como no
    pipeline; nunca derruba a produção). Devolve segundos gastos."""
    impacts = (ret_plan or {}).get("audio_impacts") or []
    if not ((cine_opts.get("whoosh") and trans_plan) or impacts):
        return 0.0
    started = time.perf_counter()
    try:
        from .voice_humanize import read_wav, write_wav
        wav = workdir / "base_audio.wav"
        subprocess.run([config.FFMPEG, "-y", "-v", "error", "-i", str(base),
                        "-vn", "-ar", "44100", str(wav)],
                       check=True, capture_output=True, text=True)
        samples, sr = read_wav(wav)
        if samples.ndim == 1:
            import numpy as _np
            samples = _np.stack([samples, samples], axis=1)
        mixed = cinematic.add_whooshes(
            samples, [i["at_seconds"] for i in trans_plan
                      if i.get("whoosh")]
            if cine_opts.get("whoosh") else [],
            sr=sr, gain_db=cine_opts.get("whoosh_gain_db", -24.0))
        mixed = retention.add_impacts(mixed, impacts, sr=sr,
                                      options=ret_opts)
        write_wav(wav, mixed, sr)
        remux = workdir / "final_base_whoosh.mp4"
        subprocess.run([config.FFMPEG, "-y", "-v", "error", "-i", str(base),
                        "-i", str(wav), "-map", "0:v", "-map", "1:a",
                        "-c:v", "copy", "-c:a", "aac", "-b:a", "160k",
                        "-shortest", str(remux)],
                       check=True, capture_output=True, text=True)
        remux.replace(base)
        db.event(pid, "Editor",
                 "Diretor de transições: " + "; ".join(
                     f"cena {i['index'] + 1} {i['kind']} ({i['reason']})"
                     for i in trans_plan))
    except Exception as e:  # whoosh nunca derruba a produção
        db.event(pid, "Editor", f"Whoosh não aplicado: {e}")
    return time.perf_counter() - started


def assemble_cached(pid, prod):
    """Montagem rápida do editor: cenas do cache + concat copy (fallback
    re-encode) + queima de legenda como etapa separada/declarada.

    Mesmos artefatos do pipeline.assemble (final_base.mp4 sem legenda,
    final.srt, legendas.ass, final.mp4) e mesma semântica de
    narração/música/legenda; devolve (output, srt, stats)."""
    started = time.perf_counter()
    scenes = db.q("SELECT * FROM scenes WHERE production_id=? ORDER BY idx",
                  (pid,))
    if not scenes:
        raise ValueError("Produção sem cenas para montar")
    workdir = config.STORAGE_DIR / pid
    workdir.mkdir(parents=True, exist_ok=True)
    aspect = prod.get("aspect") or "9:16"
    width, height = target_size(aspect)
    text_all = " ".join((s.get("narration") or "") for s in scenes).lower()
    english = len(re.findall(r"\b(the|and|you|earth|sun|minutes|would)\b",
                             text_all)) >= 5
    bible = db.loads(prod.get("bible_json"), {}) or {}
    cine_opts = cinematic.normalize_options(bible.get("cinematic"))
    trans_plan = cinematic.transition_plan(scenes, cine_opts)
    fx_plan = effects.plan_effects(scenes, bible.get("effects"))
    ret_opts = retention.normalize_options(bible.get("retention"))
    ret_plan = retention.apply_retention(
        scenes, ret_opts, title=prod.get("title") or "", fx_plan=fx_plan)
    if ret_opts.get("qc"):
        retention.write_report(workdir, ret_plan)
    kind_in, kind_out = {0: "none"}, {}
    for item in trans_plan:
        kind_in[item["index"]] = item["kind"]
        kind_out[item["index"] - 1] = item["kind"]

    segments, signatures, rendered = [], [], []
    scene_seconds = 0.0
    for pos, scene in enumerate(scenes):
        segment, hit, seconds, signature = _render_scene_segment(
            pid, scene, prod, kind_in.get(pos, "none"),
            kind_out.get(pos, "none"), cine_opts, english, workdir,
            effect=(fx_plan[pos]["preset"], fx_plan[pos]["intensity"]),
            hook_zoom=0.18 if (pos == 0 and ret_opts.get("hook"))
            else 0.0)
        segments.append(segment)
        signatures.append(signature)
        scene_seconds += seconds
        if not hit:
            rendered.append(scene["idx"])

    base = workdir / "final_base.mp4"
    concat_started = time.perf_counter()
    concat_mode, fallback_reason = _concat_segments(
        segments, signatures, workdir / "concat.txt", base, width, height)
    concat_seconds = time.perf_counter() - concat_started
    whoosh_seconds = _apply_whoosh(pid, base, workdir, trans_plan,
                                   cine_opts, ret_plan, ret_opts)
    # Stickers: overlay declarado (re-encode só se houver evento);
    # créditos CC BY automáticos junto à produção.
    stk_plan = stickers.apply_stickers(
        scenes, ret_plan, bible.get("stickers"),
        title=prod.get("title") or "")
    stickers.write_credits(workdir, stk_plan)
    # Posicionamento inteligente (smart_placement.py): overlays
    # desviam do objeto principal; fallback p/ posição fixa.
    placement_report = {"placements": [], "highlight_placements": {},
                        "title": None, "cta": None}
    placement_seconds = 0.0
    placement_started = time.perf_counter()
    try:
        placement_report = smart_placement.place_overlays(
            base, scenes, stk_plan["events"], ret_plan,
            opening_title=(prod.get("opening_title") or "").strip(),
            final_cta=(prod.get("final_cta") or "").strip(),
            aspect=aspect, options=bible.get("smart_placement"),
            workdir=workdir)
        smart_placement.write_report(workdir, placement_report)
    except Exception as e:  # posicionamento nunca derruba a produção
        db.event(pid, "Posicionamento Inteligente",
                 f"Não aplicado (posições fixas mantidas): {e}")
    placement_seconds = time.perf_counter() - placement_started
    srt = workdir / "final.srt"
    srt.write_text(pipeline.make_srt(scenes), encoding="utf-8")
    output = workdir / "final.mp4"
    style = subtitles.normalize_style(
        db.loads(prod.get("subtitle_style_json"), None)) \
        if prod.get("subtitle_style_json") else None
    texts = subtitles.normalize_screen_texts(
        db.loads(prod.get("screen_texts_json"), []))
    opening = (prod.get("opening_title") or "").strip()
    cta = (prod.get("final_cta") or "").strip()
    play_w, play_h = subtitles.SIZES.get(aspect, subtitles.SIZES["9:16"])
    overlay, _styles = cinematic.overlay_events(
        scenes, cine_opts,
        placements=placement_report["highlight_placements"],
        play_w=play_w, play_h=play_h)
    ret_overlay, _ = retention.overlay_events(
        scenes, ret_plan, play_w=play_w, play_h=play_h)
    # Pop-up de retenção entra na queima quando ela já acontece
    # (legenda/textos/destaques); sozinho ele não força re-encode do
    # vídeo inteiro no editor — o cache rápido continua rápido. Na
    # criação (pipeline.assemble) o pop-up sempre é queimado.
    caption_burn = bool((style and style.get("enabled")) or texts
                        or opening or cta or overlay)
    overlay = overlay + ret_overlay
    # Com queima, sticker+ASS num pass só (1 re-encode em vez de 2);
    # sem queima, sticker declarado na base como antes.
    sticker_seconds = 0.0
    if stk_plan["events"] and not caption_burn:
        stk_started = time.perf_counter()
        try:
            stk_out = workdir / "final_base_stickers.mp4"
            stickers.apply_overlays(base, stk_out, stk_plan["events"],
                                    width, height)
            stk_out.replace(base)
        except Exception as e:  # sticker nunca derruba a produção
            db.event(pid, "Agente de Stickers",
                     f"Overlay não aplicado: {e}")
        sticker_seconds = time.perf_counter() - stk_started
    burn_seconds = 0.0
    if caption_burn:
        # ETAPA DECLARADA: queimar ASS re-encoda o vídeo inteiro (áudio
        # copy). A base acima já veio pronta por concat copy/cache.
        burn_started = time.perf_counter()
        synced, sync_report = caption_sync.sync_scenes(
            scenes, base, language="en" if english else "pt")
        db.event(pid, "Agente de Sincronia",
                 f"Legenda: {sync_report['method']} — {sync_report['detail']}")
        overlay, _ = cinematic.overlay_events(
            scenes, cine_opts, synced_timings=synced,
            placements=placement_report["highlight_placements"],
            play_w=play_w, play_h=play_h)
        overlay = overlay + ret_overlay
        ass = workdir / "legendas.ass"
        # PlayRes do ASS continua o tamanho histórico do aspecto
        # (subtitles.SIZES); o libass escala p/ 1920x1080 mantendo a
        # proporção da legenda — overlay_style_lines idem.
        ass.write_text(subtitles.build_ass(
            scenes, style or subtitles.default_style(), texts,
            aspect=aspect, opening_title=opening, final_cta=cta,
            synced_timings=synced, overlay_events=overlay,
            overlay_style_lines=cinematic.overlay_style_lines(
                subtitles.SIZES.get(aspect, subtitles.SIZES["9:16"])[0])
            + retention.overlay_style_lines(
                subtitles.SIZES.get(aspect,
                                    subtitles.SIZES["9:16"])[0]),
            title_placement=placement_report.get("title"),
            cta_placement=placement_report.get("cta")),
            encoding="utf-8")
        if stk_plan["events"]:
            stk_started = time.perf_counter()
            try:
                stickers.apply_overlays(
                    base, output, stk_plan["events"], width, height,
                    extra_filter=subtitles.ass_filter(ass))
            except Exception as e:  # sticker nunca derruba a produção
                db.event(pid, "Agente de Stickers",
                         f"Overlay não aplicado: {e}")
                subtitles.burn_ass(base, ass, output)
            sticker_seconds = time.perf_counter() - stk_started
        else:
            subtitles.burn_ass(base, ass, output)
        burn_seconds = time.perf_counter() - burn_started
    else:
        shutil.copyfile(base, output)

    stats = {
        "mode": "cached", "width": width, "height": height,
        "scenes_total": len(scenes),
        "cache_hits": len(scenes) - len(rendered),
        "cache_misses": len(rendered),
        "rendered_scene_idx": rendered,
        "scene_render_seconds": round(scene_seconds, 3),
        "concat_mode": concat_mode,
        "concat_fallback_reason": fallback_reason,
        "concat_seconds": round(concat_seconds, 3),
        "whoosh_seconds": round(whoosh_seconds, 3),
        "caption_burn": caption_burn,
        "retention_qc": ret_plan["qc"],
        "stickers": len(stk_plan["events"]),
        "sticker_credits": stk_plan["credits"],
        "sticker_seconds": round(sticker_seconds, 3),
        "smart_placement": placement_report["placements"],
        "caption_zone": placement_report.get("caption_zone"),
        "smart_placement_seconds": round(placement_seconds, 3),
        "caption_burn_seconds": round(burn_seconds, 3),
        "total_seconds": round(time.perf_counter() - started, 3),
        "cache_dir": str(scene_cache_dir(pid)),
    }
    _last_render_stats[pid] = stats
    try:
        (scene_cache_dir(pid) / "last_render.json").write_text(
            json.dumps(stats, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass
    return output, srt, stats


def _rerender(pid, prod):
    """Re-monta o final com os clipes/timings atuais e atualiza QC/duração.

    Caminho rápido (cache por cena + concat copy + 1080p em 16:9);
    BEYOND_EDITOR_CACHE=0 volta ao pipeline.assemble antigo."""
    if cache_enabled():
        output, srt, stats = assemble_cached(pid, prod)
    else:
        output, srt = pipeline.assemble(pid, prod)
        stats = {"mode": "legacy_pipeline_assemble",
                 "concat_mode": "reencode", "caption_burn": None}
    scenes = db.q("SELECT * FROM scenes WHERE production_id=? ORDER BY idx", (pid,))
    total = sum(float(s["duration_seconds"] or 0) for s in scenes)
    prod = dict(prod, duration_seconds=int(round(total)))
    qc = pipeline.quality_control(pid, prod, output)
    db.update("productions", pid, {
        "status": "done", "stage": "Vídeo pronto (editado)", "progress": 100,
        "duration_seconds": prod["duration_seconds"],
        "output_path": str(output), "srt_path": str(srt),
        "qc_json": db.dumps(qc), "error": None, "updated_at": db.now()})
    return output, qc, stats


def _render_event(pid, qc, stats):
    db.event(pid, "Editor",
             f"Re-render: {qc['duration_seconds']}s, "
             f"{qc['width']}×{qc['height']}, áudio: "
             f"{'sim' if qc['has_audio'] else 'não'}; cache "
             f"{stats.get('cache_hits', '?')}/{stats.get('scenes_total', '?')} "
             f"hits, concat {stats.get('concat_mode')}, legenda queimada: "
             f"{'sim (' + str(stats.get('caption_burn_seconds')) + 's)' if stats.get('caption_burn') else 'não'}, "
             f"total {stats.get('total_seconds', '?')}s.")


def replace_scene(pid, scene_id, video_url=None, in_point=0.0, duration=5.0,
                  meta=None, local_path=None):
    """Substitui a cena por recorte de vídeo de banco e re-renderiza.

    video_url: URL pública do banco (download com cache). local_path: uso
    interno/testes com arquivo já baixado. meta: {title, creator, license,
    source, page} para atribuição no diário.
    """
    prod = db.one("SELECT * FROM productions WHERE id=?", (pid,))
    scene = db.one("SELECT * FROM scenes WHERE id=? AND production_id=?", (scene_id, pid))
    if not prod or not scene:
        raise ValueError("Produção ou cena não encontrada")
    if not scene.get("clip_path") or not Path(scene["clip_path"]).exists():
        raise ValueError("Cena ainda não tem clipe gerado para substituir")
    meta = meta or {}
    db.event(pid, "Editor",
             f"Substituindo cena {scene['idx']+1} por vídeo de banco "
             f"({meta.get('source', 'banco livre')}): recorte a partir de "
             f"{in_point}s, duração {duration}s.")
    if local_path:
        source = Path(local_path)
    else:
        suffix = Path((video_url or "").split("?")[0]).suffix.lower()
        if suffix not in (".mp4", ".webm", ".ogv", ".mov", ".m4v"):
            suffix = ".mp4"
        source = stock.download_video_cached(video_url, suffix)
    workdir = config.STORAGE_DIR / pid
    workdir.mkdir(parents=True, exist_ok=True)
    out_clip = workdir / f"scene-{scene['idx']:03d}-stock.mp4"
    # backup só na primeira troca: desfazer sempre volta à cena ORIGINAL
    backup = {}
    if not scene.get("backup_clip_path"):
        backup = {"backup_clip_path": scene["clip_path"],
                  "backup_duration": scene["duration_seconds"],
                  "backup_origin": scene.get("origin") or "generated"}
    _, real_duration = trim_stock_clip(
        source, float(in_point), float(duration), prod["aspect"], out_clip,
        audio_from=Path(scene["backup_clip_path"] or scene["clip_path"]))
    origin_meta = {**meta, "url": video_url or str(source),
                   "in_point": float(in_point), "duration": real_duration}
    db.update("scenes", scene_id, {
        **backup, "clip_path": str(out_clip),
        "duration_seconds": real_duration, "origin": "stock_video",
        "origin_meta": db.dumps(origin_meta), "status": "done", "error": None})
    db.event(pid, "Editor",
             f"Cena {scene['idx']+1} agora é vídeo de banco: "
             f"\"{meta.get('title', 'sem título')}\" de {meta.get('creator', '?')} "
             f"({meta.get('license', 'licença na página')}, {meta.get('source', '')} "
             f"{meta.get('page', '')}). Áudio original mantido; legendas deslocadas.")
    output, qc, stats = _rerender(pid, prod)
    _render_event(pid, qc, stats)
    return {"scene_id": scene_id, "idx": scene["idx"], "duration": real_duration,
            "output_path": str(output), "qc": qc, "render": stats,
            "timeline": timeline(pid)}


def restore_scene(pid, scene_id):
    """Desfaz a substituição: volta clipe/duração originais e re-renderiza."""
    prod = db.one("SELECT * FROM productions WHERE id=?", (pid,))
    scene = db.one("SELECT * FROM scenes WHERE id=? AND production_id=?", (scene_id, pid))
    if not prod or not scene:
        raise ValueError("Produção ou cena não encontrada")
    if not scene.get("backup_clip_path"):
        raise ValueError("Esta cena não tem substituição para desfazer")
    db.update("scenes", scene_id, {
        "clip_path": scene["backup_clip_path"],
        "duration_seconds": scene["backup_duration"],
        "origin": scene.get("backup_origin") or "generated",
        "origin_meta": None, "backup_clip_path": None,
        "backup_duration": None, "backup_origin": None, "status": "done"})
    db.event(pid, "Editor", f"Cena {scene['idx']+1} restaurada para o clipe original.")
    output, qc, stats = _rerender(pid, prod)
    _render_event(pid, qc, stats)
    return {"scene_id": scene_id, "idx": scene["idx"],
            "output_path": str(output), "qc": qc, "render": stats,
            "timeline": timeline(pid)}


def enqueue_edit(pid, fn, *args, **kwargs):
    """Edição assíncrona (download+recorte+render) com progresso no diário."""
    with _executor_lock:
        if pid in _editing:
            return False
        _editing.add(pid)

    def _run():
        try:
            db.update("productions", pid, {"status": "running", "progress": 90,
                      "stage": "Editor substituindo cena…", "updated_at": db.now()})
            fn(pid, *args, **kwargs)
        except Exception as e:
            db.update("productions", pid, {"status": "done", "progress": 100,
                      "stage": "Vídeo pronto", "error": f"Edição falhou: {e}"[:500],
                      "updated_at": db.now()})
            db.event(pid, "Editor", f"Substituição falhou: {e}")
        finally:
            with _executor_lock:
                _editing.discard(pid)

    threading.Thread(target=_run, daemon=True, name=f"beyond-edit-{pid[:6]}").start()
    return True


def rerender_only(pid):
    """Re-monta o final com o estilo de legenda/textos atuais (sem trocar
    cena): base vem do cache/concat copy e só a queima do ASS novo
    re-encoda o vídeo (etapa declarada em render.caption_burn_seconds)."""
    prod = db.one("SELECT * FROM productions WHERE id=?", (pid,))
    if not prod:
        raise ValueError("Produção não encontrada")
    output, qc, stats = _rerender(pid, prod)
    _render_event(pid, qc, stats)
    return {"output_path": str(output), "qc": qc, "render": stats,
            "timeline": timeline(pid)}
