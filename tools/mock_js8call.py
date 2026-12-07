#!/usr/bin/env python3
"""A pretend JS8Call 3.0.3 API for trying JS8 Direct without a radio.

Usage: mock_js8call.py [port]   (default 2443)
Nothing is transmitted. It plays a short script of on-air traffic.
"""
import json
import socket
import sys
import threading
import time

PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 2443
MYCALL, MYGRID = "W1TST", "FN42hn"
state = {"AUTO_REPLY": True, "AUTOREPLY_CONFIRMATION": False, "JS8HB": False,
         "HB_TIMER_ACTIVE": False, "HB_INTERVAL": 30, "HBACK": False,
         "MY_GROUPS": [], "SPEED": 0, "AVOID_ALLCALL": False, "CAN_HB": True,
         "MONITOR": True, "MULTI_DECODER": True, "TX_ENABLED": True}
clients = []
lock = threading.Lock()


def emit(mtype, value="", **params):
    params.setdefault("_ID", -1)
    line = (json.dumps({"type": mtype, "value": value, "params": params}) + "\n").encode()
    with lock:
        for c in list(clients):
            try:
                c.sendall(line)
            except OSError:
                clients.remove(c)


def directed(frm, to, cmd, text, snr, grid=""):
    base = "%s%s" % (to, cmd)
    full = ("%s %s" % (base, text)).strip() + " ♢ "
    emit("RX.DIRECTED", full, FROM=frm, TO=to, CMD=cmd, GRID=grid, EXTRA="",
         TEXT=full, FREQ=7079500, DIAL=7078000, OFFSET=1500, SNR=snr, SPEED=0,
         TDRIFT=0.1, UTC=int(time.time() * 1000))


MAIL = {7: ("ROAD CLOSED AT BRIDGE", "N3DEF", 8), 8: ("SHELTER NEEDS 20 COTS", "K7NEW", None)}


def transmit(text):
    emit("RIG.PTT", "on", PTT=True)
    time.sleep(2)
    emit("RIG.PTT", "off", PTT=False)
    to = text.replace(">", " ").split(" ", 1)[0]
    words = text.split(" ")
    if len(words) >= 3 and words[1:3] == ["QUERY", "CALL"]:
        if to == "W1ABC":  # W1ABC heard KB2XYZ 10 minutes ago
            time.sleep(3)
            directed("W1ABC", MYCALL, " YES", "-14 (10m)", -12)
    elif words[1:3] == ["QUERY", "MSGS"]:
        time.sleep(3)
        if to == "W1ABC":
            directed("W1ABC", MYCALL, " YES", "MSG ID 7 +1)", -12)
        else:
            directed(to, MYCALL, " NO", "", -15)
    elif words[1:3] == ["QUERY", "MSG"] and to == "W1ABC":
        body, frm, nxt = MAIL.get(int(words[3]), ("", "", None))
        if body:
            time.sleep(3)
            directed("W1ABC", MYCALL, " MSG", "%s FROM %s%s" % (
                body, frm, " NEXT MSG ID %d" % nxt if nxt else ""), -12)
    elif len(words) >= 3 and words[1].startswith("MSG") and words[2].startswith("TO:"):
        # mailbox stores it and ACKs; the recipient collects it a little later
        box, dest, body = to, words[2][3:], " ".join(words[3:])
        time.sleep(3)
        directed(box, MYCALL, " ACK", "", -12)
        time.sleep(8)
        directed(box, dest, " MSG", "%s FROM %s" % (body, MYCALL), -12)
    elif text.count(">") == 2:  # RELAY>TO>TEXT: relay passes it on, the ACK comes back
        relay, dest, body = text.split(">", 2)
        time.sleep(3)
        directed(relay, dest, ">", "%s *DE* %s" % (body, MYCALL), -12)
        time.sleep(3)
        directed(relay, MYCALL, ">", "ACK *DE* %s" % dest, -12)
    elif to == "W1ABC":
        time.sleep(3)
        directed("W1ABC", MYCALL, " ACK", "", -11)
    elif to.startswith("@"):
        time.sleep(3)
        directed("N3DEF", MYCALL, " ACK", "", -18)


