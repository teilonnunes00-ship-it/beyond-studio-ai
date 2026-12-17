"""Preset de voz emocional limpa: limpeza mensurável + emoção por clima.

Decisão de 17 dez 2026: v2 aprovada virou padrão (masculino emocional
p/ ciência, feminina af_heart p/ mistério/emoção); Kokoro original só
com pedido explícito.
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

from backend.app import supervisor, voice

SR = 24000


def _speech_like(seconds=4.0, noise_db=-40.0, seed=3):
    rng = np.random.default_rng(seed)
    t = np.arange(int(SR * seconds)) / SR
    env = (np.sin(2 * np.pi * 0.7 * t) > -0.2).astype(np.float32)
    env = np.convolve(env, np.ones(240) / 240, mode="same")
    tone = 0.35 * np.sin(2 * np.pi * 140 * t) + 0.15 * np.sin(2 * np.pi * 420 * t)
    noise = rng.standard_normal(len(t)).astype(np.float32)
    noise *= 10 ** (noise_db / 20.0)
    return (tone * env + noise).astype(np.float32)



class TestVoice(unittest.TestCase):
    def test_denoise_reduz_piso_e_sobe_snr(self):
        x = _speech_like(noise_db=-38)
        y, report = voice.apply_preset(x, SR, text="One light-day. Why?",
                                       mood="misterioso")
        assert report["noise_reduction_db"] > 3
        assert report["snr_gain_db"] > 3
        assert report["after"]["peak_db"] <= -0.1


    def test_emocao_por_clima_muda_ritmo_e_pausas(self):
        x = _speech_like(seconds=6.0, noise_db=-60)
        text = "The signal vanished. Nobody answered. Where is everybody?"
        slow, _ = voice.apply_preset(x, SR, text=text, mood="terror_suspense")
        fast, _ = voice.apply_preset(x, SR, text=text, mood="acao")
        assert len(slow) > len(fast)  # suspense: mais lento + pausas longas


    def test_mood_legado_e_desconhecido(self):
        assert voice.normalize_mood("tenso") == "misterioso"
        assert voice.normalize_mood("descoberta") == "epico_espacial"
        assert voice.normalize_mood("???") == "documentario_neutro"
        assert voice.is_preset("emocional_limpa")
        assert not voice.is_preset("")


    def test_supervisor_valida_voz(self):
        noisy = {"after": {"noise_floor_db": -30.0, "snr_db": 15.0}}
        kinds = {i["kind"] for i in supervisor.check_voice(noisy)}
        assert kinds == {"voz_ruidosa", "voz_snr_baixo"}
        clean = {"after": {"noise_floor_db": -58.0, "snr_db": 38.0}}
        assert supervisor.check_voice(clean) == []
        sup = supervisor.Supervisor()
        result = sup.supervise({"voice_report": noisy})
        assert any(i["kind"] == "voz_ruidosa" for i in result["issues"])


    def test_texto_normalizado_para_tts(self):
        t = voice.normalize_text_for_tts(
            "Voyager 1 took 49 years to travel one light-day — "
            "26 billion kilometers. The nearest star is about 1,500 "
            "times farther, and dust hits like TNT.")
        assert "forty-nine" in t
        assert "twenty-six" in t
        assert "fifteen hundred" in t
        assert "tee en tee" in t
        assert "—" not in t

    def test_corte_de_frase_so_em_silencio(self):
        # fala contínua sem silêncio: nenhum corte dentro da palavra
        from backend.app import voice_humanize as vh
        t = np.arange(SR * 6) / SR
        x = (0.3 * np.sin(2 * np.pi * 140 * t)).astype(np.float32)
        bounds = vh._phrase_bounds_audio(
            x, SR, "First sentence here. Second sentence follows. "
                   "Third one ends it.")
        assert len(bounds) == 1  # fundiu tudo: sem corte inseguro
        # com silêncio real entre frases, corta dentro dele
        seg = (0.3 * np.sin(2 * np.pi * 140 * t[:SR * 2])).astype(np.float32)
        gap = np.zeros(int(SR * 0.5), dtype=np.float32)
        y = np.concatenate([seg, gap, seg, gap, seg])
        bounds = vh._phrase_bounds_audio(
            y, SR, "First sentence here. Second sentence follows. "
                   "Third one ends it.")
        assert len(bounds) == 3
        for start, end, _phrase in bounds[:-1]:
            assert abs(y[end - 1]) < 0.05  # fronteira em silêncio

    def test_voz_limpa_nao_e_denoisada_nem_piora(self):
        x = _speech_like(seconds=4.0, noise_db=-70)
        y, report = voice.apply_preset(
            x, SR, text="One light-day. Why?", mood="epico_espacial")
        assert report["denoised"] is False
        # tolerância: encurtar pausas muda o percentil do piso
        assert report["after"]["snr_db"] >= report["before"]["snr_db"] - 4

    def test_pausas_longas_encurtadas(self):
        t = np.arange(SR) / SR
        seg = (0.3 * np.sin(2 * np.pi * 140 * t)).astype(np.float32)
        x = np.concatenate([seg, np.zeros(SR, dtype=np.float32), seg])
        y = voice.trim_long_pauses(x, SR, max_pause_s=0.5)
        assert len(y) < len(x) - SR * 0.3
        assert len(y) > len(x) - SR * 0.7  # respiro mantido

    def test_padrao_e_preset_v2_aprovado(self):
        from backend.app import config
        # padrão aprovado em 17 dez 2026 (sem env de produção pedindo
        # outra coisa); original só com pedido explícito
        assert voice.resolve_preset(None) == "emocional_limpa"
        assert voice.resolve_preset("") == "emocional_limpa"
        assert voice.resolve_preset("emocional_limpa_v2") == "emocional_limpa"
        assert voice.resolve_preset("original") == "original"
        assert voice.is_original("kokoro_original")
        assert config.VOICE_PRESET in ("emocional_limpa", "original")
        caps = voice.capabilities()
        assert "v2" in caps["default"] and "17 dez 2026" in caps["default"]
        assert caps["preset_version"] == "v2"

    def test_narrador_por_clima_e_pedido_explicito(self):
        ciencia = voice.choose_narrator(mood="epico_espacial")
        assert ciencia["narrator"] == "masculino"
        assert ciencia["kokoro_voice"] == "am_michael"
        assert ciencia["scene_voice"] == "en_us_michael"
        misterio = voice.choose_narrator(mood="misterioso")
        assert misterio["narrator"] == "feminino"
        assert misterio["kokoro_voice"] == "af_heart"
        emocao = voice.choose_narrator(mood="triste_emocional",
                                       language="pt")
        assert emocao["kokoro_voice"] == "pf_dora"
        # pedido explícito vence o clima
        forcado = voice.choose_narrator(mood="misterioso",
                                        requested="masculino")
        assert forcado["narrator"] == "masculino"
        assert voice.normalize_narrator("") == "auto"
        assert voice.normalize_narrator("af_heart") == "feminino"


class TestEnginesVoiceDefault(unittest.TestCase):
    """Pipeline de voz: padrão v2, original explícito intacto."""

    def _fake_tts(self, tmp):
        script = Path(tmp) / "fake_tts.py"
        script.write_text(
            "import sys\n"
            "from pathlib import Path\n"
            "sys.path.insert(0, %r)\n"
            "import numpy as np\n"
            "from backend.app.voice_humanize import write_wav\n"
            "text_file, out_file, voice = sys.argv[1], sys.argv[2], sys.argv[3]\n"
            "Path(out_file + '.voice').write_text(voice)\n"
            "t = np.arange(24000 * 3) / 24000\n"
            "x = (0.3 * np.sin(2 * np.pi * 140 * t)).astype('float32')\n"
            "write_wav(out_file, x, 24000)\n"
            % str(Path(__file__).resolve().parents[1]),
            encoding="utf-8")
        return f"{sys.executable} {script} {{text_file}} {{out_file}} {{voice}} {{duration}}"

    def _run(self, scene, preset_env="emocional_limpa",
             narrator_env="auto"):
        from backend.app import config, engines
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        out = Path(tmp.name) / "scene_000.wav"
        with patch.object(config, "TTS_COMMAND", self._fake_tts(tmp.name)), \
             patch.object(config, "VOICE_PRESET", preset_env), \
             patch.object(config, "VOICE_NARRATOR", narrator_env), \
             patch.object(config, "VOICE_HUMANIZE", 0.0):
            narration = engines._tts_voice(scene, 3.0, out)
        assert narration is not None and narration.exists()
        report = json.loads(
            (Path(tmp.name) / "scene_000_voice_report.json")
            .read_text(encoding="utf-8"))
        used_voice = Path(str(narration) + ".voice").read_text()
        return narration, report, used_voice

    def test_ciencia_masculino_emocional_por_padrao(self):
        _n, report, used = self._run(
            {"narration": "Jupiter is the largest planet.",
             "voice": "en_us_michael", "music_mood": "epico_espacial"})
        assert used == "en_us_michael"
        assert report["preset"] == "emocional_limpa"
        assert report["preset_version"] == "v2"
        assert report["narrator"]["narrator"] == "masculino"
        assert report["after"]["snr_db"] is not None  # supervisor valida

    def test_misterio_feminina_af_heart_por_padrao(self):
        _n, report, used = self._run(
            {"narration": "The signal vanished. Nobody answered.",
             "voice": "en_us_michael", "music_mood": "misterioso"})
        assert used == "af_heart"
        assert report["narrator"]["narrator"] == "feminino"

    def test_original_explicito_sem_processamento(self):
        from backend.app.voice_humanize import read_wav
        narration, report, used = self._run(
            {"narration": "Jupiter is the largest planet.",
             "voice": "en_us_michael", "music_mood": "misterioso",
             "voice_preset": "original", "narrator": "masculino"})
        assert used == "en_us_michael"
        assert report["preset"] == "original"
        assert report["noise_reduction_db"] == 0.0
        data, sr = read_wav(narration)
        assert len(data) == 24000 * 3  # amostras intactas, sem preset


if __name__ == "__main__":
    unittest.main()
