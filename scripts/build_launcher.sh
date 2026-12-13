#!/usr/bin/env bash
# Monta o launcher estático para publicar (GitHub Pages/Cloudflare Pages):
# gera launcher/beyond-studio-ai.zip (pacote da "versão forte" que o Pod
# baixa na 1ª instalação) a partir do código atual, SEM .env/chaves,
# sem data/, sem modelos e sem o próprio zip.
# Uso: bash scripts/build_launcher.sh   (saída: pasta launcher/)
set -eu
cd "$(dirname "$0")/.."
python3 - <<'PY'
import zipfile
from pathlib import Path

root = Path(".")
out = root / "launcher" / "beyond-studio-ai.zip"
skip_dirs = {".git", ".venv", "data", "models", "__pycache__",
             "node_modules", "build"}
skip_files = {".env", "beyond-studio-ai.zip", "debug.keystore"}
count = 0
with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
    for p in sorted(root.rglob("*")):
        if not p.is_file():
            continue
        parts = set(p.parts)
        if parts & skip_dirs or p.name in skip_files:
            continue
        if p.suffix in (".pyc", ".apk", ".mp4"):
            continue
        if p == out:
            continue
        z.write(p, p.as_posix())
        count += 1
print(f"{out}: {count} arquivos, {out.stat().st_size/1e6:.2f} MB")
PY
echo "Pronto: publique a pasta launcher/ (index.html + beyond-studio-ai.zip)."
