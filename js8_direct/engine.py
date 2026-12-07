"""Turns JS8Call API traffic into JS8 Direct state. No GTK here."""
import collections
import time

from . import grid as gridmod

ACKS = {"ACK", "QSL", "RR", "SNR", "FB", "TU", "73", "HEARING", "STATUS"}
QUICK_CMDS = {"SNR?", "STATUS?", "HEARING?", "QSL?", "GRID?", "INFO?", "AGN?", "73"}
HB_CMDS = {"HEARTBEAT", "HB", "HEARTBEAT SNR", "CQ"}
EOT = ("♢", "♦")
GROUP_REPLY_WINDOW = 600  # seconds a group query collects replies


def base_call(call):
    """W1ABC/P -> W1ABC, VE3/W1ABC -> W1ABC."""
    if not call:
        return ""
    parts = [p for p in call.upper().split("/") if p]
    return max(parts, key=len) if parts else ""


def clean_body(params):
    to = params.get("TO", "") or ""
    cmd = params.get("CMD", "") or ""
    text = params.get("TEXT", "") or ""
    if text.startswith(to + cmd):
        text = text[len(to + cmd):]
    elif text.startswith(to):
        text = text[len(to):]
    text = text.strip()
    for e in EOT:
        text = text.replace(e, "")
    body = text.strip()
    cmd = cmd.strip()
    if cmd and not body.startswith(cmd):
        body = (cmd + " " + body).strip()
    return body


