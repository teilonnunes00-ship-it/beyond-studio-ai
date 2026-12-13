"""Catálogo de modelos gratuitos/abertos que se complementam no pipeline.

Cada etapa da produção pode usar um modelo diferente — nenhum modelo sozinho
faz tudo bem. A disponibilidade é REAL: um modelo só aparece como disponível
se o workflow/comando dele estiver configurado nesta máquina. Licenças foram
pesquisadas em 12 dez 2026 (docs/MODELS.md); reconferir antes de uso comercial.
"""
import os
from pathlib import Path
from . import config

# stage: etapa do pipeline · integration: como o Beyond chama o modelo
CATALOG = [
    # ---- roteiro / planejamento ----
    {"id": "qwen3", "stage": "roteiro", "name": "Qwen3-1.7B local (GGUF, CPU)",
     "license": "Apache-2.0", "hardware": "CPU nesta máquina (llama.cpp); 8B+ pede GPU",
     "role": "Roteirista e planejador de cenas em pt-BR",
     "integration": "llm", "env": "LLM_BASE_URL"},
    # ---- keyframe / imagem ----
    {"id": "flux1-schnell", "stage": "keyframe", "name": "FLUX.1-schnell",
     "license": "Apache-2.0", "hardware": "GPU 12 GB+ (quantizado: menos)",
     "role": "Quadro-chave de cada cena com a referência do personagem → alimenta o image-to-video",
     "integration": "comfy_workflow", "env": "COMFYUI_WORKFLOW_FLUX"},
    # ---- vídeo (difusão) ----
    {"id": "wan22", "stage": "video", "name": "Wan 2.2 TI2V-5B / A14B",
     "license": "Apache-2.0", "hardware": "GPU 8–24 GB (5B) · 80 GB oficial (A14B)",
     "role": "Motor principal de vídeo: melhor qualidade com licença limpa",
     "integration": "comfy_workflow", "env": "COMFYUI_WORKFLOW_WAN"},
    {"id": "ltx", "stage": "video", "name": "LTX-2.x",
     "license": "Pesos grátis abaixo de US$ 10 mi/ano de receita",
     "hardware": "GPU 32 GB+ (destilado quantizado: menos)",
     "role": "Alternativa rápida com áudio sincronizado; atenção ao teto de receita",
     "integration": "comfy_workflow", "env": "COMFYUI_WORKFLOW_LTX"},
    {"id": "cogvideox2b", "stage": "video", "name": "CogVideoX-2B",
     "license": "Apache-2.0 (só o 2B; o 5B tem licença própria)",
     "hardware": "GPU modesta (~4–8 GB)",
     "role": "Rascunho barato de cena antes do render final no Wan",
     "integration": "comfy_workflow", "env": "COMFYUI_WORKFLOW_COGVIDEOX"},
    {"id": "skyreels", "stage": "video", "name": "SkyReels-V2",
     "license": "Skywork Community License (conferir PDF completo)",
     "hardware": "GPU 15 GB+ (1.3B) a 51 GB (14B)",
     "role": "Geração longa/autorregressiva para planos contínuos",
     "integration": "comfy_workflow", "env": "COMFYUI_WORKFLOW_SKYREELS"},
    {"id": "hunyuan15", "stage": "video", "name": "HunyuanVideo 1.5",
     "license": "Tencent Community — NÃO vale na UE/Reino Unido/Coreia do Sul",
     "hardware": "GPU 14 GB+ com offload",
     "role": "Alternativa de qualidade onde a licença permite",
     "integration": "comfy_workflow", "env": "COMFYUI_WORKFLOW_HUNYUAN"},
    {"id": "local_preview", "stage": "video", "name": "Previz local do Beyond",
     "license": "Código próprio", "hardware": "CPU (sem GPU)",
     "role": "Storyboard animado para aprovar cena/figurino sem gastar GPU; fallback final",
     "integration": "builtin", "env": ""},
    # ---- voz ----
    {"id": "kokoro", "stage": "voz", "name": "Kokoro-82M",
     "license": "Apache-2.0", "hardware": "CPU",
     "role": "Narração pt-BR padrão, leve e rápida",
     "integration": "command", "env": "TTS_COMMAND"},
    {"id": "chatterbox", "stage": "voz", "name": "Chatterbox (multilíngue)",
     "license": "MIT (saída com marca d'água Perth)",
     "hardware": "GPU 8 GB+",
     "role": "Clonagem de voz do personagem a partir de amostra curta",
     "integration": "command", "env": "TTS_COMMAND_CHATTERBOX"},
    {"id": "qwen3-tts", "stage": "voz", "name": "Qwen3-TTS",
     "license": "Apache-2.0", "hardware": "GPU",
     "role": "Voz expressiva + clonagem, alternativa ao Chatterbox",
     "integration": "command", "env": "TTS_COMMAND_QWEN"},
    # ---- música ----
    {"id": "ace-step", "stage": "musica", "name": "ACE-Step v1 3.5B",
     "license": "Apache-2.0 (código e pesos)",
     "hardware": "GPU (rápido em 4090; CPU é lento)",
     "role": "Trilha sonora original por clima da cena. (MusicGen foi descartado: pesos CC-BY-NC, não-comercial)",
     "integration": "command", "env": "MUSIC_COMMAND_ACE"},
    {"id": "musica-banco", "stage": "musica", "name": "Trilha de banco livre (Openverse/Freesound CC)",
     "license": "Creative Commons por faixa (crédito ao autor)",
     "hardware": "internet", "role": "Trilha pronta por clima da cena, já ligada via MUSIC_COMMAND",
     "integration": "command", "env": "MUSIC_COMMAND"},
    # ---- legenda / transcrição ----
    {"id": "whisper", "stage": "legenda", "name": "Whisper base (CPU int8)",
     "license": "MIT", "hardware": "CPU (small) a GPU (large)",
     "role": "Legendas automáticas sincronizadas e QC de fala",
     "integration": "command", "env": "WHISPER_COMMAND"},
    # ---- bancos gratuitos (prontos, sem chave) ----
    {"id": "openverse", "stage": "banco_imagem", "name": "Openverse (CC comercial+modificação)",
     "license": "Creative Commons por item (crédito ao autor)",
     "hardware": "internet", "role": "Banco de imagens livres p/ fundo de cena e referência",
     "integration": "builtin", "env": ""},
    {"id": "wikimedia", "stage": "banco_video", "name": "Wikimedia Commons",
     "license": "Livre por item (ver página do arquivo)",
     "hardware": "internet", "role": "Banco de vídeos e imagens livres",
     "integration": "builtin", "env": ""},
    {"id": "openverse-audio", "stage": "banco_audio", "name": "Openverse/Freesound (CC)",
     "license": "Creative Commons por item (crédito ao autor)",
     "hardware": "internet", "role": "Banco de músicas/sons livres p/ trilha",
     "integration": "builtin", "env": ""},
    {"id": "pexels-pixabay", "stage": "banco_video", "name": "Pexels + Pixabay",
     "license": "Licença própria de cada banco",
     "hardware": "internet + chave gratuita do usuário",
     "role": "Vídeo/imagem de stock de alta qualidade (defina PEXELS_API_KEY/PIXABAY_API_KEY)",
     "integration": "command", "env": "PEXELS_API_KEY"},
    # ---- aceleração GPU (validar na próxima sessão; nada ligado ainda) ----
    {"id": "lightx2v-lora", "stage": "aceleracao",
     "name": "LoRA LightX2V 4-steps (Wan 2.2 A14B)",
     "license": "Apache-2.0 (lightx2v/Wan2.2-Distill-Loras)",
     "hardware": "GPU; pares high/low-noise do A14B (NÃO serve no TI2V-5B)",
     "role": "Destilação: 20 -> 4 steps no A14B (CFG 1). Exige baixar os dois "
             "experts A14B fp8 (~14,3 GB cada) + LoRAs (~1,2 GB cada); "
             "medir qualidade/tempo na próxima sessão antes de virar padrão",
     "integration": "gpu_setup", "env": ""},
    {"id": "sageattention", "stage": "aceleracao", "name": "SageAttention",
     "license": "Apache-2.0", "hardware": "GPU NVIDIA (pip install sageattention)",
     "role": "Atenção quantizada: ganho esperado de 20-40% no Wan; "
             "instalar no Pod via scripts/setup_pod.sh e medir",
     "integration": "gpu_setup", "env": ""},
    # ---- pós-produção ----
    {"id": "real-esrgan", "stage": "upscale", "name": "Real-ESRGAN",
     "license": "BSD-3-Clause", "hardware": "GPU (CPU funciona, lento)",
     "role": "Upscale do clipe 720p → 1080p/4K no render final",
     "integration": "command", "env": "UPSCALE_COMMAND"},
    {"id": "rife", "stage": "interpolacao", "name": "RIFE (Practical-RIFE)",
     "license": "MIT", "hardware": "GPU modesta",
     "role": "Interpolação de quadros: 16/24 fps → 48/60 fps suave",
     "integration": "command", "env": "INTERPOLATE_COMMAND"},
]

