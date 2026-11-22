import os
import socket
import subprocess
import sys
import time

from websockets.sync.client import connect

from spreadtables_kernel.server import decode, encode

KERNEL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _recv_response(ws, rid):
    while True:
        h, _ = decode(ws.recv(timeout=10))
        if h.get("type") == "response" and h["id"] == rid:
            return h


def test_two_clients_get_their_own_replies():
    port = _free_port()
    p = subprocess.Popen([sys.executable, "-m", "spreadtables_kernel", "--ws", str(port)], cwd=KERNEL_DIR,
                         stderr=subprocess.PIPE)
    try:
        for _ in range(50):
            try:
                a = connect(f"ws://127.0.0.1:{port}")
                break
            except OSError:
                time.sleep(0.1)
        b = connect(f"ws://127.0.0.1:{port}")   # the newer connection
        a.send(encode({"type": "request", "id": 1, "method": "list_dir", "params": {"path": KERNEL_DIR}}))
        h = _recv_response(a, 1)                 # used to go to `b` and never arrive here
        assert h["ok"] and any(e["name"] == "tests" for e in h["result"]["entries"])
        b.send(encode({"type": "request", "id": 1, "method": "hello", "params": {}}))
        assert _recv_response(b, 1)["result"]["version"]
        a.close()
        b.close()
    finally:
        p.terminate()
        p.wait(5)
