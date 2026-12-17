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

    # -- calibragem 17 dez 2026: respiro de cena x silêncio morto --
    def test_respiro_de_virada_de_cena_nao_e_falha(self):
        # narração termina 8,8s, cena vira aos 10s, próxima fala 10,25s
        heard = [("gone", 8.4, 8.8), ("night", 10.25, 10.6)]
        r = audio_agent.check_speech("gone night", heard,
                                     scene_seconds=10.0)
        assert not r["issues"], r
        assert r["breaths"] and r["breaths"][0]["kind"] == "respiro_cena"
        assert not r["pauses"]

    def test_silencio_morto_na_virada_e_pego(self):
        heard = [("gone", 6.5, 6.9), ("night", 10.25, 10.6)]  # 3,35s
        r = audio_agent.check_speech("gone night", heard,
                                     scene_seconds=10.0)
        kinds = {(i["kind"], i["severity"]) for i in r["issues"]}
        assert ("silencio_morto", "alto") in kinds, r

    def test_respiro_longo_mas_nao_morto_e_aviso_medio(self):
        heard = [("gone", 7.8, 8.1), ("night", 10.4, 10.7)]  # 2,3s
        r = audio_agent.check_speech("gone night", heard,
                                     scene_boundaries=[10.0])
        kinds = {(i["kind"], i["severity"]) for i in r["issues"]}
        assert ("respiro_longo", "medio") in kinds, r

    def test_pausa_no_meio_da_fala_continua_pega(self):
        # mesmo gap de 1,45s, mas sem virada de cena no meio
        heard = [("gone", 8.4, 8.8), ("night", 10.25, 10.6)]
        r = audio_agent.check_speech("gone night", heard)
        assert any(i["kind"] == "pausa_longa" for i in r["issues"]), r
        heard = [("gone", 1.0, 1.4), ("night", 4.8, 5.1)]  # 3,4s meio
        r = audio_agent.check_speech("gone night", heard,
                                     scene_seconds=10.0)
        assert any(i["kind"] == "silencio_morto"
                   and i["severity"] == "alto" for i in r["issues"]), r

    # -- calibragem 17 dez 2026: melodia pós-ducking --
    def test_melodia_pos_ducking_ok_mesmo_com_cama_bruta_alta(self):
        # números reais do vídeo do Sol: cama bruta -19,5 x voz -25,2
        # condenava; pós-ducking -32,2 x voz ativa -23,2 = gap 9,1 ok
        issues = audio_agent.check_music(
            music_rms_db=-19.5, voice_rms_db=-25.2, ducking=True,
            music_under_voice_rms_db=-32.2, voice_active_rms_db=-23.2)
        assert not issues, issues
        # idem via ganho conhecido: cama normalizada -18 + (-15) = -33
        issues = audio_agent.check_music(
            music_rms_db=-19.5, voice_rms_db=-25.2, ducking=True,
            bed_rms_db=-18.0, ducking_gain_db=-15.0,
            voice_active_rms_db=-23.2)
        assert not issues, issues

    def test_melodia_cobrindo_pos_ducking_continua_erro(self):
        issues = audio_agent.check_music(
            ducking=True, music_under_voice_rms_db=-24.0,
            voice_active_rms_db=-23.2)  # gap 0,8 dB: cobre mesmo
        assert any(i["kind"] == "melodia_cobre_voz"
                   and i["severity"] == "alto" for i in issues), issues
        # sem ducking, cama alta é nível real: também cobre
        issues = audio_agent.check_music(
            music_rms_db=-19.5, voice_rms_db=-25.2, ducking=False)
        kinds = {i["kind"] for i in issues}
        assert "melodia_cobre_voz" in kinds and "sem_ducking" in kinds

    def test_melodia_inaudivel_pos_ducking_continua_erro(self):
        issues = audio_agent.check_music(
            ducking=True, music_under_voice_rms_db=-40.0,
            voice_active_rms_db=-23.2)  # gap 16,8 dB: some
        assert any(i["kind"] == "melodia_inaudivel"
                   and i["severity"] == "critico" for i in issues), issues

    def test_ducking_sem_medicao_nao_condena_nem_absolve(self):
        issues = audio_agent.check_music(
            music_rms_db=-19.5, voice_rms_db=-25.2, ducking=True)
        kinds = {i["kind"] for i in issues}
        assert kinds == {"melodia_nao_medida_pos_ducking"}, issues

    def test_measure_under_voice_mede_nas_janelas_de_fala(self):
        sr = 8000
        t = np.arange(sr * 4) / sr
        voice = np.concatenate([
            0.2 * np.sin(2 * np.pi * 140 * t[:sr * 2]),
            np.zeros(sr * 2)]).astype(np.float32)
        music = (0.02 * np.sin(2 * np.pi * 220 * t)).astype(np.float32)
        m = audio_agent.measure_under_voice(voice, music, sr)
        assert m["gap_db"] is not None and 15 < m["gap_db"] < 25, m
        assert m["speech_fraction"] < 0.6, m


    def test_fronteira_com_tolerancia_do_whisper(self):
        # silêncio cruza a cena aos 10s, mas o Whisper carimba a
        # palavra seguinte aos 9,95s: continua respiro de cena
        heard = [("gone", 8.0, 8.4), ("night", 9.95, 10.3)]
        r = audio_agent.check_speech("gone night", heard,
                                     scene_seconds=10.0)
        assert not r["issues"], r
        assert r["breaths"], r

    def test_pausa_de_frase_natural_nao_e_picotada(self):
        # 1,1s entre palavras no Whisper ~0,55s acústica: frase normal
        heard = [("gone", 3.1, 3.5), ("night", 4.6, 5.0)]
        r = audio_agent.check_speech("gone night", heard,
                                     scene_seconds=10.0)
        assert not r["issues"], r
        # 1,5s no meio continua pegando
        heard = [("gone", 3.1, 3.5), ("night", 5.0, 5.4)]
        r = audio_agent.check_speech("gone night", heard,
                                     scene_seconds=10.0)
        assert any(i["kind"] == "pausa_longa" for i in r["issues"]), r


if __name__ == "__main__":
    unittest.main()
