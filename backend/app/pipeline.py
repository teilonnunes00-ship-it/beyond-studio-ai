"""Orquestração da produção: agentes → clipes → montagem → QC.

Fila em processo no MVP (thread pool). A interface (enqueue/resume) é a mesma
que um worker Celery/RQ com Redis usaria em produção — ver docs/ARCHITECTURE.md.
Trabalhos interrompidos são retomados: cenas já prontas não são regeneradas.
"""
import json, subprocess, threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from . import (agents, audio_agent, caption_sync, cinematic, config, db,
               effects, retention, smart_placement, stickers, subtitles,
               supervisor)
from .engines import ENGINES, make_audio
from . import postprocess, runpod_client
from .presets import estimate_cost, get_preset
from .models_catalog import VIDEO_FALLBACK_CHAIN

_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="beyond")
_running = set()
_lock = threading.Lock()

def enqueue(production_id):
    with _lock:
        if production_id in _running:
            return False
        _running.add(production_id)
    _executor.submit(_run_guarded, production_id)
    return True

def resume_pending():
    rows = db.q("SELECT id FROM productions WHERE status IN ('queued','running','planning')")
    for r in rows:
        db.update("productions", r["id"], {"status": "queued", "stage": "retomando após reinício"})
        enqueue(r["id"])
    return len(rows)

def _run_guarded(production_id):
    try:
        run_production(production_id)
    except Exception as e:  # registra e não derruba o worker
        db.update("productions", production_id,
                  {"status": "failed", "error": str(e)[:1000], "updated_at": db.now()})
        db.event(production_id, "Sistema", f"Falha: {e}")
    finally:
        with _lock:
            _running.discard(production_id)

def _set(pid, **kw):
    kw["updated_at"] = db.now()
    db.update("productions", pid, kw)

