#!/usr/bin/env bash
# Sobe o roteirista Qwen3-1.7B local (CPU) em http://127.0.0.1:8081/v1
cd "$(dirname "$0")/.."
exec .venv/bin/python -m llama_cpp.server \
  --model models/qwen3-1.7b-q8_0.gguf --host 127.0.0.1 --port 8081 \
  --n_ctx 4096 --n_threads 4
