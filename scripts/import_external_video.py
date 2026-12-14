"""Importa um vídeo produzido FORA do estúdio como produção editável.

Caso de uso: documentário montado por script externo (ex.: Beyond Curious,
90 cenas x 10s) que precisa abrir no editor de timeline do BEYOND STUDIO AI
(trocar cena por vídeo de banco, desfazer, trocar estilo de legenda/textos
e re-renderizar) sem regenerar narração/música e sem tocar no MP4 original.

O que o editor espera (backend/app/editor.py + pipeline.assemble):
- productions (status=done, output_path=final.mp4, srt_path=final.srt) e
  scenes ordenadas por idx, cada uma com clip_path EXISTENTE e COM ÁUDIO
  (clipe mudo faz o assemble regenerar TTS — por isso cada clipe importado
  recebe a fatia correspondente do áudio mixado original), keyframe_path
  (miniatura da timeline), duration_seconds e narration (legenda/SRT).
- storage/<pid>/final.mp4 (entregue, com legenda queimada) e
  final_base.mp4 (sem legenda; é sobre ele que o re-render queima o ASS).
- subtitle_style_json / opening_title / final_cta / screen_texts_json para
  a tela de legendas abrir com o que já está queimado no vídeo.
- bible_json["cinematic"] desligando transições/grade/whoosh quando os
  clipes já trazem isso assado (senão o re-render aplica em dobro);
  contador/destaques ligados para o re-render não perdê-los.

Segurança: o MP4 original nunca é aberto para escrita; final.mp4 é CÓPIA
(nunca hardlink — o re-render sobrescreve final.mp4 no lugar e um hardlink
corromperia o original). Hash SHA-256 do original é conferido antes/depois.
Idempotente: se já existe produção importada com o mesmo título/dono,
aborta (use --force-new para importar outra cópia mesmo assim).

Exemplo (documentário de 14 dez 2026):
  python3 scripts/import_external_video.py \
    --owner-name Teilon --owner-created 2026-12-13 \
    --title "What If You Flew Straight Through the Universe Forever?" \
    --project-title "Beyond Curious" \
    --final ~/workspace/beyond-curios/what-if-you-flew-straight-15min.mp4 \
    --workdir ~/workspace/beyond-curios/flew-straight-work \
    --script ~/workspace/user/files/<roteiro>.txt \
    --credits ~/workspace/beyond-curios/what-if-you-flew-straight-creditos.json \
    --opening-title "WHAT IF YOU FLEW STRAIGHT THROUGH THE UNIVERSE FOREVER?" \
    --final-cta "Subscribe to Beyond Curious"

Layout esperado do --workdir (o do build externo):
  clips/clipNN.mp4   clipe de vídeo da cena NN (mudo ok)
  images/imgNN.jpg   imagem/keyframe da cena NN
  mixed.wav          áudio final mixado (narração+música) do vídeo todo
  with_audio.mp4     base sem legenda queimada (vira final_base.mp4)
  legendas.ass       (opcional) legenda queimada no entregue
Roteiro: linhas "- S<n> · <tempo> · img <n> · <mov> → <trans> — “<fala>”"
e capítulos "Chapter N · ...". Sem roteiro, use --scene-seconds e as cenas
entram sem narração (SRT vazio).
"""
import argparse, hashlib, json, re, shutil, sqlite3, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.app import config, db, editor, pipeline, subtitles  # noqa: E402

MOVES = {"ZI": "zoom_in", "ZO": "zoom_out", "PL": "pan_left",
         "PR": "pan_right", "PU": "pan_up", "PD": "pan_down"}


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def parse_script(text):
    """Cenas do roteiro externo: capítulo, imagem, movimento, narração."""
    scenes, chapter = [], ""
    for line in text.splitlines():
        if line.startswith("Chapter "):
            chapter = line.strip()
        m = re.match(r"- S(\d+) · [\d:]+ · img (\d+) · (\w+) → (\w+) — “(.+)”",
                     line.strip())
        if m:
            n, img, move, trans, narration = m.groups()
            scenes.append({"index": int(n), "img": int(img),
                           "chapter": chapter, "movement": MOVES.get(move, move),
                           "transition_out": trans, "narration": narration})
    scenes.sort(key=lambda s: s["index"])
    return scenes


def clean_image_title(name):
    return re.sub(r"\s*-\s*16x9\s*1920x1080\.jpg$", "", name or "").strip()


def find_owner(name=None, created=None, owner_id=None):
    if owner_id:
        row = db.one("SELECT * FROM users WHERE id=?", (owner_id,))
        if not row:
            raise SystemExit(f"dono {owner_id} não existe")
        return row
    rows = db.q("SELECT * FROM users WHERE name=? ORDER BY created_at", (name,))
    if created:
        rows = [r for r in rows if (r["created_at"] or "").startswith(created)]
    if len(rows) != 1:
        raise SystemExit(f"dono ambíguo/inexistente: {len(rows)} conta(s) "
                         f"para name={name!r} created={created!r}")
    return rows[0]


