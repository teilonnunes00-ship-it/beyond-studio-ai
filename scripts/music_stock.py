"""Trilha a partir do banco de áudio livre (Openverse/Freesound, CC comercial).
Uso: music_stock.py <mood> <duration_seconds> <out_wav>
Baixa uma faixa do clima pedido, corta/loopa para a duração e baixa o volume.
A atribuição (autor/licença) é impressa para registro na produção.
"""
import subprocess, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend.app import stock  # noqa: E402

def main():
    mood, duration, out = sys.argv[1], float(sys.argv[2]), sys.argv[3]
    query = stock.MOOD_QUERIES.get(mood, "cinematic ambient piano")
    found = stock.search("audio", query, limit=8)["results"]
    last_error = None
    for item in found:
        try:
            src = stock.download_cached(item["url"], ".mp3")
            subprocess.run(
                ["ffmpeg", "-y", "-v", "error", "-stream_loop", "-1", "-i", str(src),
                 "-t", str(duration), "-af",
                 f"volume=0.16,afade=t=in:st=0:d=0.8,afade=t=out:st={max(0, duration-0.8)}:d=0.8",
                 "-ar", "44100", out], check=True)
            print(f"musica: {item['title']} | {item['creator']} | {item['license']} | {item['page']}")
            return
        except Exception as e:
            last_error = e
            continue
    raise SystemExit(f"nenhuma faixa utilizável para '{query}': {last_error}")

if __name__ == "__main__":
    main()