def plan(pid):
    """Roda os agentes 1–6 e grava bíblia + cenas (se ainda não existirem)."""
    prod = db.one("SELECT * FROM productions WHERE id=?", (pid,))
    existing = db.q("SELECT * FROM scenes WHERE production_id=? ORDER BY idx", (pid,))
    if existing and prod.get("bible_json"):
        return prod, existing
    # Só vídeo narrado (14 dez 2026): sem consultar ficha nem criar
    # protagonista. Personagem só com a flag legada BEYOND_CHARACTERS=1;
    # fichas antigas ficam salvas no banco, fora do caminho.
    characters = (db.q("SELECT * FROM characters WHERE project_id=? "
                       "ORDER BY created_at", (prod["project_id"],))
                  if config.characters_enabled() else [])
    if characters and not agents.explicit_character_request(
            prod["idea"], prod["script"], characters):
        characters = []
    if not characters and config.characters_enabled() and \
            agents.explicit_character_request(
            prod["idea"], prod["script"], characters):
        # Personagem só com pedido explícito (Fogo no Peito, Espírito do
        # Signo...). Documentário/narração segue sem protagonista/ficha.
        hero = {"id": db.uid(), "project_id": prod["project_id"], "name": "Protagonista",
                "role": "protagonista", "age_visual": "28 anos",
                "appearance": "rosto marcante e expressivo", "hair": "cabelo escuro curto",
                "wardrobe": "jaqueta bordô e camiseta escura", "traits": "olhar intenso",
                "personality": "determinado e sensível", "voice": "narrador_ptbr",
                "reference_notes": "ficha padrão criada pelo Diretor de Arte",
                "seed": agents.seed_for(prod["title"] + "Protagonista"), "color": "#ffaa3c",
                "created_at": db.now()}
        db.insert("characters", hero)
        characters = [hero]
        db.event(pid, "Diretor de Arte", "Nenhum personagem cadastrado: criei a ficha do Protagonista.")
    _set(pid, status="planning", stage="Roteirista escrevendo", progress=5)
    scenes, origin = agents.roteirista(prod["idea"], prod["script"],
                                       prod["duration_seconds"], characters, prod["style"])
    db.event(pid, "Roteirista", f"{len(scenes)} cenas criadas (origem: {origin}).")
    scenes = agents.diretor(scenes, prod["duration_seconds"])
    db.event(pid, "Diretor", "Sequências, câmeras e durações definidas.")
    art = agents.diretor_de_arte(prod["style"], prod["aspect"])
    db.event(pid, "Diretor de Arte", f"Estilo {prod['style']}, paleta e grade fixadas.")
    scenes = agents.continuidade(scenes, characters)
    db.event(pid, "Continuidade",
             "Identidade, figurino e transições travados na bíblia."
             if characters else
             "Vídeo narrado: paleta e coerência visual do tema travadas.")
    scenes = agents.produtor_visual(scenes, characters, art)
    db.event(pid, "Produtor Visual",
             "Prompts com ficha de personagem e seeds fixos gerados."
             if characters else
             "Prompts do tema narrado, sem personagem, visual do conteúdo.")
    audio_plan = agents.diretor_de_audio(scenes, characters)
    db.event(pid, "Diretor de Áudio", f"Vozes: {audio_plan['voices']}. {audio_plan['tts']}")
    bible = agents.build_bible(prod["idea"], prod["style"], prod["aspect"],
                               prod["duration_seconds"], characters, origin)
    bible["audio_plan"] = audio_plan
    # Diretor de transições: varia formato/efeito por cena (anti-monotonia),
    # decisões com motivo registradas na bíblia.
    decisions = cinematic.apply_transition_director(scenes)
    bible["transition_director"] = decisions
    # Agentes de retenção (gancho/ritmo/movimento/QC pré-render):
    # correções seguras no plano + nota registrada na bíblia.
    ret_plan = retention.apply_retention(
        scenes, bible.get("retention"), title=prod.get("title") or "")
    bible["retention_qc"] = ret_plan["qc"]
    stk_plan = stickers.apply_stickers(
        scenes, ret_plan, bible.get("stickers"),
        title=prod.get("title") or "")
    bible["stickers"] = {"events": stk_plan["events"],
                         "credits": stk_plan["credits"]}
    db.event(pid, "Agentes de Retenção",
             f"QC do plano {ret_plan['qc']['overall']}/100 "
             f"{ret_plan['qc']['scores']}; "
             f"{len(ret_plan['inserted'])} reengate(s) inserido(s), "
             f"{len(ret_plan['issues'])} problema(s) sinalizado(s).")
    db.event(pid, "Diretor de Transições",
             "Variação por cena: " + ", ".join(
                 f"{d['index'] + 1}:{d['kind']}" for d in decisions))
    for s in scenes:
        db.insert("scenes", {
            "id": db.uid(), "production_id": pid, "idx": s["idx"],
            "sequence_name": s["sequence_name"], "title": s["title"],
            "location": s["location"], "action": s["action"],
            "narration": s.get("narration", ""), "dialogue": s.get("dialogue", ""),
            "camera": s["camera"], "prompt": s["prompt"],
            "negative_prompt": s["negative_prompt"],
            "duration_seconds": s["duration_seconds"],
            "character_names": db.dumps(s["character_names"]),
            "continuity": s["continuity"], "status": "pending",
            "clip_path": None, "keyframe_path": None, "seed": s["seed"], "error": None})
    _set(pid, bible_json=db.dumps(bible), progress=15, stage="Planejamento pronto")
    return db.one("SELECT * FROM productions WHERE id=?", (pid,)), \
        db.q("SELECT * FROM scenes WHERE production_id=? ORDER BY idx", (pid,))

