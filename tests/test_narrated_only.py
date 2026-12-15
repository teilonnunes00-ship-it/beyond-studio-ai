"""14 dez 2026: estúdio SÓ de vídeo narrado.

Sistema de personagem atrás da flag legada BEYOND_CHARACTERS (desligada
por padrão): sem ficha, sem protagonista, sem boneco no previz, sem
referência de personagem, UI/API sem campos de personagem no fluxo
normal. Dados antigos não são apagados, só fora do caminho.
"""
import os, sys, tempfile, unittest
from pathlib import Path

tmp = tempfile.mkdtemp(prefix="beyond-narrated-test-")
os.environ.setdefault("BEYOND_DATA_DIR", tmp)
os.environ.pop("BEYOND_CHARACTERS", None)
for _k in ("LLM_BASE_URL", "TTS_COMMAND", "MUSIC_COMMAND", "WHISPER_COMMAND"):
    os.environ.setdefault(_k, "")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.app import agents, config, db, engines, pipeline  # noqa: E402

CHARS = [{"name": "Caio", "seed": 7, "appearance": "pele clara",
          "wardrobe": "moletom bordô", "age_visual": "23 anos",
          "color": "#b03050", "reference_image": "/tmp/caio.jpg"}]


class TestFlagPadrao(unittest.TestCase):
    def test_flag_desligada_por_padrao(self):
        self.assertFalse(config.characters_enabled())

    def test_pedido_explicito_nao_reativa(self):
        self.assertFalse(agents.explicit_character_request(
            "Fogo no Peito: Caio e Brasa, protagonista e personagem", "",
            CHARS))
        self.assertTrue(agents.narration_only(
            "serie", "Fogo no Peito", "", CHARS))


class TestPipelineNarrado(unittest.TestCase):
    def _plan_scenes(self, idea, script="", style="documentario"):
        scenes, _ = agents.roteirista(idea, script, 60, CHARS, style)
        scenes = agents.diretor(scenes, 60)
        scenes = agents.continuidade(scenes, CHARS)
        scenes = agents.produtor_visual(
            scenes, CHARS, agents.diretor_de_arte(style, "16:9"))
        audio = agents.diretor_de_audio(scenes, CHARS)
        return scenes, audio

    def test_ficha_ignorada_nos_prompts(self):
        scenes, audio = self._plan_scenes("Mistérios do oceano profundo")
        for s in scenes:
            self.assertEqual(s["character_names"], [])
            self.assertIn("no character", s["prompt"])
            self.assertNotIn("Caio", s["prompt"] + s["narration"])
            self.assertNotIn("moletom", s["prompt"])
            self.assertIn("character", s["negative_prompt"])
        self.assertEqual(audio["voices"], {})

    def test_cameras_do_tema_sem_rosto(self):
        scenes, _ = self._plan_scenes("O centro da galáxia")
        for s in scenes:
            for proibido in ("rosto", "mãos", "personagem", "olhar"):
                self.assertNotIn(proibido, s["camera"])

    def test_biblia_modo_video_narrado(self):
        bible = agents.build_bible("ideia", "documentario", "16:9", 60,
                                   CHARS, "teste")
        self.assertEqual(bible["mode"], "video_narrado")
        self.assertEqual(bible["characters"], [])

    def test_plan_nao_cria_protagonista_nem_usa_ficha_salva(self):
        db.init()
        user = {"id": db.uid(), "email": "narrado@beyond.ai", "name": "N",
                "password_hash": "x", "created_at": db.now()}
        db.insert("users", user)
        project = {"id": db.uid(), "owner_id": user["id"],
                   "title": "Fogo no Peito", "idea": "Caio e Brasa",
                   "style": "serie", "aspect": "9:16",
                   "created_at": db.now(), "updated_at": db.now()}
        db.insert("projects", project)
        # ficha antiga salva: NÃO pode ser apagada nem usada
        ficha = {"id": db.uid(), "project_id": project["id"], "name": "Caio",
                 "role": "protagonista", "age_visual": "23 anos",
                 "appearance": "pele clara", "hair": "", "wardrobe": "",
                 "traits": "", "personality": "", "voice": "pm_alex",
                 "reference_notes": "", "seed": 7, "color": "#b03050",
                 "reference_image": "", "created_at": db.now()}
        db.insert("characters", ficha)
        prod = {"id": db.uid(), "project_id": project["id"],
                "owner_id": user["id"], "title": "Teste narrado",
                "idea": "Caio, protagonista, e Brasa no oceano profundo",
                "script": "", "style": "documentario", "aspect": "16:9",
                "duration_seconds": 30, "engine": "local_preview",
                "status": "queued", "progress": 0, "stage": "",
                "bible_json": None, "output_path": None, "srt_path": None,
                "qc_json": None, "error": None, "created_at": db.now(),
                "updated_at": db.now()}
        db.insert("productions", prod)
        _, scenes = pipeline.plan(prod["id"])
        bible = db.loads(db.one(
            "SELECT bible_json FROM productions WHERE id=?",
            (prod["id"],))["bible_json"])
        self.assertEqual(bible["mode"], "video_narrado")
        self.assertEqual(bible["characters"], [])
        for s in scenes:
            self.assertEqual(db.loads(s["character_names"]), [])
            # nome só aparece se estiver no texto da ideia do usuário;
            # nenhuma ficha/identidade é injetada e o prompt manda
            # explicitamente não gerar personagem/pessoas.
            self.assertIn("no character, no protagonist, no people",
                          s["prompt"])
        # dado antigo preservado, nenhum protagonista novo criado
        salvos = db.q("SELECT * FROM characters WHERE project_id=?",
                      (project["id"],))
        self.assertEqual([c["name"] for c in salvos], ["Caio"])