def mux_scene_clip(args):
    clip, mixed, start, seconds, out = args
    if out.exists() and out.stat().st_size > 100_000:
        return out
    tmp = out.with_suffix(".tmp.mp4")
    r = subprocess.run(
        [config.FFMPEG, "-y", "-v", "error", "-i", str(clip),
         "-ss", str(start), "-t", str(seconds), "-i", str(mixed),
         "-map", "0:v", "-map", "1:a", "-c:v", "copy",
         "-c:a", "aac", "-b:a", "160k", "-t", str(seconds),
         "-movflags", "+faststart", str(tmp)],
        capture_output=True, text=True)
    if r.returncode != 0 or not tmp.exists():
        raise RuntimeError(f"mux {out.name} falhou: {r.stderr[-400:]}")
    tmp.replace(out)
    return out


def copy_file(src, dst):
    """Cópia de verdade (reflink se o FS suportar); nunca hardlink."""
    if dst.exists() and dst.stat().st_size == src.stat().st_size:
        return dst
    r = subprocess.run(["cp", "--reflink=auto", str(src), str(dst)],
                       capture_output=True, text=True)
    if r.returncode != 0:
        shutil.copyfile(src, dst)
    return dst


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--title", required=True)
    ap.add_argument("--final", required=True, help="MP4 entregue (intacto)")
    ap.add_argument("--workdir", required=True, help="assets do build externo")
    ap.add_argument("--script", help="roteiro .txt (narração/capítulos)")
    ap.add_argument("--credits", help="JSON de créditos por cena")
    ap.add_argument("--owner-name")
    ap.add_argument("--owner-created", help="prefixo da data de criação (YYYY-MM-DD)")
    ap.add_argument("--owner-id")
    ap.add_argument("--project-title", default="Importados")
    ap.add_argument("--aspect", default="16:9")
    ap.add_argument("--scene-seconds", type=float, default=10.0)
    ap.add_argument("--subtitle-preset", default="karaoke")
    ap.add_argument("--opening-title", default="")
    ap.add_argument("--final-cta", default="")
    ap.add_argument("--idea", default="")
    ap.add_argument("--force-new", action="store_true")
    a = ap.parse_args()

    final, work = Path(a.final).expanduser(), Path(a.workdir).expanduser()
    for p in (final, work / "clips", work / "images",
              work / "mixed.wav", work / "with_audio.mp4"):
        if not p.exists():
            raise SystemExit(f"não existe: {p}")
    hash_before = sha256(final)

    db.init()
    owner = find_owner(a.owner_name, a.owner_created, a.owner_id)
    existing = db.q("SELECT id FROM productions WHERE owner_id=? AND title=?",
                    (owner["id"], a.title))
    if existing and not a.force_new:
        raise SystemExit(f"já importado: production {existing[0]['id']} "
                         "(use --force-new p/ outra cópia)")

    script_text = Path(a.script).expanduser().read_text(encoding="utf-8") \
        if a.script else ""
    parsed = parse_script(script_text) if script_text else []
    credits = {}
    if a.credits:
        meta = json.loads(Path(a.credits).expanduser().read_text(encoding="utf-8"))
        credits = {c["scene"]: c for c in meta.get("credits", [])}
    clip_files = sorted((work / "clips").glob("clip*.mp4"))
    n = len(parsed) or len(clip_files)
    if n == 0 or len(clip_files) < n:
        raise SystemExit(f"cenas={n} clipes={len(clip_files)}: não bate")
    if parsed and [s["index"] for s in parsed] != list(range(1, n + 1)):
        raise SystemExit("roteiro não é 1..N sequencial")

    # Backup do banco antes de escrever (WAL-safe via API do sqlite3).
    backup = config.DATA_DIR / f"beyond.db.bak-import-{db.uid()[:8]}"
    src = sqlite3.connect(config.DB_PATH)
    dst = sqlite3.connect(backup)
    src.backup(dst)
    dst.close(); src.close()

    project = db.one("SELECT * FROM projects WHERE owner_id=? AND title=?",
                     (owner["id"], a.project_title))
    if not project:
        project = {"id": db.uid(), "owner_id": owner["id"],
                   "title": a.project_title, "idea": a.idea or a.title,
                   "style": "documentario", "aspect": a.aspect,
                   "created_at": db.now(), "updated_at": db.now()}
        db.insert("projects", project)

    pid = db.uid()
    store = config.STORAGE_DIR / pid
    store.mkdir(parents=True, exist_ok=True)
    total = round(n * a.scene_seconds)

    # Clipes por cena COM a fatia do áudio mixado original (sem regenerar
    # voz/música): é o que o editor usa ao trocar/restaurar/re-renderizar.
    jobs = []
    for i in range(n):
        jobs.append((work / "clips" / f"clip{i + 1:02d}.mp4",
                     work / "mixed.wav", i * a.scene_seconds,
                     a.scene_seconds, store / f"scene_{i:03d}.mp4"))
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(mux_scene_clip, jobs))
    for i in range(n):
        img = (parsed[i]["img"] if parsed else i + 1)
        copy_file(work / "images" / f"img{img:02d}.jpg",
                  store / f"scene_{i:03d}.jpg")
    copy_file(final, store / "final.mp4")                 # cópia, não link
    copy_file(work / "with_audio.mp4", store / "final_base.mp4")
    if (work / "legendas.ass").exists():
        copy_file(work / "legendas.ass", store / "legendas.ass")
    if a.credits:
        copy_file(Path(a.credits).expanduser(), store / "creditos.json")

    bible = {
        "imported_external": {
            "source_final": str(final), "source_final_sha256": hash_before,
            "source_workdir": str(work), "scenes": n,
            "scene_seconds": a.scene_seconds,
            "note": "Vídeo montado fora do estúdio e importado p/ o editor; "
                    "clipes já trazem movimento/transição/grade assados e a "
                    "fatia do áudio mixado original."},
        "characters": [],
        # Re-render não pode aplicar transição/grade/whoosh em dobro;
        # contador/destaques ficam ligados p/ não sumirem no re-render.
        "cinematic": {"transitions": False, "grade": False, "whoosh": False,
                      "grain": 0, "vignette": False, "counter": True,
                      "highlights": True,
                      "counter_label": "Light travel time from Earth (approx.)"},
    }
    prod = {"id": pid, "project_id": project["id"], "owner_id": owner["id"],
            "title": a.title, "idea": a.idea or a.title, "script": script_text,
            "style": "documentario", "aspect": a.aspect,
            "duration_seconds": total, "engine": "imported_external",
            "status": "done", "progress": 100,
            "stage": "Vídeo pronto (importado p/ o editor)",
            "bible_json": db.dumps(bible),
            "output_path": str(store / "final.mp4"),
            "srt_path": str(store / "final.srt"), "qc_json": None,
            "error": None, "created_at": db.now(), "updated_at": db.now(),
            "preset": "profissional", "gpu": "l40_community",
            "use_keyframe": 0,
            "subtitle_style_json": db.dumps(
                subtitles.default_style(a.subtitle_preset)),
            "screen_texts_json": db.dumps([]),
            "opening_title": a.opening_title[:160],
            "final_cta": a.final_cta[:160]}
    db.insert("productions", prod)

    scene_rows = []
    for i in range(n):
        s = parsed[i] if parsed else {}
        credit = credits.get(i + 1, {})
        title = clean_image_title(credit.get("title")) or f"Cena {i + 1}"
        row = {"id": db.uid(), "production_id": pid, "idx": i,
               "sequence_name": s.get("chapter", ""), "title": title,
               "location": "", "action": "",
               "narration": s.get("narration", ""), "dialogue": "",
               "camera": s.get("movement", ""),
               "prompt": credit.get("title", title),
               "negative_prompt": "", "duration_seconds": a.scene_seconds,
               "character_names": "[]",
               "continuity": (f"transição de saída: {s['transition_out']}"
                              if s.get("transition_out") else ""),
               "status": "done",
               "clip_path": str(store / f"scene_{i:03d}.mp4"),
               "keyframe_path": str(store / f"scene_{i:03d}.jpg"),
               "seed": i + 1, "error": None, "origin": "imported",
               "origin_meta": db.dumps(credit) if credit else None,
               "backup_clip_path": None, "backup_duration": None,
               "backup_origin": None}
        db.insert("scenes", row)
        scene_rows.append(row)

    (store / "final.srt").write_text(pipeline.make_srt(scene_rows),
                                     encoding="utf-8")
    qc = pipeline.quality_control(pid, prod, store / "final.mp4")
    db.update("productions", pid, {"qc_json": db.dumps(qc)})
    db.event(pid, "Editor",
             f"Vídeo externo importado p/ o editor: {n} cenas de "
             f"{a.scene_seconds:g}s, narração/música originais preservadas, "
             f"MP4 entregue intacto (sha256 {hash_before[:12]}…). "
             "Troca de cena, desfazer e estilo de legenda re-renderizam a "
             "partir dos clipes importados (720p, formato do estúdio).")

    tl = editor.timeline(pid)
    hash_after = sha256(final)
    assert hash_after == hash_before, "MP4 original mudou durante a importação!"
    assert len(tl["scenes"]) == n and abs(tl["total_duration"] - total) < 0.01
    print(json.dumps({
        "production_id": pid, "project_id": project["id"],
        "owner_id": owner["id"], "scenes": n,
        "timeline_total_seconds": tl["total_duration"],
        "keyframes": sum(1 for s in tl["scenes"] if s["keyframe_url"]),
        "qc": qc, "db_backup": str(backup),
        "original_sha256_before": hash_before,
        "original_sha256_after": hash_after,
        "storage": str(store)}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
