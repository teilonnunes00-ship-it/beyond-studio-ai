#!/usr/bin/env python3
"""Shim TCP local -> CONNECT via proxy de egress -> host:443.

A VM só sai para a internet pelo proxy HTTP (CONNECT na 443). Túneis SSH
sobre 443 (localhost.run/serveo/pinggy) precisam desse desvio: o ssh
conecta em 127.0.0.1:<porta local> e o shim abre o CONNECT autenticado
usando as variáveis de ambiente do proxy (nunca impressas).
Uso: connect_shim.py <host_destino> <porta_local>
"""
import base64
import os
import socket
import sys
import threading
from urllib.parse import urlparse

TARGET = sys.argv[1]
LOCAL_PORT = int(sys.argv[2])
PROXY = urlparse(os.environ.get("https_proxy") or os.environ["HTTPS_PROXY"])
AUTH = base64.b64encode(
    f"{PROXY.username}:{PROXY.password}".encode()).decode()


def tune(sock):
    """Keepalive agressivo + NODELAY: o proxy de egress derruba CONNECT
    ocioso; o heartbeat do hostc é de 15s, mas o TCP precisa sobreviver
    a NAT/proxy entre pings."""
    try:
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
        if hasattr(socket, "TCP_KEEPIDLE"):
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPIDLE, 20)
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPINTVL, 10)
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPCNT, 6)
    except OSError:
        pass


def pipe(src, dst):
    # Half-close correto: EOF numa direção só fecha a escrita do outro
    # lado; NÃO derruba a direção contrária (o shutdown duplo antigo
    # matava o WebSocket do hostc em qualquer fechamento parcial).
    try:
        while True:
            data = src.recv(65536)
            if not data:
                break
            dst.sendall(data)
    except OSError:
        pass
    finally:
        try:
            dst.shutdown(socket.SHUT_WR)
        except OSError:
            pass


def handle(client):
    try:
        tune(client)
        upstream = socket.create_connection((PROXY.hostname, PROXY.port),
                                            timeout=15)
        tune(upstream)
        upstream.sendall(
            f"CONNECT {TARGET}:443 HTTP/1.1\r\nHost: {TARGET}:443\r\n"
            f"Proxy-Authorization: Basic {AUTH}\r\n\r\n".encode())
        resp = b""
        while b"\r\n\r\n" not in resp:
            chunk = upstream.recv(4096)
            if not chunk:
                raise OSError("proxy fechou")
            resp += chunk
        if b" 200" not in resp.split(b"\r\n", 1)[0]:
            raise OSError("CONNECT recusado: " +
                          resp.split(b"\r\n", 1)[0].decode(errors="ignore"))
        leftover = resp.split(b"\r\n\r\n", 1)[1]
        if leftover:
            client.sendall(leftover)
        threading.Thread(target=pipe, args=(client, upstream),
                         daemon=True).start()
        pipe(upstream, client)
    except OSError as e:
        print(f"shim: {e}", file=sys.stderr, flush=True)
        client.close()


server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
server.bind(("127.0.0.1", LOCAL_PORT))
server.listen(16)
print(f"shim 127.0.0.1:{LOCAL_PORT} -> {TARGET}:443", flush=True)
while True:
    conn, _ = server.accept()
    threading.Thread(target=handle, args=(conn,), daemon=True).start()
