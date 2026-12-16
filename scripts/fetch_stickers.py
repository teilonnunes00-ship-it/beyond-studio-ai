"""Baixa o conjunto curado de stickers e gera o registro de licenças.

Fontes oficiais (licenças verificadas em 15 dez 2026):
- Noto Emoji Animation (Google), animados CC BY 4.0:
  https://googlefonts.github.io/noto-emoji-animation/
  GIF: https://fonts.gstatic.com/s/e/notoemoji/latest/<cp>/512.gif
- Twemoji (Twitter, Inc. e contribuidores), arte CC BY 4.0:
  https://github.com/jdecked/twemoji (LICENSE-GRAPHICS)
  SVG: https://raw.githubusercontent.com/jdecked/twemoji/main/assets/svg/<cp>.svg

OpenMoji (CC BY-SA) e AnimatEmojis (licença não clara) ficam fora.
Uso: .venv/bin/python scripts/fetch_stickers.py
"""
import hashlib, json, sys, urllib.request
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.app import stickers  # noqa: E402

NOTO_URL = "https://fonts.gstatic.com/s/e/notoemoji/latest/{cp}/512.gif"
TWEMOJI_URL = ("https://raw.githubusercontent.com/jdecked/twemoji/main/"
               "assets/svg/{cp}.svg")


def download(url, dest):
    req = urllib.request.Request(url, headers={"User-Agent": "beyond-studio-ai"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        data = resp.read()
    if len(data) < 200:
        raise RuntimeError(f"arquivo suspeito ({len(data)} bytes): {url}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(data)
    return data


def main():
    files, failures = [], []
    for item in stickers.catalog():
        jobs = [("twemoji", TWEMOJI_URL.format(cp=item["codepoint"]),
                 stickers.asset_path(item, False))]
        if item["animated"]:
            jobs.append(("noto", NOTO_URL.format(cp=item["codepoint"]),
                         stickers.asset_path(item, True)))
        for source, url, dest in jobs:
            try:
                data = download(url, dest)
            except Exception as exc:  # noqa: BLE001 - relata e segue
                failures.append(f"{item['id']} ({source}): {exc}")
                continue
            info = stickers.SOURCES[source]
            files.append({
                "sticker": item["id"], "codepoint": item["codepoint"],
                "file": str(dest.relative_to(stickers.ASSETS_DIR)),
                "source": source, "author": info["author"],
                "license": info["license"],
                "license_url": info["license_url"],
                "origin_url": url, "source_url": info["source_url"],
                "attribution": info["attribution"],
                "sha256": hashlib.sha256(data).hexdigest(),
                "bytes": len(data),
            })
            print(f"ok {dest.relative_to(stickers.ASSETS_DIR)} "
                  f"({len(data)} bytes)")
    registry = {
        "verified_on": date.today().isoformat(),
        "note": "Licenças verificadas nas fontes oficiais antes do "
                "download. CC BY 4.0 exige atribuição (automática nos "
                "créditos da produção). OpenMoji (CC BY-SA 4.0) e "
                "AnimatEmojis (licença não clara) ficaram fora.",
        "sources": stickers.SOURCES,
        "excluded": {
            "openmoji": "CC BY-SA 4.0 (openmoji.org/faq) — share-alike",
            "animatemojis": "licença não clara item a item",
        },
        "files": sorted(files, key=lambda f: f["file"]),
    }
    stickers.REGISTRY_PATH.write_text(
        json.dumps(registry, ensure_ascii=False, indent=2),
        encoding="utf-8")
    print(f"registro: {stickers.REGISTRY_PATH} "
          f"({len(files)} arquivos)")
    if failures:
        print("FALHAS:")
        for failure in failures:
            print(" -", failure)
        raise SystemExit(1)


if __name__ == "__main__":
    main()
