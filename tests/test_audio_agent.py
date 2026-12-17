"""Agente de Áudio: fala × roteiro, melodia, mix, orquestração visual."""
import unittest

import numpy as np

from backend.app import audio_agent, supervisor

SCRIPT = ("Voyager 1 took 49 years to travel one light-day. "
          "Because four walls stand in the way: distance, fuel, "
          "energy, and dust that hits like TNT.")


def _heard(words, start=0.0, step=0.35):
    return [(w, start + i * step, start + i * step + 0.3)
            for i, w in enumerate(words)]


class TestAudioAgent(unittest.TestCase):
    def test_fala_correta_passa(self):
        heard = _heard("voyager one took forty-nine years to travel one "
                       "light day because four walls stand in the way "
                       "distance fuel energy and dust that hits like "
                       "tee en tee".split())
        r = audio_agent.check_speech(SCRIPT, heard)
        assert r["ratio"] >= 0.88, r
        assert not [i for i in r["issues"]
                    if i["kind"] == "fala_divergente"]

    def test_fala_trocada_plantada_e_pega_e_escala(self):
        heard = _heard("voyager one took ninety years to travel one "
                       "light day because three doors stand in the way "
                       "silence water fire and snow that falls like "
                       "rain".split())
        agent = audio_agent.AudioAgent()
        r = agent.verify_speech(SCRIPT, heard)  # sem regenerar: escala
        assert r["ratio"] < 0.88
        assert r["escalate"]
        kinds = {i["kind"] for i in r["issues"]}
        assert "fala_divergente" in kinds
        assert r["missing"]  # palavras comidas/trocadas nomeadas

    def test_correcao_segura_regenera_com_texto_normalizado(self):
        bad = _heard("voyager one took ninety years".split())
        good = _heard("voyager one took forty-nine years to travel one "
                      "light day because four walls stand in the way "
                      "distance fuel energy and dust that hits like "
                      "tee en tee".split())
        seen = {}

        def regenerate(text, attempt):
            seen["text"] = text
            return good

        agent = audio_agent.AudioAgent()
        r = agent.verify_speech(SCRIPT, bad, regenerate=regenerate)
        assert r["attempts"] == 1
        assert not r["escalate"]
        assert "forty-nine" in seen["text"]
        assert "tee en tee" in seen["text"]

    def test_pausa_longa_no_meio_da_fala(self):
        heard = [("distance", 0.0, 0.4), ("fuel", 2.2, 2.6)]
        r = audio_agent.check_speech("distance fuel", heard)
        assert any(i["kind"] == "pausa_longa" for i in r["issues"])
        assert r["pauses"][0]["gap_s"] > 0.9

    def test_musica_clima_errado_e_melodia_baixa(self):
        issues = audio_agent.check_music(
            scene_mood="terror_suspense", music_mood="alegre",
            music_rms_db=-40.0, voice_rms_db=-20.0, ducking=False)
        kinds = {i["kind"] for i in issues}
        assert "musica_clima_errado" in kinds
        assert "melodia_inaudivel" in kinds
        assert "sem_ducking" in kinds

    def test_mix_e_corte_brusco(self):
        kinds = {i["kind"] for i in audio_agent.check_mix(
            lufs=-24.0, true_peak_db=-0.2)}
        assert kinds == {"loudness_fora_da_faixa", "true_peak_alto"}
        kinds = {i["kind"] for i in
                 audio_agent.check_scene_transitions([-20, -21, -34])}
        assert "corte_brusco_audio" in kinds

    def test_orquestracao_com_visual(self):
        scenes = [
            {"narration": "Chapter one: the signal.",
             "music_mood": "misterioso", "visual_event": "capitulo"},
            {"narration": "It travelled 26 billion kilometers.",
             "music_mood": "epico_espacial"},
            {"narration": "A new era begins on Europa.",
             "music_mood": "calmo_natureza",
             "visual_event": "troca_planeta"},
        ]
        orch = audio_agent.orchestrate(scenes)
        plan = orch["plan"]
        assert plan[0]["music_action"] == "subir_intensidade"
        assert plan[0]["pause_before_s"] > 0
        assert plan[1]["visual_event"] == "numero_forte"
        assert plan[1]["music_action"] == "duck_extra"
        assert plan[2]["music_action"] == "transicao_suave"
        assert all(p["ducking"] for p in plan)

    def test_dessincronia_clima_audio_imagem(self):
        scenes = [{"narration": "Something waits in the dark.",
                   "mood": "terror_suspense", "music_mood": "alegre"}]
        orch = audio_agent.orchestrate(scenes)
        assert any(i["kind"] == "musica_clima_errado"
                   for i in orch["issues"])

    def test_narracao_ruidosa_e_silencio_demais(self):
        sr = 24000
        rng = np.random.default_rng(1)
        noisy = (rng.standard_normal(sr * 4) * 0.05).astype(np.float32)
        r = audio_agent.check_narration_audio(noisy, sr)
        assert any(i["kind"] in ("voz_ruidosa", "voz_snr_baixo")
                   for i in r["issues"])
        t = np.arange(sr) / sr
        choppy = np.concatenate([
            (0.3 * np.sin(2 * np.pi * 140 * t)).astype(np.float32),
            np.zeros(sr * 3, dtype=np.float32)])
        r = audio_agent.check_narration_audio(choppy, sr)
        assert any(i["kind"] == "silencio_demais" for i in r["issues"])

    def test_supervisor_fiscaliza_agente_de_audio(self):
        report = audio_agent.AudioAgent().verify_production(
            scenes=[{"narration": "Dark.", "mood": "terror_suspense",
                     "music_mood": "alegre"}],
            speech={"script": SCRIPT,
                    "heard_words": _heard("completely different "
                                          "words here".split())})
        assert report["verdict"] == "precisa_decisao"
        sup = supervisor.Supervisor()
        result = sup.supervise({"audio_agent_report": report,
                                "speech_report": report["details"]["speech"]})
        kinds = {i["kind"] for i in result["issues"]}
        assert "musica_clima_errado" in kinds
        assert "fala_divergente" in kinds
        assert result["escalations"]


if __name__ == "__main__":
    unittest.main()
