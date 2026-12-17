"""Supervisor: erros plantados dos tipos reais do canal.

Urano/Netuno trocados (Voyager), melodia inaudível (buraco negro),
legenda dessincronizada/estimada, overlay sobre a legenda, crédito
faltando/NC, placeholder, imagem repetida, monotonia, arquivo ausente.
O monitor tem que pegar todos, corrigir o seguro e escalar o resto.
"""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from backend.app import supervisor as sup


def cena(narration, chosen=None, alternatives=None, dur=10):
    return {"narration": narration, "duration_seconds": dur,
            "chosen": chosen, "alternatives": alternatives or []}


class TestErrosPlantados(unittest.TestCase):
    def test_urano_netuno_trocados_corrige_com_alternativa(self):
        scenes = [cena(
            "Uranus rolls on its side, tilted almost ninety degrees.",
            chosen={"title": "Neptune by Voyager 2 PIA01492",
                    "tags": ["neptune", "netuno"]},
            alternatives=[{"title": "Uranus pale blue planet",
                           "tags": ["uranus", "urano"]}])]
        result = sup.Supervisor().supervise({"scenes": scenes})
        self.assertEqual(scenes[0]["chosen"]["title"],
                         "Uranus pale blue planet")
        self.assertTrue(any(f["kind"] == "imagem_incoerente"
                            for f in result["fixes"]))
        self.assertFalse(result["escalations"])

    def test_urano_sem_alternativa_escala(self):
        scenes = [cena(
            "Uranus rolls on its side, tilted almost ninety degrees.",
            chosen={"title": "Neptune by Voyager 2",
                    "tags": ["neptune"]})]
        result = sup.Supervisor().supervise({"scenes": scenes})
        self.assertEqual(result["verdict"], "precisa_decisao")
        self.assertTrue(any(e["kind"] == "imagem_incoerente"
                            for e in result["escalations"]))
        self.assertIn("opcao", result["escalations"][0])

    def test_melodia_inaudivel_e_loudness(self):
        # Erro real: música ~17 dB abaixo da voz.
        result = sup.Supervisor().supervise({
            "lufs": -15.7, "music_rms_db": -42.0, "voice_rms_db": -25.0,
            "has_audio": True})
        kinds = [i["kind"] for i in result["issues"]]
        self.assertIn("melodia_inaudivel", kinds)
        adj = result["audio_adjustments"]
        self.assertTrue(adj and adj[0]["gain_db"] > 0)

    def test_legenda_dessincronizada_e_estimada(self):
        r1 = sup.Supervisor().supervise({"caption_report": {
            "method": "whisper_word_timestamps", "matched_ratio": 0.52}})
        self.assertTrue(any(e["kind"] == "dessincronizada"
                            for e in r1["escalations"]))
        r2 = sup.Supervisor().supervise({"caption_report": {
            "method": "estimativa_proporcional", "matched_ratio": 0.0,
            "detail": "Whisper indisponível"}})
        self.assertTrue(any(e["kind"] == "sincronia_estimada"
                            for e in r2["escalations"]))
        ok = sup.Supervisor().supervise({"caption_report": {
            "method": "whisper_word_timestamps", "matched_ratio": 0.971}})
        self.assertEqual(ok["score"], 100)

    def test_overlay_sobre_legenda_sobe(self):
        placements = [{"kind": "sticker", "at_seconds": 42,
                       "rect": {"x": 0.7, "y": 0.85, "w": 0.2, "h": 0.12},
                       "bottom_ratio": 0.97}]
        result = sup.Supervisor().supervise({"placements": placements})
        self.assertLessEqual(placements[0]["bottom_ratio"], 0.82)
        self.assertTrue(any(f["kind"] == "overlay_sobre_legenda"
                            for f in result["fixes"]))

    def test_credito_faltando_e_nc(self):
        result = sup.Supervisor().supervise({
            "credits": [{"name": "Foto X", "license": "CC BY-NC 4.0"}],
            "credits_used": [{"name": "Foto X"},
                             {"name": "Cena Fermi 19"}]})
        kinds = [i["kind"] for i in result["open_issues"]]
        self.assertIn("credito_incompleto", kinds)
        self.assertIn("licenca_nc", kinds)
        self.assertEqual(result["verdict"], "precisa_decisao")

    def test_placeholder_cena_vazia_e_repetida(self):
        scenes = [cena("TODO inserir texto aqui depois"),
                  cena(""),
                  cena("Saturn and its rings shine bright tonight.",
                       chosen={"title": "Saturn rings", "path": "/b/s.jpg"}),
                  cena("Saturn again from another angle far away.",
                       chosen={"title": "Saturn rings", "path": "/b/s.jpg"})]
        result = sup.Supervisor().supervise({"scenes": scenes})
        kinds = [i["kind"] for i in result["open_issues"]]
        self.assertIn("placeholder", kinds)
        self.assertIn("cena_vazia", kinds)
        self.assertIn("imagem_repetida", kinds)

    def test_monotonia_e_glitch(self):
        decisions = [{"kind": "dissolve"}] * 4
        fx = [{"preset": "glitch"}] * 3 + [{"preset": "cinema"}] * 3
        issues = sup.check_transitions(decisions, fx)
        kinds = [i["kind"] for i in issues]
        self.assertIn("monotonia", kinds)
        self.assertIn("glitch_demais", kinds)

    def test_arquivo_ausente_e_qc_baixo(self):
        result = sup.Supervisor().supervise({
            "output_path": "/tmp/nao-existe-beyond.mp4",
            "retention_qc": {"overall": 41},
            "briefing": {"coverage": {"have": 1, "want": 10}}})
        kinds = [i["kind"] for i in result["open_issues"]]
        self.assertIn("arquivo_ausente", kinds)
        self.assertIn("qc_baixo", kinds)
        self.assertIn("briefing_incompleto", kinds)


