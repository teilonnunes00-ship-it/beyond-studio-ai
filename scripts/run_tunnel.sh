#!/usr/bin/env bash
# Sobe o backend + túnel público temporário para o app Android testar.
#
# Por que não cloudflared: a saída desta VM passa por um proxy que só
# permite CONNECT na porta 443 com TLS (cloudflared precisa da API
# trycloudflare + edge na 7844; localtunnel/bore/SSH usam TCP cru).
# O hostc (gratuito, sem conta, WebSocket sobre HTTPS) funciona, mas o
# cliente Node não usa o proxy: rodamos ele num namespace com
# /etc/hosts apontando hostc.dev para um shim local que abre o CONNECT
# autenticado no proxy de egress. A URL é TEMPORÁRIA: muda a cada
# reinício do túnel e morre quando o processo/VM parar.
# Modo túnel fecha o cadastro e exige login nas consultas.
set -uo pipefail
# npx mora fora do PATH padrão (systemd/boot): garante o caminho
export PATH="/opt/hatch/bin:/opt/hatch-image/bin:$PATH"
cd "$(dirname "$0")/.."
ROOT="$PWD"
PORT="${BEYOND_PORT:-8765}"
mkdir -p data/logs data/bin

# --- backend (controlador) ---
if ! curl -fsS "http://127.0.0.1:$PORT/api/health" >/dev/null 2>&1; then
  BEYOND_PUBLIC_TUNNEL=1 setsid nohup .venv/bin/uvicorn backend.app.main:app \
    --host 127.0.0.1 --port "$PORT" > data/logs/backend-tunnel.log 2>&1 < /dev/null &
  echo $! > data/logs/backend.pid
  for i in $(seq 1 30); do
    curl -fsS "http://127.0.0.1:$PORT/api/health" >/dev/null 2>&1 && break
    sleep 1
  done
fi
curl -fsS "http://127.0.0.1:$PORT/api/health" >/dev/null || {
  echo "Backend não subiu; veja data/logs/backend-tunnel.log" >&2; exit 1; }
echo "Backend OK em http://127.0.0.1:$PORT"

# --- shim CONNECT (hostc.dev:443 via proxy) ---
if ! (exec 3<>/dev/tcp/127.0.0.1/443) 2>/dev/null; then
  setsid nohup python3 scripts/connect_shim.py hostc.dev 443 \
    > data/logs/shim-hostc.log 2>&1 < /dev/null &
  echo $! > data/logs/shim.pid
  sleep 1
fi

# --- supervisor do túnel (restart automático, URL em data/tunnel-url.txt) ---
cat > data/bin/tunnel_supervisor.sh <<EOS
#!/usr/bin/env bash
cd "$ROOT"
cp /etc/hosts /tmp/hosts.beyond
grep -q 'hostc.dev' /tmp/hosts.beyond || echo '127.0.0.1 hostc.dev' >> /tmp/hosts.beyond
while true; do
  unshare -rm bash -c 'mount --bind /tmp/hosts.beyond /etc/hosts; exec npx -y hostc@latest $PORT' \
    >> data/logs/hostc.log 2>&1 &
  CHILD=\$!
  # captura a URL pública assim que aparecer no log
  for i in \$(seq 1 60); do
    URL=\$(grep -oE 'https://[a-z0-9]+\.hostc\.app' data/logs/hostc.log | tail -1)
    if [ -n "\$URL" ]; then echo "\$URL" > data/tunnel-url.txt; break; fi
    kill -0 \$CHILD 2>/dev/null || break
    sleep 1
  done
  wait \$CHILD
  echo "[\$(date -Is)] túnel caiu, reiniciando em 5s" >> data/logs/hostc.log
  tail -50 data/logs/hostc.log > data/logs/hostc.log.tmp && mv data/logs/hostc.log.tmp data/logs/hostc.log
  sleep 5
done
EOS
chmod +x data/bin/tunnel_supervisor.sh

pid_alive() { # pidfile + cmdline (pid reciclado após reboot não engana)
  local pid; pid=$(cat "$1" 2>/dev/null) || return 1
  [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null || return 1
  tr '\0' ' ' < "/proc/$pid/cmdline" 2>/dev/null | grep -q "$2"
}
if ! pid_alive data/logs/tunnel-supervisor.pid tunnel_supervisor; then
  : > data/logs/hostc.log
  setsid nohup data/bin/tunnel_supervisor.sh \
    > data/logs/tunnel-supervisor.log 2>&1 < /dev/null &
  echo $! > data/logs/tunnel-supervisor.pid
fi

# --- watchdog: religa backend/shim se caírem (preserva a URL pública;
# o cliente hostc reconecta sozinho e mantém o subdomínio) ---
cat > data/bin/tunnel_watchdog.sh <<EOS
#!/usr/bin/env bash
cd "$ROOT"
while true; do
  if ! curl -fsS --max-time 5 "http://127.0.0.1:$PORT/api/health" >/dev/null 2>&1; then
    echo "[\$(date -Is)] backend fora do ar, religando" >> data/logs/tunnel-watchdog.log
    BEYOND_PUBLIC_TUNNEL=1 setsid nohup .venv/bin/uvicorn backend.app.main:app \\
      --host 127.0.0.1 --port "$PORT" >> data/logs/backend-tunnel.log 2>&1 < /dev/null &
    echo \$! > data/logs/backend.pid
  fi
  if ! (exec 3<>/dev/tcp/127.0.0.1/443) 2>/dev/null; then
    echo "[\$(date -Is)] shim fora do ar, religando" >> data/logs/tunnel-watchdog.log
    setsid nohup python3 scripts/connect_shim.py hostc.dev 443 \\
      >> data/logs/shim-hostc.log 2>&1 < /dev/null &
    echo \$! > data/logs/shim.pid
  fi
  URL=\$(cat data/tunnel-url.txt 2>/dev/null)
  if [ -n "\$URL" ]; then
    CODE=\$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 "\$URL/api/health" || echo 000)
    echo "[\$(date -Is)] publico \$CODE" >> data/logs/tunnel-watchdog.log
  fi
  sleep 20
done
EOS
chmod +x data/bin/tunnel_watchdog.sh
if ! pid_alive data/logs/tunnel-watchdog.pid tunnel_watchdog; then
  setsid nohup data/bin/tunnel_watchdog.sh \
    > data/logs/tunnel-watchdog.out 2>&1 < /dev/null &
  echo $! > data/logs/tunnel-watchdog.pid
fi

URL=""
for i in $(seq 1 90); do
  [ -f data/tunnel-url.txt ] && URL=$(cat data/tunnel-url.txt)
  if [ -n "$URL" ] && curl -fsS --max-time 10 "$URL/api/health" >/dev/null 2>&1; then
    break
  fi
  URL=""
  sleep 2
done
if [ -z "$URL" ]; then
  echo "Túnel não respondeu; veja data/logs/hostc.log" >&2
  tail -5 data/logs/hostc.log >&2 || true
  exit 1
fi
echo "URL pública temporária: $URL"
curl -fsS "$URL/api/health"; echo
