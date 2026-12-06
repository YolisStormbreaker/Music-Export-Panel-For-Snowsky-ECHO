#!/usr/bin/env python3
"""Minimal Chrome DevTools Protocol client: list tabs, open one, evaluate JS.

No external packages: the WebSocket handshake and frames are done by hand over
a plain socket, which is enough for request/response CDP calls.
"""
import base64
import json
import os
import socket
import struct
import sys
import urllib.parse
import urllib.request

PORT = 9222


def http(path, method="GET"):
    url = "http://127.0.0.1:%d%s" % (PORT, path)
    request = urllib.request.Request(url, method=method)
    with urllib.request.urlopen(request, timeout=15) as response:
        body = response.read()
    return json.loads(body) if body.strip().startswith((b"{", b"[")) else body.decode()


class WS:
    def __init__(self, url):
        parts = urllib.parse.urlparse(url)
        self.sock = socket.create_connection((parts.hostname, parts.port), timeout=30)
        key = base64.b64encode(os.urandom(16)).decode()
        path = parts.path + ("?" + parts.query if parts.query else "")
        handshake = (
            "GET %s HTTP/1.1\r\nHost: %s:%d\r\nUpgrade: websocket\r\n"
            "Connection: Upgrade\r\nSec-WebSocket-Key: %s\r\nSec-WebSocket-Version: 13\r\n\r\n"
            % (path, parts.hostname, parts.port, key)
        )
        self.sock.sendall(handshake.encode())
        reply = b""
        while b"\r\n\r\n" not in reply:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise RuntimeError("handshake closed")
            reply += chunk
        if b"101" not in reply.split(b"\r\n")[0]:
            raise RuntimeError("handshake failed: " + reply[:200].decode(errors="replace"))
        self.buffer = b""

    def send(self, payload):
        data = json.dumps(payload).encode()
        header = bytearray([0x81])
        length = len(data)
        if length < 126:
            header.append(0x80 | length)
        elif length < 65536:
            header.append(0x80 | 126)
            header += struct.pack(">H", length)
        else:
            header.append(0x80 | 127)
            header += struct.pack(">Q", length)
        mask = os.urandom(4)
        header += mask
        masked = bytes(byte ^ mask[i % 4] for i, byte in enumerate(data))
        self.sock.sendall(bytes(header) + masked)

    def _read(self, size):
        while len(self.buffer) < size:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise RuntimeError("connection closed")
            self.buffer += chunk
        data, self.buffer = self.buffer[:size], self.buffer[size:]
        return data

    def recv(self):
        while True:
            first, second = self._read(2)
            opcode = first & 0x0F
            length = second & 0x7F
            if length == 126:
                length = struct.unpack(">H", self._read(2))[0]
            elif length == 127:
                length = struct.unpack(">Q", self._read(8))[0]
            payload = self._read(length)
            if opcode == 0x8:
                raise RuntimeError("closed by peer")
            if opcode == 0x9:
                continue
            if opcode in (0x1, 0x2):
                return json.loads(payload.decode())

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass


def call(ws, method, params=None, message_id=1):
    ws.send({"id": message_id, "method": method, "params": params or {}})
    while True:
        message = ws.recv()
        if message.get("id") == message_id:
            return message


def evaluate(ws, expression, timeout=30):
    result = call(ws, "Runtime.evaluate", {
        "expression": expression, "awaitPromise": True, "returnByValue": True,
        "timeout": int(timeout * 1000),
    }, message_id=2)
    if "exceptionDetails" in result.get("result", {}):
        raise RuntimeError(json.dumps(result["result"]["exceptionDetails"], ensure_ascii=False)[:400])
    return result["result"]["result"].get("value")


def pick_tab(needle):
    for tab in http("/json/list"):
        if tab.get("type") == "page" and needle in tab.get("url", ""):
            return tab
    for tab in http("/json/list"):
        if tab.get("type") == "page" and needle in tab.get("title", ""):
            return tab
    raise SystemExit("no tab matching %r" % needle)


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 2

    command = sys.argv[1]

    if command == "tabs":
        for tab in http("/json/list"):
            if tab.get("type") == "page":
                print("%s | %s" % (tab.get("title", "")[:50], tab.get("url", "")[:110]))
        return 0

    if command == "open":
        url = urllib.parse.quote(sys.argv[2], safe="")
        print(http("/json/new?url=%s" % url, "PUT"))
        return 0

    if command == "eval":
        tab = pick_tab(sys.argv[2])
        ws = WS(tab["webSocketDebuggerUrl"])
        call(ws, "Runtime.enable")
        script = sys.argv[3]
        if script.startswith("@"):
            script = open(script[1:], encoding="utf-8").read()
        value = evaluate(ws, script, timeout=float(os.environ.get("CDP_TIMEOUT", "40")))
        ws.close()
        print(json.dumps(value, ensure_ascii=False) if not isinstance(value, str) else value)
        return 0

    print("unknown command")
    return 2


if __name__ == "__main__":
    sys.exit(main())