def handle(conn):
    buf = b""
    while True:
        try:
            data = conn.recv(65536)
        except OSError:
            break
        if not data:
            break
        buf += data
        while b"\n" in buf:
            line, buf = buf.split(b"\n", 1)
            try:
                m = json.loads(line)
            except ValueError:
                continue
            t, v, p = m.get("type"), m.get("value", ""), m.get("params", {})
            i = p.get("_ID", -1)
            on = str(v).lower() == "true"
            if t == "STATION.GET_CALLSIGN":
                emit("STATION.CALLSIGN", MYCALL, _ID=i)
            elif t == "STATION.GET_GRID":
                emit("STATION.GRID", MYGRID, _ID=i)
            elif t == "STATION.VERSION":
                emit("STATION.VERSION", "", _ID=i, VERSION="3.0.3-mock")
            elif t == "RIG.GET_FREQ":
                emit("RIG.FREQ", "", _ID=i, DIAL=7078000, FREQ=7079500, OFFSET=1500)
            elif t == "STATION.GET_CONFIG":
                emit("STATION.CONFIG", "", _ID=i, **state)
            elif t == "STATION.SET_AUTO_REPLY":
                state["AUTO_REPLY"] = on
            elif t == "STATION.SET_AUTOREPLY_CONFIRMATION":
                state["AUTOREPLY_CONFIRMATION"] = on
            elif t == "STATION.SET_JS8HB":
                state["JS8HB"] = on
            elif t == "STATION.SET_HB_TIMER":
                state["HB_TIMER_ACTIVE"] = on
            elif t == "STATION.SET_HB_INTERVAL":
                state["HB_INTERVAL"] = p.get("INTERVAL", 30)
            elif t == "STATION.SET_GROUPS":
                state["MY_GROUPS"] = p.get("GROUPS", [])
            elif t == "TX.GET_QUEUE_DEPTH":
                emit("TX.QUEUE_DEPTH", "", _ID=i, DEPTH=0)
            elif t == "TX.SEND_MESSAGE":
                threading.Thread(target=transmit, args=(v,), daemon=True).start()
            elif t == "STATION.AUTOREPLY_CONFIRM_RESPONSE":
                print("confirm", p.get("CONFIRM_ID"), "accepted" if on else "rejected", flush=True)
            elif t == "RX.GET_CALL_ACTIVITY":
                emit("RX.CALL_ACTIVITY", "", _ID=i,
                     W1ABC={"SNR": -12, "GRID": "FN41", "UTC": int(time.time() * 1000)})


SCRIPT = [
    (4, lambda: directed("W1ABC", "@HB", " HEARTBEAT", "FN41", -12, "FN41")),
    (6, lambda: directed("W1ABC", "@MYTEAM", "", "NET 1500 LOCAL CHECK IN BY GRID", -12)),
    (8, lambda: directed("KD9XYZ", "W2QQQ", "", "GOOD COPY TNX", -15)),
    (10, lambda: directed("N3DEF", "@HB", " HEARTBEAT", "EM79", -18, "EM79")),
    (12, lambda: directed("K9QRS", MYCALL, "", "ARE YOU ON THE NET?", -20)),
    (14, lambda: directed("W1ABC", MYCALL, " SNR?", "", -12)),
    (16, lambda: emit("STATION.AUTOREPLY_CONFIRM_REQUEST", "W1ABC SNR -12",
                      CONFIRM_ID=1, PRIORITY=1, OFFSET=1500, TIMEOUT=90)),
    (18, lambda: emit("STATION.AUTOREPLY_CONFIRM_REQUEST", "K9QRS SNR -20",
                      CONFIRM_ID=2, PRIORITY=1, OFFSET=1500, TIMEOUT=90)),
    (20, lambda: directed("KC1AAA", "@HB", " HEARTBEAT", "EN52", -21, "EN52")),
    (22, lambda: directed("N3DEF", MYCALL, "", "WATER COUNT IS 40 CASES", -17)),
    # W1ABC hears KB2XYZ (we don't): a relay path
    (24, lambda: directed("W1ABC", "KB2XYZ", " SNR", "-14", -12)),
    # W1ABC answers our heartbeat and says it holds mail for us
    (26, lambda: directed("W1ABC", MYCALL, " HEARTBEAT SNR", "-12 MSG ID 7 +1)", -12)),
]


def play():
    while True:
        with lock:
            n = len(clients)
        if n:
            break
        time.sleep(0.5)
    start = time.time()
    for at, fn in SCRIPT:
        time.sleep(max(0, start + at - time.time()))
        fn()


def main():
    srv = socket.socket()
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("127.0.0.1", PORT))
    srv.listen(3)
    threading.Thread(target=play, daemon=True).start()
    print("mock JS8Call API on", PORT, flush=True)
    while True:
        conn, _ = srv.accept()
        with lock:
            clients.append(conn)
        threading.Thread(target=handle, args=(conn,), daemon=True).start()


if __name__ == "__main__":
    main()
