"""JS8Call JSON TCP API client.

Runs a reader thread and hands every message to the GTK main loop.
"""
import json
import socket
import threading
import time

from gi.repository import GLib


class JS8Client:
    def __init__(self, host, port, on_message, on_state):
        self.host, self.port = host, port
        self.on_message = on_message
        self.on_state = on_state
        self._sock = None
        self._lock = threading.Lock()
        self._next_id = 1
        self._stop = False
        self.connected = False
        threading.Thread(target=self._run, daemon=True).start()

    def close(self):
        self._stop = True
        if self._sock:
            try:
                self._sock.close()
            except OSError:
                pass

    def send(self, mtype, value="", **params):
        """Send a command. Booleans become "true"/"false", as JS8Call expects."""
        if isinstance(value, bool):
            value = "true" if value else "false"
        with self._lock:
            params["_ID"] = self._next_id
            self._next_id += 1
            line = json.dumps({"type": mtype, "value": value, "params": params}) + "\n"
            if not self._sock:
                return False
            try:
                self._sock.sendall(line.encode())
                return True
            except OSError:
                return False

    def _set_state(self, up):
        if up != self.connected:
            self.connected = up
            GLib.idle_add(self.on_state, up)

    def _run(self):
        while not self._stop:
            try:
                sock = socket.create_connection((self.host, self.port), timeout=3)
                sock.settimeout(None)
            except OSError:
                self._set_state(False)
                time.sleep(3)
                continue
            self._sock = sock
            self._set_state(True)
            buf = b""
            try:
                while not self._stop:
                    data = sock.recv(65536)
                    if not data:
                        break
                    buf += data
                    while b"\n" in buf:
                        line, buf = buf.split(b"\n", 1)
                        if not line.strip():
                            continue
                        try:
                            msg = json.loads(line)
                        except ValueError:
                            continue
                        GLib.idle_add(self.on_message, msg)
            except OSError:
                pass
            with self._lock:
                self._sock = None
            try:
                sock.close()
            except OSError:
                pass
            self._set_state(False)
            time.sleep(2)