# Ordem de preferência do modo automático de vídeo (qualidade/licença/custo).
VIDEO_FALLBACK_CHAIN = ["comfyui_wan", "comfyui_ltx", "comfyui_cogvideox",
                        "comfyui_skyreels", "comfyui_hunyuan", "local_preview"]

def workflow_path(model):
    env_val = os.getenv(model["env"], "") if model["env"] else ""
    if env_val:
        return Path(env_val)
    if model["id"] == "wan22" and config.COMFYUI_WORKFLOW:
        return Path(config.COMFYUI_WORKFLOW)
    if model["id"] == "flux1-schnell":
        return Path(config.COMFYUI_WORKFLOW_FLUX)
    return config.ROOT / "workflows" / f"{model['id']}_api_workflow.json"

def availability(model):
    """Disponibilidade real nesta máquina — nunca promete o que não está ligado."""
    kind = model["integration"]
    if kind == "builtin":
        return True, "embutido, roda agora"
    if kind == "llm":
        return bool(config.LLM_BASE_URL), \
            f"LLM em {config.LLM_BASE_URL}" if config.LLM_BASE_URL else \
            "defina LLM_BASE_URL (ex.: Ollama local)"
    if kind == "command":
        configured = bool(os.getenv(model["env"], ""))
        return configured, f"{model['env']} configurado" if configured else \
            f"defina {model['env']} com o comando do modelo"
    if kind == "comfy_workflow":
        path = workflow_path(model)
        exists = path.exists()
        return exists, f"workflow em {path.name} (requer ComfyUI/GPU online)" if exists else \
            f"exporte o workflow p/ workflows/{model['id']}_api_workflow.json ou defina {model['env']}"
    if kind == "gpu_setup":
        return False, "aguardando sessão GPU (setup_pod.sh instala/baixa e medimos)"
    return False, "integração desconhecida"

def catalog_with_status():
    out = []
    for m in CATALOG:
        available, detail = availability(m)
        out.append({**m, "available": available, "detail": detail})
    return out