class TestSupervisorMecanica(unittest.TestCase):
    def test_etapa_opcional_nao_e_silenciosa(self):
        s = sup.Supervisor()
        s.note_optional_failure("stickers", RuntimeError("overlay falhou"))
        self.assertEqual(s.issues[0]["kind"], "etapa_opcional_falhou")
        self.assertEqual(s.log[0]["status"], "degradado")

    def test_stage_registra_e_relanca(self):
        s = sup.Supervisor()
        with self.assertRaises(ValueError):
            s.stage("roteiro", lambda: (_ for _ in ()).throw(
                ValueError("boom")))
        self.assertTrue(any(i["kind"] == "excecao_etapa"
                            for i in s.issues))
        self.assertEqual(s.stage("roteiro", lambda: 7), 7)

    def test_limite_de_tentativas_e_desligado(self):
        scenes = [cena("Uranus tilted sideways in deep space today.",
                       chosen={"title": "Neptune", "tags": ["neptune"]},
                       alternatives=[{"title": "Uranus",
                                      "tags": ["uranus"]}])]
        result = sup.Supervisor(
            options={"max_attempts": 0}).supervise({"scenes": scenes})
        self.assertFalse(result["fixes"])
        self.assertTrue(result["escalations"])
        off = sup.Supervisor(options={"enabled": False}).supervise(
            {"scenes": scenes})
        self.assertFalse(off["enabled"])

    def test_relatorio_e_historico_recorrente(self):
        with tempfile.TemporaryDirectory() as td:
            workdir = Path(td)
            s = sup.Supervisor("prod1", workdir=workdir)
            with mock.patch.object(sup, "_history_path",
                                   return_value=workdir / "h.jsonl"):
                result = s.supervise({"caption_report": {
                    "method": "whisper_word_timestamps",
                    "matched_ratio": 0.5}})
                for _ in range(2):
                    sup.record_history(result, workdir / "h.jsonl")
                rules = sup.recurring_rules(workdir / "h.jsonl")
            self.assertTrue((workdir / "supervisor.json").exists())
            md = (workdir / "supervisor.md").read_text(encoding="utf-8")
            self.assertIn("Precisa de decisão", md)
            self.assertTrue(any(r["kind"] == "dessincronizada"
                                for r in rules))
            payload = json.loads(
                (workdir / "supervisor.json").read_text(encoding="utf-8"))
            self.assertEqual(payload["production_id"], "prod1")

    def test_producao_limpa_nota_100(self):
        scenes = [
            cena("Voyager crossed the heliopause into interstellar space.",
                 chosen={"title": "Voyager spacecraft concept",
                         "tags": ["voyager"]}),
            cena("Neptune was found with mathematics before telescopes.",
                 chosen={"title": "Neptune by Voyager 2",
                         "tags": ["neptune"]})]
        result = sup.Supervisor().supervise({
            "scenes": scenes, "target_seconds": 20,
            "caption_report": {"method": "whisper_word_timestamps",
                               "matched_ratio": 0.98},
            "lufs": -15.7, "music_rms_db": -19.5, "voice_rms_db": -25.2,
            "ducking": True, "music_under_voice_rms_db": -32.2,
            "voice_active_rms_db": -23.2,
            "retention_qc": {"overall": 100},
            "briefing": {"coverage": {"have": 10, "want": 10}}})
        self.assertEqual(result["score"], 100)
        self.assertEqual(result["verdict"], "aprovado")

    def test_capabilities_nunca_publica(self):
        caps = sup.capabilities()
        self.assertIn("publicar", caps["never"])
        self.assertIn("ligar GPU", caps["never"])

    # -- calibragem 17 dez 2026 (vídeo do Sol) --
    def test_melodia_pos_ducking_ok_e_cobrindo_pega(self):
        ok = sup.Supervisor().supervise({
            "lufs": -15.5, "music_rms_db": -19.5, "voice_rms_db": -25.2,
            "ducking": True, "music_under_voice_rms_db": -32.2,
            "voice_active_rms_db": -23.2, "has_audio": True})
        assert ok["score"] == 100, ok["open_issues"]
        cobre = sup.Supervisor().supervise({
            "lufs": -15.5, "ducking": True,
            "music_under_voice_rms_db": -24.0,
            "voice_active_rms_db": -23.2, "has_audio": True})
        assert any(i["kind"] == "melodia_cobre_voz"
                   for i in cobre["open_issues"]), cobre
        assert cobre["escalations"]
        sem_medida = sup.Supervisor().supervise({
            "lufs": -15.5, "music_rms_db": -19.5, "voice_rms_db": -25.2,
            "ducking": True, "has_audio": True})
        kinds = {i["kind"] for i in sem_medida["open_issues"]}
        assert kinds == {"melodia_nao_medida_pos_ducking"}, sem_medida

    def test_respiro_de_cena_nao_pune_e_silencio_morto_pune(self):
        respiro = {"ratio": 0.99, "missing": [], "pauses": [
            {"after": "gone", "before": "night", "gap_s": 1.45,
             "at_s": 8.8, "at_scene_boundary": True,
             "kind": "respiro_cena"}]}
        ok = sup.Supervisor().supervise({"speech_report": respiro})
        assert ok["score"] == 100, ok["open_issues"]
        morto = {"ratio": 0.99, "missing": [], "pauses": [
            {"after": "gone", "before": "night", "gap_s": 3.35,
             "at_s": 6.9, "at_scene_boundary": True,
             "kind": "silencio_morto", "severity": "alto"}]}
        r = sup.Supervisor().supervise({"speech_report": morto})
        assert any(i["kind"] == "silencio_morto"
                   and i["severity"] == "alto"
                   for i in r["open_issues"]), r
        meio = {"ratio": 0.99, "missing": [], "pauses": [
            {"after": "gone", "before": "night", "gap_s": 1.45,
             "at_s": 8.8, "at_scene_boundary": False,
             "kind": "pausa_longa", "severity": "medio"}]}
        r = sup.Supervisor().supervise({"speech_report": meio})
        assert any(i["kind"] == "pausa_longa"
                   for i in r["open_issues"]), r


if __name__ == "__main__":
    unittest.main()