def run_production(pid):
    prod, scenes = plan(pid)
    # Mesmo plano do diretor na geração (movimento/intensidade por cena)
    _bible = db.loads(prod.get("bible_json"), {}) or {}
    cinematic.apply_transition_director(
        scenes, cinematic.normalize_options(_bible.get("cinematic")))
    retention.apply_retention(scenes, _bible.get("retention"),
                              title=prod.get("title") or "")
    characters = (db.q("SELECT * FROM characters WHERE project_id=? "
                       "ORDER BY created_at", (prod["project_id"],))
                  if config.characters_enabled() else [])
    if prod["engine"] == "auto":
        engine = None
        for name in VIDEO_FALLBACK_CHAIN:
            candidate = ENGINES[name]
            if candidate.health()["available"]:
                engine = candidate
                break
        db.event(pid, "Produtor Visual",
                 f"Modo automático: motor escolhido = {engine.label} "
                 f"(cadeia: {' → '.join(VIDEO_FALLBACK_CHAIN)}).")
    else:
        engine = ENGINES.get(prod["engine"])
        if not engine:
            raise RuntimeError(f"Motor desconhecido: {prod['engine']}")
        health = engine.health()
        if not health["available"]:
            raise RuntimeError(health["detail"])
    workdir = config.STORAGE_DIR / pid
    workdir.mkdir(parents=True, exist_ok=True)
    preset = prod.get("preset") or "profissional"
    use_keyframe = bool(prod.get("use_keyframe")) or config.KEYFRAME_ENABLED
    workers = len(getattr(engine, "pool", []) or []) or 1
    est = estimate_cost(len(scenes), preset, prod.get("gpu") or "l40_community", workers)
    db.event(pid, "Produtor Visual",
             f"Preset {preset} ({get_preset(preset)['label']}), keyframe FLUX: "
             f"{'sim' if use_keyframe else 'não'}, workers: {workers}. "
             f"Custo GPU estimado: US$ {est['estimated_usd']} "
             f"({est['gpu_label']}, ~{est['wall_minutes']} min de parede). {est['note']}")
    _set(pid, status="running", stage=f"Gerando clipes ({engine.label})", error=None)
    total = len(scenes)
    pending = [sc for sc in scenes
               if not (sc["status"] == "done" and sc["clip_path"]
                       and Path(sc["clip_path"]).exists())]
    done_count = total - len(pending)
    progress_lock = threading.Lock()

    def _one(scene):
        nonlocal done_count
        db.update("scenes", scene["id"], {"status": "generating", "error": None})
        style = subtitles.normalize_style(db.loads(prod.get("subtitle_style_json"), None)) \
            if prod.get("subtitle_style_json") else None
        result = engine.generate_clip(
            scene, characters, prod["aspect"], workdir,
            preset=preset, use_keyframe=use_keyframe,
            # Com legenda ASS ativa, o previz não queima a legenda no
            # keyframe (evita legenda dupla); a queima é na montagem.
            burn_caption=not (style and style.get("enabled")))
        db.update("scenes", scene["id"], {"status": "done",
                  "clip_path": result["clip_path"],
                  "keyframe_path": result.get("keyframe_path")})
        with progress_lock:
            done_count += 1
            db.event(pid, "Produtor Visual",
                     f"Cena {scene['idx']+1}/{total} pronta"
                     + (f" (worker {result['worker']})." if result.get("worker") else "."))
            _set(pid, progress=15 + int(65 * done_count / total),
                 stage=f"{done_count} de {total} cenas geradas")

    # GPU: uma thread por worker do pool. Previz local: sequencial (CPU).
    parallel = workers if engine.name != "local_preview" else 1
    if parallel > 1 and len(pending) > 1:
        with ThreadPoolExecutor(max_workers=parallel, thread_name_prefix="beyond-scene") as pool:
            futures = {pool.submit(_one, sc): sc for sc in pending}
            for fut, sc in futures.items():
                try:
                    fut.result()
                except Exception as e:
                    db.update("scenes", sc["id"], {"status": "failed", "error": str(e)[:500]})
                    raise RuntimeError(f"Cena {sc['idx']+1} falhou: {e}")
    else:
        for sc in pending:
            try:
                _one(sc)
            except Exception as e:
                db.update("scenes", sc["id"], {"status": "failed", "error": str(e)[:500]})
                raise RuntimeError(f"Cena {sc['idx']+1} falhou: {e}")
    _set(pid, stage="Editor montando o vídeo final", progress=85)
    output, srt = assemble(pid, prod)
    output, post_notes = postprocess.apply_postprocess(output)
    for note in post_notes:
        db.event(pid, "Editor", note)
    db.event(pid, "Editor", "Montagem concluída com transições e legendas.")
    _set(pid, stage="Controle de qualidade verificando", progress=93)
    qc = quality_control(pid, prod, output)
    sup = qc.get("supervisor") or {}
    if sup.get("enabled"):
        db.event(pid, "Supervisor",
                 f"Nota {sup['score']}/100 ({sup['verdict']}); "
                 f"{len(sup['fixes'])} correção(ões) automática(s), "
                 f"{len(sup['escalations'])} item(ns) p/ decisão; "
                 "relatório supervisor.md junto à produção.")
    db.event(pid, "Controle de Qualidade",
             f"Duração {qc['duration_seconds']}s, {qc['scenes_done']}/{qc['scenes_total']} cenas, "
             f"áudio: {'sim' if qc['has_audio'] else 'não'}, problemas: {qc['issues'] or 'nenhum'}.")
    _set(pid, status="done" if not qc["critical"] else "failed",
         stage="Vídeo pronto" if not qc["critical"] else "QC encontrou problema crítico",
         progress=100, output_path=str(output), srt_path=str(srt), qc_json=db.dumps(qc))
    if engine.name != "local_preview":
        active = db.one("SELECT COUNT(*) AS n FROM productions "
                        "WHERE status IN ('queued','running','planning') AND id<>?", (pid,))
        stop = runpod_client.maybe_auto_stop(active["n"] if active else 0)
        db.event(pid, "Sistema", f"Auto-stop RunPod: {stop['detail']}")