class Engine:
    """Callbacks (all optional) on self.listener:
    changed(what) with what in {"station", "contacts", "conv:<name>", "requests",
    "monitor", "tx", "connection"}.
    """

    def __init__(self, store, send, listener):
        self.store = store
        self.send = send
        self.listener = listener
        self.mycall = ""
        self.mygrid = None
        self.dial = None
        self.config = {}
        self.ptt = False
        self.depth = 0
        self.connected = False
        self.monitor = collections.deque(maxlen=500)  # in memory only
        self.requests = collections.OrderedDict()     # call -> (text, utc, snr)
        self.ignored = set()
        self.pending = []                              # message ids queued
        self.dialogs = []                              # JS8Call message boxes now open
        self.group_query = None                        # (group, cmd, time) of my last group query

    def _changed(self, what):
        self.listener(what)

    # connection -----------------------------------------------------------
    def on_connection(self, up):
        self.connected = up
        if not up and self.dialogs:
            self.dialogs = []
            self._changed("dialogs")
        if up:
            for t in ("STATION.GET_CALLSIGN", "STATION.GET_GRID", "RIG.GET_FREQ",
                      "RX.GET_CALL_ACTIVITY", "STATION.VERSION"):
                self.send(t)
            self.apply_settings()
        self._changed("connection")

    def apply_settings(self):
        mode = self.store.get("reply_mode")
        self.send("STATION.SET_AUTO_REPLY", mode != "off")
        self.send("STATION.SET_AUTOREPLY_CONFIRMATION", mode == "contacts")
        self.send("STATION.SET_HBACK", False)
        self.send("STATION.SET_AVOID_ALLCALL", True)
        self.send("STATION.SET_GROUPS", GROUPS=self.store.groups())
        self.send("STATION.SET_HB_INTERVAL", INTERVAL=int(self.store.get("hb_interval")))
        self.set_heartbeat(self.store.get("hb_on") == "1", save=False)
        self.send("STATION.GET_CONFIG")

    # actions --------------------------------------------------------------
    def set_heartbeat(self, on, save=True):
        if save:
            self.store.put("hb_on", "1" if on else "0")
        if on:
            self.send("STATION.SET_JS8HB", True)
            self.send("STATION.SET_HB_TIMER", True)
            if save:
                # JS8Call's timer waits a full interval; send the first one now
                self.send("STATION.SEND_HB")
        else:
            self.send("STATION.SET_HB_TIMER", False)
            self.send("STATION.SET_JS8HB", False)
        self.send("STATION.GET_CONFIG")

    def send_text(self, conv, text):
        text = " ".join(text.upper().split())
        if not text:
            return None
        if conv.startswith("@") or text in QUICK_CMDS:
            wire = "%s %s" % (conv, text)
        else:
            # One-hop relay form: checksummed, and the recipient's JS8Call
            # answers with an automatic ACK (plain directed text gets none).
            wire = "%s>%s" % (conv, text)
        self.send("TX.SEND_MESSAGE", wire)
        mid = self.store.add_message(conv, "out", self.mycall, text, status="queued")
        if conv.startswith("@") and text in QUICK_CMDS and text != "73":
            self.group_query = (conv, text, time.time())
        self.pending.append(mid)
        self.send("TX.GET_QUEUE_DEPTH")
        self._changed("conv:" + conv)
        return mid

    def stop_tx(self):
        self.send("RIG.TX_HALT")

    def poll(self):
        """Called every few seconds by the UI."""
        if self.connected:
            if self.pending or self.ptt:
                self.send("TX.GET_QUEUE_DEPTH")
            self.send("WINDOW.GET_DIALOGS")  # our JS8Call patch; others ignore it
        return True

    def show_js8call(self):
        self.send("WINDOW.RAISE")

    def accept_request(self, call, label=""):
        self.store.add_contact(call, label)
        for text, utc, snr in self.requests.pop(call, []):
            self.store.add_message(call, "in", call, text, snr=snr, utc=utc)
        self._changed("requests")
        self._changed("contacts")

    def ignore_request(self, call):
        self.requests.pop(call, None)
        self.ignored.add(call)
        self._changed("requests")

    # incoming -------------------------------------------------------------
    def handle(self, msg):
        t = msg.get("type", "")
        v = msg.get("value", "")
        p = msg.get("params", {}) or {}
        if t == "STATION.CALLSIGN":
            self.mycall = (v or "").upper()
            self._changed("station")
        elif t == "STATION.GRID":
            self.mygrid = gridmod.normalize(v)
            self._changed("station")
        elif t == "WINDOW.DIALOGS":
            dialogs = [{k: (d.get(k) or "").strip() for k in ("TITLE", "TEXT", "INFO")}
                       for d in (p.get("DIALOGS") or []) if isinstance(d, dict)]
            if dialogs != self.dialogs:
                self.dialogs = dialogs
                self._changed("dialogs")
        elif t == "STATION.CONFIG":
            self.config = p
            self._changed("station")
        elif t in ("RIG.FREQ",):
            self.dial = p.get("DIAL")
            self._changed("station")
        elif t == "RIG.PTT":
            self.ptt = bool(p.get("PTT", v == "on"))
            if not self.ptt:
                self.send("TX.GET_QUEUE_DEPTH")
            self._changed("tx")
        elif t == "TX.QUEUE_DEPTH":
            self.depth = int(p.get("DEPTH", 0) or 0)
            if self.depth == 0 and not self.ptt and self.pending:
                for mid in self.pending:
                    self.store.set_status(mid, "sent")
                self.pending = []
                self._changed("conv:*")
            self._changed("tx")
        elif t == "RX.SPOT":
            call = base_call(p.get("CALL"))
            if self.store.heard(call, p.get("SNR"), gridmod.normalize(p.get("GRID"))):
                self._changed("contacts")
        elif t == "RX.CALL_ACTIVITY":
            changed = False
            for call, d in p.items():
                if call.startswith("_") or not isinstance(d, dict):
                    continue
                c = self.store.contact(base_call(call))
                if c and (d.get("SNR") or 0) > -60:  # -64 = only heard via a relay
                    when = (d.get("UTC") or 0) / 1000 or None
                    changed |= self.store.heard(c["call"], d.get("SNR"),
                                                gridmod.normalize(d.get("GRID")), when)
            if changed:
                self._changed("contacts")
        elif t == "RX.DIRECTED":
            self._directed(p)
        elif t == "STATION.AUTOREPLY_CONFIRM_REQUEST":
            self._confirm(v, p)
        elif t == "STATION.AUTOREPLY_CONFIRMED" and p.get("ACCEPTED"):
            msg = p.get("MESSAGE") or ""
            first, _, rest = msg.partition(" ")
            conv = base_call(first.split(">")[0].rstrip(":"))
            if rest and rest != "ACK" and self.store.contact(conv):
                self.store.add_message(conv, "out", self.mycall, rest, status="auto")
                self._changed("conv:" + conv)

    def _confirm(self, message, p):
        first = (message or "").split(" ", 1)[0].split(">", 1)[0].rstrip(":")
        mode = self.store.get("reply_mode")
        if mode == "everyone":
            ok = True
        elif mode == "contacts":
            ok = bool(self.store.contact(base_call(first))) or first in self.store.groups()
        else:
            ok = False
        self.send("STATION.AUTOREPLY_CONFIRM_RESPONSE", ok, CONFIRM_ID=p.get("CONFIRM_ID"))

    def _group_reply(self, to_me, cmd, body, now):
        """Group name if this is a reply to my recent group query, else None."""
        if not to_me or not self.group_query:
            return None
        group, query, when = self.group_query
        if now - when > GROUP_REPLY_WINDOW or group not in self.store.groups():
            return None
        word = (cmd.split(" ")[0] if cmd else body.split(" ")[0]).rstrip("?")
        return group if word == query.rstrip("?") or word in ("ACK", "QSL", "RR") and query == "QSL?" else None

    def _directed(self, p):
        frm = base_call(p.get("FROM"))
        to = (p.get("TO") or "").upper()
        cmd = (p.get("CMD") or "").strip()
        snr = p.get("SNR")
        body = clean_body(p)
        g = gridmod.normalize(p.get("GRID"))
        now = time.time()
        if self.store.heard(frm, snr, g):
            self._changed("contacts")
        if not frm or frm == base_call(self.mycall):
            return
        line = {"from": frm, "to": to, "text": body, "utc": now, "snr": snr}
        if cmd in HB_CMDS or to in ("@HB", "@ALLCALL"):
            self.monitor.append(line)
            self._changed("monitor")
            return
        to_me = base_call(to) == base_call(self.mycall) and self.mycall
        gq = self._group_reply(to_me, cmd, body, now)
        if to.startswith("@") and to in self.store.groups():
            self.store.add_message(to, "in", frm, body, snr=snr)
            self._changed("conv:" + to)
        elif gq:
            # answer to my group query (SNR?, STATUS?, ...): keep it in the group thread
            self.store.mark_heard_by(gq, frm, now - GROUP_REPLY_WINDOW)
            self.store.add_message(gq, "in", frm, body, snr=snr)
            self._changed("conv:" + gq)
        elif to_me and self.store.contact(frm):
            if cmd.split(" ")[0] in ACKS or body.split(" ")[0] in ACKS:
                self.store.mark_heard_by(frm, frm, now - 900)
            if cmd != "ACK":  # a bare ACK is shown as "Heard by", not a bubble
                self.store.add_message(frm, "in", frm, body, snr=snr)
            self._changed("conv:" + frm)
        elif to_me:
            if frm not in self.ignored:
                self.requests.setdefault(frm, []).append((body, now, snr))
                self.requests.move_to_end(frm)
                self._changed("requests")
        else:
            self.monitor.append(line)
            self._changed("monitor")