class TestPrevizSemBoneco(unittest.TestCase):
    def test_keyframe_ignora_personagem(self):
        scene = {"idx": 0, "seed": 42, "location": "deep ocean",
                 "sequence_name": "Abertura", "narration": "O oceano.",
                 "title": "Cena 1", "duration_seconds": 6}
        out = Path(tmp) / "keyframe.jpg"
        engines.make_keyframe(scene, CHARS, "16:9", out)
        self.assertTrue(out.exists() and out.stat().st_size > 0)


class TestApiSemPersonagem(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from fastapi.testclient import TestClient
        from backend.app import auth
        from backend.app.main import app
        db.init()
        cls.client = TestClient(app)
        user = {"id": db.uid(), "email": "api-narrado@beyond.ai",
                "name": "API", "password_hash": auth.hash_password("senha-123"),
                "created_at": db.now()}
        db.insert("users", user)
        cls.h = {"Authorization": f"Bearer {auth.create_session(user['id'])}"}
        r = cls.client.post("/api/projects", headers=cls.h,
                            json={"title": "Doc", "idea": "oceano"})
        cls.project_id = r.json()["id"]
        cls.default_style = r.json()["style"]

    def test_health_declara_video_narrado(self):
        r = self.client.get("/api/health")
        self.assertEqual(r.json()["mode"], "video_narrado")
        self.assertFalse(r.json()["characters_enabled"])

    def test_estilo_padrao_documentario(self):
        self.assertEqual(self.default_style, "documentario")

    def test_endpoints_personagem_fechados(self):
        pid = self.project_id
        self.assertEqual(self.client.get(
            f"/api/projects/{pid}/characters", headers=self.h).status_code,
            403)
        self.assertEqual(self.client.post(
            f"/api/projects/{pid}/characters", headers=self.h,
            json={"name": "Caio"}).status_code, 403)
        self.assertEqual(self.client.delete(
            "/api/characters/qualquer", headers=self.h).status_code, 403)


class TestSemSiteUi(unittest.TestCase):
    """15 dez 2026: Teilon não usa o site; launcher/frontend/apps
    removidos, motor (API) continua."""

    def test_pastas_de_ui_removidas(self):
        root = Path(__file__).resolve().parents[1]
        for gone in ("launcher", "frontend", "apps"):
            self.assertFalse((root / gone).exists(), gone)

    def test_raiz_reporta_motor_sem_ui(self):
        from fastapi.testclient import TestClient
        from backend.app.main import app
        r = TestClient(app, raise_server_exceptions=False).get("/")
        self.assertEqual(r.status_code, 200)
        self.assertIsNone(r.json()["ui"])


if __name__ == "__main__":
    unittest.main()
