import os, sys, tempfile, unittest
from pathlib import Path

# banco/storage isolados para o teste
tmp = tempfile.mkdtemp(prefix="beyond-test-")
os.environ["BEYOND_DATA_DIR"] = tmp
# testes rápidos e offline: sem LLM/TTS/música/banco (integrações testadas à parte)
for _k in ("LLM_BASE_URL", "TTS_COMMAND", "MUSIC_COMMAND", "WHISPER_COMMAND"):
    os.environ[_k] = ""
os.environ["BEYOND_STOCK_BG"] = "0"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.app import agents, db, pipeline  # noqa: E402

class TestAgents(unittest.TestCase):
    def test_scene_count_scales_with_duration(self):
        chars = [{"name": "Caio", "seed": 7}]
        scenes, _ = agents.roteirista("Um herói e sua chama", "", 300, chars, "serie")
        self.assertEqual(len(scenes), 50)  # 5 min / 6 s
        scenes, _ = agents.roteirista("Um herói e sua chama", "", 1800, chars, "serie")
        self.assertEqual(len(scenes), 300)  # 30 min

    def test_character_bible_in_every_prompt(self):
        # Legado: ficha só entra com BEYOND_CHARACTERS=1 (padrão desligado,
        # estúdio de vídeo narrado — decisão 14 dez 2026).
        os.environ["BEYOND_CHARACTERS"] = "1"
        self.addCleanup(os.environ.pop, "BEYOND_CHARACTERS", None)
        chars = [{"name": "Caio", "seed": 7, "appearance": "cabelo cacheado",
                  "wardrobe": "moletom bordô", "age_visual": "23 anos"}]
        scenes, _ = agents.roteirista("ideia", "", 60, chars, "cinematografico")
        scenes = agents.diretor(scenes, 60)
        scenes = agents.continuidade(scenes, chars)
        scenes = agents.produtor_visual(scenes, chars,
                                        agents.diretor_de_arte("cinematografico", "9:16"))
        for s in scenes:
            self.assertIn("Caio", s["prompt"])
            self.assertIn("moletom bordô", s["prompt"])
        self.assertEqual(scenes[0]["seed"], 7)  # seed-base do elenco

class TestEndToEnd(unittest.TestCase):
    def test_full_production_produces_mp4(self):
        db.init()
        user = {"id": db.uid(), "email": "teste@beyond.ai", "name": "Teste",
                "password_hash": "x", "created_at": db.now()}
        db.insert("users", user)
        project = {"id": db.uid(), "owner_id": user["id"], "title": "Teste",
                   "idea": "Uma chama que guarda um segredo", "style": "cinematografico",
                   "aspect": "9:16", "created_at": db.now(), "updated_at": db.now()}
        db.insert("projects", project)
        prod = {"id": db.uid(), "project_id": project["id"], "owner_id": user["id"],
                "title": "Teste", "idea": project["idea"], "script": "",
                "style": "cinematografico", "aspect": "9:16", "duration_seconds": 18,
                "engine": "local_preview", "status": "queued", "progress": 0,
                "stage": "", "bible_json": None, "output_path": None, "srt_path": None,
                "qc_json": None, "error": None, "created_at": db.now(),
                "updated_at": db.now()}
        db.insert("productions", prod)
        pipeline.run_production(prod["id"])
        final = db.one("SELECT * FROM productions WHERE id=?", (prod["id"],))
        self.assertEqual(final["status"], "done", final.get("error"))
        self.assertTrue(Path(final["output_path"]).exists())
        self.assertTrue(Path(final["srt_path"]).exists())
        qc = db.loads(final["qc_json"])
        self.assertAlmostEqual(qc["duration_seconds"], 18, delta=2)
        self.assertTrue(qc["has_audio"])
        self.assertEqual((qc["width"], qc["height"]), (720, 1280))

if __name__ == "__main__":
    unittest.main()

class TestModelCatalog(unittest.TestCase):
    def test_catalog_covers_every_stage_with_license(self):
        from backend.app.models_catalog import catalog_with_status
        catalog = catalog_with_status()
        stages = {m["stage"] for m in catalog}
        self.assertTrue({"roteiro","keyframe","video","voz","musica",
                         "legenda","upscale","interpolacao"} <= stages)
        for m in catalog:
            self.assertTrue(m["license"], m["id"])
            self.assertIn("available", m)
        # previz local é o único garantido sem setup
        local = next(m for m in catalog if m["id"] == "local_preview")
        self.assertTrue(local["available"])

    def test_video_engines_and_fallback_chain(self):
        from backend.app.engines import ENGINES
        from backend.app.models_catalog import VIDEO_FALLBACK_CHAIN
        for name in VIDEO_FALLBACK_CHAIN:
            self.assertIn(name, ENGINES)
        self.assertEqual(VIDEO_FALLBACK_CHAIN[-1], "local_preview")
        # sem ComfyUI/GPU nesta máquina, só o previz está disponível
        available = [n for n in VIDEO_FALLBACK_CHAIN if ENGINES[n].health()["available"]]
        self.assertEqual(available, ["local_preview"])

class TestStockAndScript(unittest.TestCase):
    def test_location_query_mapping(self):
        from backend.app.stock import query_for_location, MOOD_QUERIES
        self.assertIn("corridor", query_for_location("Corredor antigo"))
        self.assertIn("forest", query_for_location("Floresta enevoada"))
        self.assertTrue(MOOD_QUERIES)

    def test_multiline_idea_becomes_scenes(self):
        from backend.app import agents
        idea = "Caio entra no corredor.\nBrasa ri no ombro dele.\nLia chega com um nome."
        scenes, origin = agents.roteirista(idea, "", 30, [{"name": "Caio"}], "cinematografico")
        self.assertEqual(origin, "roteiro_do_usuario")
        self.assertIn("corredor", scenes[0]["narration"])
        self.assertNotIn("Lia chega", scenes[0]["narration"])
