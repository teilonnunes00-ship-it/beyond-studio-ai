#!/usr/bin/env bash
# Entrada do serviço systemd beyond-tunnel: sobe backend+túnel+watchdog
# (run_tunnel.sh) e fica em primeiro plano vigiando. Se supervisor ou
# watchdog morrerem, sai com erro para o systemd reiniciar tudo.
# Instalação: deploy/beyond-tunnel.service -> /etc/systemd/system/
set -uo pipefail
cd "$(dirname "$0")/.."

bash scripts/run_tunnel.sh || exit 1

alive() { # pidfile + cmdline confere (pid reciclado após reboot não engana)
  local pid
  pid=$(cat "$1" 2>/dev/null) || return 1
  [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null || return 1
  tr '\0' ' ' < "/proc/$pid/cmdline" 2>/dev/null | grep -q "$2"
}

while true; do
  alive data/logs/tunnel-supervisor.pid tunnel_supervisor || {
    echo "supervisor do túnel morreu" >&2; exit 1; }
  alive data/logs/tunnel-watchdog.pid tunnel_watchdog || {
    echo "watchdog do túnel morreu" >&2; exit 1; }
  sleep 15
done
