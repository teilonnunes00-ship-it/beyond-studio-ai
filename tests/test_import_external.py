"""Importação de vídeo externo p/ o editor: parse do roteiro e títulos."""
import os, sys, tempfile, unittest
from pathlib import Path

tmp = tempfile.mkdtemp(prefix="beyond-import-test-")
os.environ["BEYOND_DATA_DIR"] = tmp
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import import_external_video as imp  # noqa: E402

SCRIPT = """What If You Flew Straight Through the Universe Forever?

Chapter 1 · Leaving Earth (0:00)
- S1 · 0:00 · img 1 · ZI → PUSH — “Imagine you leave Earth right now.”
- S2 · 0:10 · img 2 · PL → DIS — “The city lights below.”
Chapter 2 · The Solar System (0:50)
- S3 · 0:20 · img 35 · ZO → FADE — “Dozens of dwarf galaxies.”
"""


class TestParseScript(unittest.TestCase):
    def test_cenas_capitulos_e_narracao(self):
        scenes = imp.parse_script(SCRIPT)
        self.assertEqual([s["index"] for s in scenes], [1, 2, 3])
        self.assertEqual(scenes[0]["chapter"], "Chapter 1 · Leaving Earth (0:00)")
        self.assertEqual(scenes[2]["chapter"],
                         "Chapter 2 · The Solar System (0:50)")
        self.assertEqual(scenes[2]["img"], 35)  # imagem reusada fora de ordem
        self.assertEqual(scenes[0]["movement"], "zoom_in")
        self.assertIn("leave Earth", scenes[0]["narration"])

    def test_titulo_de_imagem_limpo(self):
        self.assertEqual(
            imp.clean_image_title(
                "Cena 01 - Terra em Órbita Baixa - 16x9 1920x1080.jpg"),
            "Cena 01 - Terra em Órbita Baixa")
        self.assertEqual(imp.clean_image_title(""), "")


if __name__ == "__main__":
    unittest.main()