def assemble(pid, prod):
    """Concatena as cenas (final_base.mp4, sem legenda) e, se houver estilo
    de legenda/textos na tela, queima o ASS por cima -> final.mp4.
    Guardar a base sem legenda permite trocar o estilo e re-renderizar
    sem empilhar legendas."""
    scenes = db.q("SELECT * FROM scenes WHERE production_id=? ORDER BY idx", (pid,))
    workdir = config.STORAGE_DIR / pid
    workdir.mkdir(parents=True, exist_ok=True)
    # Normaliza cada cena para a duração alvo e garante áudio: clipes de
    # difusão (Wan) vêm mudos e curtos (~2s p/ cena de 6s) — sem isto o
    # final saía sem narração/trilha e com 1/3 da duração (visto 13 dez).
    import re as _re
    text_all = " ".join((s.get("narration") or "") for s in scenes).lower()
    english = len(_re.findall(r"\b(the|and|you|earth|sun|minutes|would)\b",
                              text_all)) >= 5
    bible = db.loads(prod.get("bible_json"), {}) or {}
    # Narrador da produção (preset v2 aprovado em 17 dez 2026): o plano
    # de áudio da bíblia manda; sem ele, clima/config decidem uma vez só
    # p/ o vídeo inteiro — nunca alterna cena a cena.
    from . import orchestra as _orchestra, voice as _voice
    _audio_plan = bible.get("audio_plan") or {}
    _narrator_plan = _audio_plan.get("narrator") or {}
    narrator_choice = _voice.choose_narrator(
        mood=_narrator_plan.get("mood")
        or _orchestra.classify_mood(text_all, scenes)["mood"],
        requested=_narrator_plan.get("narrator")
        or getattr(config, "VOICE_NARRATOR", "auto"),
        language="en" if english else "pt")
    voice_preset = _voice.resolve_preset(
        _audio_plan.get("voice_preset",
                        getattr(config, "VOICE_PRESET", None)))
    cine_opts = cinematic.normalize_options(bible.get("cinematic"))
    trans_plan = cinematic.transition_plan(scenes, cine_opts)
    # Diretor de efeitos: preset+intensidade por clima da cena
    # (effects.py; bible_json.effects / BEYOND_EFFECTS=0 controlam).
    fx_plan = effects.plan_effects(scenes, bible.get("effects"))
    ret_opts = retention.normalize_options(bible.get("retention"))
    ret_plan = retention.apply_retention(
        scenes, ret_opts, title=prod.get("title") or "", fx_plan=fx_plan)
    if ret_opts.get("qc"):
        retention.write_report(workdir, ret_plan)
        db.event(pid, "Agentes de Retenção",
                 f"QC pré-render {ret_plan['qc']['overall']}/100 "
                 f"{ret_plan['qc']['scores']}; maior trecho sem "
                 f"reengate {ret_plan['qc']['max_gap_seconds']}s; "
                 "relatório retention-qc.md junto à produção.")
    kind_in = {0: "none"}
    kind_out = {}
    for item in trans_plan:
        kind_in[item["index"]] = item["kind"]
        kind_out[item["index"] - 1] = item["kind"]
    width, height = cinematic.SIZES.get(prod.get("aspect", "9:16"),
                                        cinematic.SIZES["9:16"])
    normalized = []
    for pos, s in enumerate(scenes):
        dur = float(s["duration_seconds"])
        src = Path(s["clip_path"])
        probe = subprocess.run(
            [config.FFPROBE, "-v", "quiet", "-print_format", "json",
             "-show_format", "-show_streams", str(src)],
            capture_output=True, text=True)
        info = json.loads(probe.stdout) if probe.returncode == 0 else {}
        clip_dur = float(info.get("format", {}).get("duration", dur) or dur)
        has_audio = any(st.get("codec_type") == "audio"
                        for st in info.get("streams", []))
        out = workdir / f"scene_{s['idx']:03d}_norm.mp4"
        factor = max(0.25, dur / max(0.1, clip_dur))
        # Transição assada nas pontas + UMA grade p/ o vídeo todo.
        graph = cinematic.video_filtergraph(
            width, height, dur, kind_in.get(pos, "none"),
            kind_out.get(pos, "none"), cine_opts, apply_grade=True,
            effect=(fx_plan[pos]["preset"], fx_plan[pos]["intensity"]),
            hook_zoom=0.18 if (pos == 0 and ret_opts.get("hook"))
            else 0.0)
        graph = graph.replace("[0:v]", f"[0:v]setpts={factor:.4f}*PTS,", 1)
        # Encode UNIFORME em toda cena (fps/GOP/pix_fmt/áudio): permite
        # concat por stream copy depois, sem re-encodar o vídeo todo
        # (medido: copy 0,10 s vs re-encode 4,07 s por 12 s de vídeo).
        encode = ["-t", str(dur), "-c:v", "libx264", "-preset",
                  "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
                  "-r", "24", "-g", "48", "-keyint_min", "48",
                  "-sc_threshold", "0", "-c:a", "aac", "-b:a", "160k",
                  "-ar", "48000", "-ac", "2"]
        audio_chain = f"aresample=48000,apad,atrim=0:{dur},asetpts=PTS-STARTPTS"
        cmd = [config.FFMPEG, "-y", "-v", "error", "-i", str(src)]
        if has_audio:
            cmd += ["-filter_complex", graph, "-map", "[v]", "-map", "0:a",
                    "-af", audio_chain] + encode + [str(out)]
        else:
            scene_audio = dict(s)
            scene_audio["voice"] = narrator_choice["scene_voice"]
            scene_audio["narrator"] = narrator_choice["narrator"]
            scene_audio["voice_preset"] = voice_preset
            scene_audio["language"] = "en" if english else "pt"
            audio, _voice = make_audio(
                scene_audio, dur, workdir / f"scene_{s['idx']:03d}_audio.wav")
            cmd += ["-i", str(audio), "-filter_complex", graph,
                    "-map", "[v]", "-map", "1:a",
                    "-af", audio_chain] + encode + [str(out)]
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode != 0:
            raise RuntimeError(f"Normalização da cena {s['idx']+1} falhou: "
                               f"{r.stderr[-500:]}")
        normalized.append(out)
    list_file = workdir / "concat.txt"
    list_file.write_text("".join(f"file '{p.resolve()}'\n" for p in normalized))
    base = workdir / "final_base.mp4"
    # Concat por stream copy (cenas com encode uniforme): sem perda de
    # geração e ~40x mais rápido; duração conferida, fallback re-encode.
    expected = sum(float(s["duration_seconds"]) for s in scenes)
    r = subprocess.run([config.FFMPEG, "-y", "-v", "error", "-f", "concat",
                        "-safe", "0", "-i", str(list_file), "-c", "copy",
                        "-movflags", "+faststart", str(base)],
                       capture_output=True, text=True)
    copy_ok = r.returncode == 0 and base.exists() \
        and base.stat().st_size > 0
    if copy_ok:
        probe = subprocess.run(
            [config.FFPROBE, "-v", "quiet", "-print_format", "json",
             "-show_format", str(base)], capture_output=True, text=True)
        try:
            got = float(json.loads(probe.stdout)["format"]["duration"])
            copy_ok = abs(got - expected) <= max(1.0, expected * 0.02)
        except Exception:
            copy_ok = False
    if not copy_ok:
        r = subprocess.run([config.FFMPEG, "-y", "-v", "error", "-f",
                            "concat", "-safe", "0", "-i", str(list_file),
                            "-c:v", "libx264", "-preset", "veryfast",
                            "-crf", "20", "-c:a", "aac", "-b:a", "160k",
                            "-movflags", "+faststart", str(base)],
                           capture_output=True, text=True)
        if r.returncode != 0:
            raise RuntimeError(f"Montagem FFmpeg falhou: {r.stderr[-800:]}")
    if (cine_opts.get("whoosh") and trans_plan) or \
            ret_plan["audio_impacts"]:
        try:
            from . import orchestra as _orch
            from .voice_humanize import read_wav, write_wav
            wav = workdir / "base_audio.wav"
            subprocess.run([config.FFMPEG, "-y", "-v", "error", "-i",
                            str(base), "-vn", "-ar", "44100", str(wav)],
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
            mixed = retention.add_impacts(
                mixed, ret_plan["audio_impacts"], sr=sr,
                options=ret_opts)
            write_wav(wav, mixed, sr)
            remux = workdir / "final_base_whoosh.mp4"
            subprocess.run([config.FFMPEG, "-y", "-v", "error", "-i",
                            str(base), "-i", str(wav), "-map", "0:v",
                            "-map", "1:a", "-c:v", "copy", "-c:a", "aac",
                            "-b:a", "160k", "-shortest", str(remux)],
                           check=True, capture_output=True, text=True)
            remux.replace(base)
            db.event(pid, "Editor",
                     "Diretor de transições: " + "; ".join(
                         f"cena {i['index'] + 1} {i['kind']} "
                         f"({i['reason']})" for i in trans_plan))
        except Exception as e:  # whoosh nunca derruba a produção
            db.event(pid, "Editor", f"Whoosh não aplicado: {e}")
    # Stickers (agente ligado à retenção): overlay na base, antes da
    # legenda; créditos CC BY automáticos junto à produção.
    stk_plan = stickers.apply_stickers(
        scenes, ret_plan, bible.get("stickers"),
        title=prod.get("title") or "")
    stickers.write_credits(workdir, stk_plan)
    # Posicionamento inteligente: stickers/pop-ups/título/CTA desviam
    # do objeto principal (saliência do frame de cada cena); fallback
    # declarado p/ posição fixa se a análise falhar.
    placement_report = {"placements": [], "highlight_placements": {},
                        "title": None, "cta": None}
    try:
        placement_report = smart_placement.place_overlays(
            base, scenes, stk_plan["events"], ret_plan,
            opening_title=(prod.get("opening_title") or "").strip(),
            final_cta=(prod.get("final_cta") or "").strip(),
            aspect=prod.get("aspect", "9:16"),
            options=bible.get("smart_placement"), workdir=workdir)
        smart_placement.write_report(workdir, placement_report)
        if placement_report["placements"]:
            db.event(pid, "Posicionamento Inteligente",
                     "; ".join(
                         f"{p['at_seconds']:.0f}s {p['kind']} "
                         f"{p['position']} (score {p['score']})"
                         for p in placement_report["placements"]) +
                     "; detalhe em smart-placement.md")
    except Exception as e:  # posicionamento nunca derruba a produção
        db.event(pid, "Posicionamento Inteligente",
                 f"Não aplicado (posições fixas mantidas): {e}")
    srt = workdir / "final.srt"
    srt.write_text(make_srt(scenes), encoding="utf-8")
    output = workdir / "final.mp4"
    style = subtitles.normalize_style(db.loads(prod.get("subtitle_style_json"), None)) \
        if prod.get("subtitle_style_json") else None
    texts = subtitles.normalize_screen_texts(db.loads(prod.get("screen_texts_json"), []))
    opening = (prod.get("opening_title") or "").strip()
    cta = (prod.get("final_cta") or "").strip()
    play_w, play_h = subtitles.SIZES.get(
        prod.get("aspect", "9:16"), subtitles.SIZES["9:16"])
    overlay, overlay_styles = cinematic.overlay_events(
        scenes, cine_opts,
        placements=placement_report["highlight_placements"],
        play_w=play_w, play_h=play_h)
    ret_overlay, _ = retention.overlay_events(
        scenes, ret_plan, play_w=play_w, play_h=play_h)
    overlay = overlay + ret_overlay
    caption_burn = bool((style and style.get("enabled")) or texts
                        or opening or cta or overlay)
    # Com queima de legenda, sticker+ASS vão num pass só (antes eram
    # 2 re-encodes do vídeo inteiro); sem queima, sticker na base.
    if stk_plan["events"] and not caption_burn:
        try:
            stk_out = workdir / "final_base_stickers.mp4"
            stickers.apply_overlays(base, stk_out, stk_plan["events"],
                                    width, height)
            stk_out.replace(base)
            db.event(pid, "Agente de Stickers",
                     f"{len(stk_plan['events'])} sticker(s): " +
                     "; ".join(f"{e['at_seconds']:.0f}s {e['sticker']} "
                               f"({e['reason']})"
                               for e in stk_plan["events"]) +
                     "; créditos CC BY em creditos-stickers.md")
        except Exception as e:  # sticker nunca derruba a produção
            db.event(pid, "Agente de Stickers",
                     f"Overlay não aplicado: {e}")
    if caption_burn:
        ass = workdir / "legendas.ass"
        # Agente de Sincronia: tempos reais da voz (Whisper) alinhados ao
        # roteiro; fallback proporcional registrado no diário.
        synced, sync_report = caption_sync.sync_scenes(
            scenes, base, language="en" if english else "pt")
        db.event(pid, "Agente de Sincronia",
                 f"Legenda: {sync_report['method']} — {sync_report['detail']}")
        # Destaques sincronizados à voz real quando há tempos do Whisper.
        overlay, _ = cinematic.overlay_events(
            scenes, cine_opts, synced_timings=synced,
            placements=placement_report["highlight_placements"],
            play_w=play_w, play_h=play_h)
        overlay = overlay + ret_overlay
        ass.write_text(subtitles.build_ass(
            scenes, style or subtitles.default_style(), texts,
            aspect=prod.get("aspect", "9:16"),
            opening_title=opening, final_cta=cta,
            synced_timings=synced, overlay_events=overlay,
            overlay_style_lines=cinematic.overlay_style_lines(width)
            + retention.overlay_style_lines(width),
            title_placement=placement_report.get("title"),
            cta_placement=placement_report.get("cta")),
            encoding="utf-8")
        if stk_plan["events"]:
            try:
                stickers.apply_overlays(
                    base, output, stk_plan["events"], width, height,
                    extra_filter=subtitles.ass_filter(ass))
                db.event(pid, "Agente de Stickers",
                         f"{len(stk_plan['events'])} sticker(s) + legenda "
                         "num pass só; créditos CC BY em "
                         "creditos-stickers.md")
            except Exception as e:  # sticker nunca derruba a produção
                db.event(pid, "Agente de Stickers",
                         f"Overlay não aplicado: {e}")
                subtitles.burn_ass(base, ass, output)
        else:
            subtitles.burn_ass(base, ass, output)
    else:
        import shutil
        shutil.copyfile(base, output)
    return output, srt

def _ts(seconds):
    ms = int(round(seconds * 1000))
    h, ms = divmod(ms, 3600000); m, ms = divmod(ms, 60000); s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"

def make_srt(scenes):
    out, t = [], 0.0
    for i, s in enumerate(scenes, 1):
        dur = float(s["duration_seconds"])
        text = (s.get("dialogue") or s.get("narration") or "").strip()
        if text:
            out.append(f"{i}\n{_ts(t)} --> {_ts(t + dur)}\n{text}\n")
        t += dur
    return "\n".join(out)

def _worst_voice_report(workdir):
    """Pior relatório de voz das cenas (menor SNR) p/ o supervisor
    validar ruído/SNR da produção inteira. None sem relatórios."""
    reports = []
    for path in sorted(Path(workdir).glob("scene_*_voice_report.json")):
        try:
            report = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if (report.get("after") or {}).get("snr_db") is not None:
            reports.append(report)
    if not reports:
        return None
    worst = min(reports, key=lambda r: r["after"]["snr_db"])
    return {**worst, "scenes_measured": len(reports)}


def quality_control(pid, prod, output: Path):
    scenes = db.q("SELECT * FROM scenes WHERE production_id=? ORDER BY idx", (pid,))
    issues, critical = [], []
    probe = {}
    r = subprocess.run([config.FFPROBE, "-v", "quiet", "-print_format", "json",
                        "-show_format", "-show_streams", str(output)],
                       capture_output=True, text=True)
    if r.returncode == 0:
        probe = json.loads(r.stdout)
    duration = float(probe.get("format", {}).get("duration", 0))
    streams = probe.get("streams", [])
    video = next((s for s in streams if s["codec_type"] == "video"), {})
    has_audio = any(s["codec_type"] == "audio" for s in streams)
    if not video:
        critical.append("sem faixa de vídeo")
    if not has_audio:
        issues.append("sem faixa de áudio")
    if abs(duration - prod["duration_seconds"]) > max(3, prod["duration_seconds"] * 0.05):
        issues.append(f"duração {duration:.1f}s difere do alvo {prod['duration_seconds']}s")
    done = sum(1 for s in scenes if s["status"] == "done")
    if done != len(scenes):
        critical.append(f"{len(scenes)-done} cena(s) incompleta(s)")
    bible = db.loads(prod.get("bible_json"), {}) or {}
    ret_plan = retention.plan_retention(
        scenes, bible.get("retention"), title=prod.get("title") or "")
    for issue in ret_plan["issues"]:
        issues.append(f"retenção {issue['agent']}: {issue['problem']}")
    for c in bible.get("characters", []):
        missing = [s["idx"] + 1 for s in scenes if c["name"] not in (s["prompt"] or "")]
        if missing:
            issues.append(f"{c['name']} ausente do prompt das cenas {missing[:5]}")
    # Agente de Áudio: orquestra música/pausas com o visual cena a
    # cena e verifica clima da melodia; o supervisor fiscaliza.
    audio_report = audio_agent.AudioAgent(
        bible.get("audio_agent")).verify_production(
            scenes=[dict(s) for s in scenes])
    # Supervisor: valida as saídas dos agentes contra critérios
    # objetivos, corrige o seguro e escala o resto (supervisor.py).
    workdir = config.STORAGE_DIR / pid
    sup = supervisor.Supervisor(pid, bible.get("supervisor"),
                                workdir=workdir)
    sup_result = sup.supervise({
        "scenes": [dict(s) for s in scenes],
        "target_seconds": prod["duration_seconds"],
        "aspect": prod.get("aspect"),
        "transitions": bible.get("transition_director"),
        "retention_qc": ret_plan["qc"],
        "has_audio": has_audio,
        "voice_report": _worst_voice_report(workdir),
        "audio_agent_report": audio_report,
        "output_path": str(output),
    })
    for esc in sup_result.get("escalations", []):
        issues.append(f"supervisor [{esc['severity']}]: {esc['problem']}")
    return {"duration_seconds": round(duration, 2), "target_seconds": prod["duration_seconds"],
            "supervisor": {k: sup_result.get(k) for k in
                           ("enabled", "score", "verdict", "fixes",
                            "escalations")},
            "width": video.get("width"), "height": video.get("height"),
            "has_audio": has_audio, "scenes_done": done, "scenes_total": len(scenes),
            "issues": issues, "critical": critical,
            "audio_agent": {"verdict": audio_report.get("verdict"),
                            "plan": audio_report.get("plan", [])},
            "retention_qc": ret_plan["qc"],
            "sticker_credits": stickers.plan_stickers(
                scenes, ret_plan, bible.get("stickers"),
                title=prod.get("title") or "")["credits"],
            "file_size_mb": round(output.stat().st_size / 1e6, 2) if output.exists() else 0}

def regenerate_scene(pid, scene_id):
    scene = db.one("SELECT * FROM scenes WHERE id=? AND production_id=?", (scene_id, pid))
    if not scene:
        return False
    db.update("scenes", scene_id, {"status": "pending", "clip_path": None})
    _set(pid, status="queued", stage=f"Regenerando cena {scene['idx']+1}", progress=10)
    db.event(pid, "Editor", f"Cena {scene['idx']+1} marcada para regeneração (seed novo).")
    db.update("scenes", scene_id, {"seed": (scene["seed"] or 0) + 1000})
    return enqueue(pid)
