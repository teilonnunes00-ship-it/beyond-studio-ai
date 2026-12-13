"""Presets de geração GPU + estimador de custo.

Medido no Pod RTX 4090 em 12 dez 2026: o nó WanImageToVideo + VAE do
Wan 2.2 devolve o DOBRO do tamanho pedido (entrada 576x1024 -> saída
1152x2048). Por isso os tamanhos abaixo são de ENTRADA (metade da saída).
Configuração validada ("profissional"): 576x1024, 65 frames, 16 steps,
fp8 = ~254 s/cena consistentes. Os tempos dos outros presets são
ESTIMATIVAS por escala (área x frames x steps + overhead), não medições.
"""

# Tamanhos de entrada por preset/aspecto (saída = 2x em cada eixo).
PRESETS = {
    "rascunho": {
        "label": "Rascunho (rápido)",
        "frames": 49, "steps": 8, "cfg": 5.0,
        "sampler": "uni_pc", "scheduler": "simple",
        "input_sizes": {"16:9": (448, 256), "9:16": (352, 640), "1:1": (384, 384)},
        "seconds_per_scene": 75, "measured": False,
        "keyframe": False,
        "detail": "Validar cena/figurino barato antes do render final. "
                  "Tempo estimado por escala, não medido.",
    },
    "profissional": {
        "label": "Profissional (validado 12 dez 2026)",
        "frames": 65, "steps": 16, "cfg": 5.0,
        "sampler": "uni_pc", "scheduler": "simple",
        "input_sizes": {"16:9": (1024, 576), "9:16": (576, 1024), "1:1": (768, 768)},
        "seconds_per_scene": 254, "measured": True,
        "keyframe": True,
        "detail": "Configuração medida na RTX 4090: ~254 s/cena, saída 1152x2048 "
                  "no vertical (reduzida p/ 720x1280 na edição).",
    },
    "cinema": {
        "label": "Cinema (máxima qualidade)",
        "frames": 81, "steps": 20, "cfg": 5.0,
        "sampler": "uni_pc", "scheduler": "simple",
        "input_sizes": {"16:9": (1280, 704), "9:16": (704, 1280), "1:1": (960, 960)},
        "seconds_per_scene": 600, "measured": False,
        "keyframe": True,
        "detail": "Cenas-herói (abertura/cliffhanger). Tempo estimado por escala "
                  "(~2,4x o profissional), não medido; validar na próxima sessão GPU.",
    },
}
DEFAULT_PRESET = "profissional"

# Preços RunPod pesquisados em 12 dez 2026 (US$/h). Variam por
# disponibilidade; o estimador deixa isso explícito.
GPU_PRICES = {
    "l40_community": {"label": "L40 Community (padrão)", "usd_per_hour": 0.69},
    "rtx4090_community": {"label": "RTX 4090 Community", "usd_per_hour": 0.34},
    "rtx4090_secure": {"label": "RTX 4090 Secure", "usd_per_hour": 0.89},
    "rtxpro6000_community": {"label": "RTX PRO 6000 96GB Community", "usd_per_hour": 1.69},
    "b300": {"label": "B300", "usd_per_hour": 9.30},
}
DEFAULT_GPU = "l40_community"
DISK_USD_PER_HOUR = 0.021  # disco de 150 GB medido no Pod de 12 dez 2026
SCENE_SECONDS = 6  # cenas de ~6 s (mesma conta do roteirista)


def get_preset(name):
    return PRESETS.get(name or DEFAULT_PRESET, PRESETS[DEFAULT_PRESET])


def scene_count(duration_seconds):
    return max(1, round(duration_seconds / SCENE_SECONDS))


def estimate_cost(scenes, preset=DEFAULT_PRESET, gpu=DEFAULT_GPU, workers=1):
    """Estimativa (não é orçamento): cenas x tempo/cena x preço/hora.

    workers>1 divide o tempo de parede, mas cada worker cobra sua hora —
    o custo total de GPU fica ~igual (soma das horas de todas as placas).
    """
    p = get_preset(preset)
    g = GPU_PRICES.get(gpu, GPU_PRICES[DEFAULT_GPU])
    workers = max(1, int(workers))
    gpu_seconds = scenes * p["seconds_per_scene"]
    wall_seconds = gpu_seconds / workers
    hourly = g["usd_per_hour"] + DISK_USD_PER_HOUR
    cost = gpu_seconds / 3600 * hourly
    return {
        "scenes": scenes, "preset": preset if preset in PRESETS else DEFAULT_PRESET,
        "gpu": gpu if gpu in GPU_PRICES else DEFAULT_GPU, "gpu_label": g["label"],
        "workers": workers, "seconds_per_scene": p["seconds_per_scene"],
        "measured": p["measured"],
        "gpu_hours": round(gpu_seconds / 3600, 3),
        "wall_minutes": round(wall_seconds / 60, 1),
        "usd_per_hour": hourly, "estimated_usd": round(cost, 2),
        "note": "Estimativa: preços RunPod de 12 dez 2026 variam por "
                "disponibilidade; tempo/cena do preset "
                + ("medido na RTX 4090." if p["measured"]
                   else "estimado por escala, não medido."),
    }
