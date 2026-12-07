"""Turns JS8Call API traffic into JS8 Direct state. No GTK here."""
import collections
import re
import time

from . import grid as gridmod
from .links import Links

ACKS = {"ACK", "QSL", "RR", "SNR", "FB", "TU", "73", "HEARING", "STATUS"}
QUICK_CMDS = {"SNR?", "STATUS?", "HEARING?", "QSL?", "GRID?", "INFO?", "AGN?", "73"}
HB_CMDS = {"HEARTBEAT", "HB", "HEARTBEAT SNR", "CQ"}
EOT = ("♢", "♦")
GROUP_REPLY_WINDOW = 600  # seconds a group query collects replies
ASK_WINDOW = 900           # seconds we wait for answers to QUERY CALL / QUERY MSGS
RELAY_AFTER = 1800         # suggest a relay when a contact hasn't been heard this long
# replies that prove the sender heard the station it answers
REPLY_WORDS = {"ACK", "SNR", "HEARTBEAT SNR", "HEARING", "STATUS", "YES", "NO",
               "QSL", "RR", "GRID", "INFO", "FB", "TU"}
CALL = r"[A-Z0-9]{1,3}[0-9][A-Z0-9]{0,3}(?:/[A-Z0-9]{1,4})?"
DE_RE = re.compile(r"\s(?:\*DE\*|VIA)\s(%s)\b" % CALL)
SNR_RE = re.compile(r"SNR\s+([+-]?\d+)")
MAILID_RE = re.compile(r"MSG ID (\d+)(?:\s*\+(\d+)\)?)?")
MAIL_RE = re.compile(r"^MSG (.*?) FROM (%s)(?: NEXT MSG ID (\d+)(?:\s*\+(\d+)\)?)?)?$" % CALL)
YES_RE = re.compile(r"^YES\s*([+-]\d+)?\s*(?:\((\d+)([smhd])\))?")


def base_call(call):
    """W1ABC/P -> W1ABC, VE3/W1ABC -> W1ABC."""
    if not call:
        return ""
    parts = [p for p in call.upper().split("/") if p]
    return max(parts, key=len) if parts else ""


def split_relay(body):
    """"HELLO *DE* K2XYZ" -> ("HELLO", "K2XYZ" original sender, "K2XYZ" last hop)."""
    hops = DE_RE.findall(" " + body)
    if not hops:
        return body, None, None
    m = DE_RE.search(" " + body)
    return body[:max(m.start() - 1, 0)].strip(), base_call(hops[0]), base_call(hops[-1])


def _age_seconds(n, unit):
    return int(n) * {"s": 1, "m": 60, "h": 3600, "d": 86400}[unit]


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
    if cmd and cmd != ">" and not body.startswith(cmd):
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
        self.links = Links(store, lambda: base_call(self.mycall))
        self.route = {}                                # contact -> relay chosen for sending
        self.mailbox = {}                              # contact -> station to leave mail at
        self.left = {}                                 # mailbox -> [(message id, time)] awaiting its ACK
        self.asked = {}                                # call -> (kind, target, time) for QUERY CALL / MSGS
        self.mail = collections.OrderedDict()          # mailbox -> {"id", "more", "utc"}
        self.picking = set()                           # mailboxes we are collecting from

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
        relay = None if conv.startswith("@") else self.route.get(conv)
        box = None if conv.startswith("@") or text in QUICK_CMDS else self.mailbox.get(conv)
        if box:
            # Store and forward: box keeps it until conv asks (QUERY MSGS / heartbeat)
            wire = "%s MSG TO:%s %s" % (box, conv, text)
            relay = None
        elif relay:
            # Two-hop relay: the relay forwards it, the recipient's ACK comes back through it
            wire = "%s>%s>%s" % (relay, conv, text)
        elif conv.startswith("@") or text in QUICK_CMDS:
            wire = "%s %s" % (conv, text)
        else:
            # One-hop relay form: checksummed, and the recipient's JS8Call
            # answers with an automatic ACK (plain directed text gets none).
            wire = "%s>%s" % (conv, text)
        self.send("TX.SEND_MESSAGE", wire)
        via = ("mail:" + box) if box else (relay or "")
        mid = self.store.add_message(conv, "out", self.mycall, text, status="queued", via=via)
        if box:
            self.left.setdefault(box, []).append((mid, time.time()))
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

    # relays ---------------------------------------------------------------
    def relay_info(self, target):
        """What the UI needs to suggest a relay for a contact."""
        c = self.store.contact(target)
        if not c:
            return None
        ago = time.time() - c["last_heard"] if c["last_heard"] else None
        cands = [r["call"] for r in self.store.contacts()]
        return {"ago": ago, "stale": ago is None or ago > RELAY_AFTER,
                "route": self.route.get(target),
                "mailbox": self.mailbox.get(target),
                "options": self.links.relays(target, cands)[:3],
                "mailboxes": self.links.mailboxes(target, cands)[:3]}

    def set_route(self, target, relay):
        self.mailbox.pop(target, None)
        if relay:
            self.route[target] = relay
        else:
            self.route.pop(target, None)
        self._changed("conv:" + target)

    def set_mailbox(self, target, box):
        self.route.pop(target, None)
        if box:
            self.mailbox[target] = box
        else:
            self.mailbox.pop(target, None)
        self._changed("conv:" + target)

    def _query(self, call, kind, target, wire):
        self.asked[call] = (kind, target, time.time())
        self.send("TX.SEND_MESSAGE", wire)
        self.send("TX.GET_QUEUE_DEPTH")

    def ask_relay(self, relay, target):
        """QUERY CALL: relay answers YES with SNR and age if it heard target."""
        self._query(relay, "call", target, "%s QUERY CALL %s?" % (relay, target))
        self._notice("Asked %s if they hear %s" % (relay, target))

    def ask_around(self, target, n=3):
        """Ask the contacts I hear best whether they hear target."""
        me = base_call(self.mycall)
        heard = [(b, v) for b, v in self.links.hears(me)
                 if b != target and self.store.contact(b)]
        heard.sort(key=lambda x: -(x[1]["snr"] if x[1]["snr"] is not None else -30))
        if not heard:
            self._notice("No contacts heard recently to ask")
            return []
        asked = [b for b, _ in heard[:n]]
        for b in asked:
            self._query(b, "call", target, "%s QUERY CALL %s?" % (b, target))
        self._notice("Asked %s if they hear %s" % (", ".join(asked), target))
        return asked

    # mail -----------------------------------------------------------------
    def check_mail(self, mailbox):
        self._query(mailbox, "mail", None, "%s QUERY MSGS" % mailbox)
        self._notice("Asked %s for mail" % mailbox)

    def pickup(self, mailbox):
        m = self.mail.get(mailbox)
        if not m:
            return self.check_mail(mailbox)
        self.picking.add(mailbox)
        self._query(mailbox, "mail", None, "%s QUERY MSG %d" % (mailbox, m["id"]))
        self._notice("Picking up mail from %s" % mailbox)

    def _notice(self, text):
        self._changed("notice:" + text)

    def _asked(self, call, kind):
        a = self.asked.get(call)
        if a and a[0] == kind and time.time() - a[2] <= ASK_WINDOW:
            return a
        return None

    def contact_added(self, call):
        self.links.contact_added(call)

    def accept_request(self, call, label=""):
        self.store.add_contact(call, label)
        self.links.contact_added(call)
        for item in self.requests.pop(call, []):
            text, utc, snr = item[:3]
            via = item[3] if len(item) > 3 else ""
            self.store.add_message(call, "in", call, text, snr=snr, utc=utc, via=via)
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
            # JS8Call's own "New Message Received" note: JS8 Direct shows the mail itself
            dialogs = [d for d in dialogs if d["TEXT"] != "New Message Received"
                       and d["TITLE"] != "New Message Received"]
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
            self.links.heard(base_call(self.mycall), call, p.get("SNR"), "decoded")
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
                    self.links.heard(base_call(self.mycall), c["call"], d.get("SNR"), "decoded", when)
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
        path = (message or "").split(" ", 1)[0].rstrip(":").split(">")
        first, last = path[0], base_call(path[-1])
        mode = self.store.get("reply_mode")
        if mode == "everyone":
            ok = True
        elif mode == "contacts":
            # a contact (also one reaching me through a relay), my group, or a
            # station I just queried (its mail or answer gets our ACK)
            ok = (bool(self.store.contact(last)) or first in self.store.groups()
                  or bool(self._asked(base_call(first), "mail"))
                  or bool(self._asked(base_call(first), "call")))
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

    def _learn(self, frm, to, cmd, body, snr, last_hop):
        me = base_call(self.mycall)
        changed = self.links.heard(me, frm, snr, "decoded") if me else False
        if last_hop:
            changed |= self.links.heard(frm, last_hop, None, "relayed")
        if to and not to.startswith("@") and not DE_RE.search(" " + body):
            word = cmd or body.split(" ")[0]
            if word in REPLY_WORDS or word.split(" ")[0] in REPLY_WORDS:
                m = SNR_RE.search(body) if "SNR" in word else None
                changed |= self.links.heard(frm, base_call(to), int(m.group(1)) if m else None,
                                            word.lower())
            if word == "HEARING":
                for c in re.findall(CALL, body[len("HEARING"):]):
                    changed |= self.links.heard(frm, base_call(c), None, "hearing")
        if changed:
            self._changed("links")

    def _mail_and_answers(self, frm, to_me, cmd, body, snr, now):
        """Answers to my QUERY CALL / QUERY MSGS / QUERY MSG. True if handled."""
        if not to_me:
            return False
        word = cmd or body.split(" ")[0]
        if word == "ACK" and self.left.get(frm):
            # the mailbox stored what I left there
            mid, _ = self.left[frm].pop(0)
            if not self.left[frm]:
                del self.left[frm]
            self.store.set_status(mid, "held")
            self._changed("conv:*")
            return True
        m = MAILID_RE.search(body)
        if m and not MAIL_RE.match(body):
            # "YES MSG ID 42 +2" or a heartbeat ACK announcing mail
            self.mail[frm] = {"id": int(m.group(1)), "more": int(m.group(2) or 0), "utc": now}
            self.mail.move_to_end(frm)
            self._changed("mail")
            return cmd not in HB_CMDS and cmd != "HEARTBEAT SNR"
        if word == "NO" and self._asked(frm, "mail"):
            self.mail.pop(frm, None)
            self.picking.discard(frm)
            self._changed("mail")
            self._notice("No mail at %s" % frm)
            return True
        a = self._asked(frm, "call")
        if word == "YES" and a:
            y = YES_RE.match(body)
            heard_snr = int(y.group(1)) if y and y.group(1) else None
            age = _age_seconds(y.group(2), y.group(3)) if y and y.group(2) else 0
            self.links.heard(frm, a[1], heard_snr, "query call", now - age)
            self._changed("links")
            self._changed("conv:" + a[1])
            self._notice("%s hears %s" % (frm, a[1]))
            return True
        mm = MAIL_RE.match(body) if word == "MSG" else None
        if mm and (frm in self.mail or self._asked(frm, "mail")):
            text, sender = mm.group(1).strip(), base_call(mm.group(2))
            via = "mail:" + frm
            if self.store.contact(sender):
                self.store.add_message(sender, "in", sender, text, via=via)
                self._changed("conv:" + sender)
            elif sender not in self.ignored:
                self.requests.setdefault(sender, []).append((text, now, None, via))
                self.requests.move_to_end(sender)
                self._changed("requests")
            if mm.group(3):
                self.mail[frm] = {"id": int(mm.group(3)), "more": int(mm.group(4) or 0), "utc": now}
                if frm in self.picking:
                    self.pickup(frm)  # collect the next one
            else:
                self.mail.pop(frm, None)
                self.picking.discard(frm)
            self._changed("mail")
            self._notice("Mail from %s, picked up at %s" % (sender, frm))
            return True
        return False

    def _directed(self, p):
        frm = base_call(p.get("FROM"))
        to = (p.get("TO") or "").upper()
        cmd = (p.get("CMD") or "").strip()
        snr = p.get("SNR")
        raw = clean_body(p)
        body, origin, last_hop = split_relay(raw)
        g = gridmod.normalize(p.get("GRID"))
        now = time.time()
        me = base_call(self.mycall)
        if self.store.heard(frm, snr, g):
            self._changed("contacts")
        if not frm or frm == me:
            return
        self._learn(frm, to, cmd, raw, snr, last_hop)
        to_me = base_call(to) == me and me
        if not to_me and cmd == "MSG":
            mm = MAIL_RE.match(body)
            if mm and base_call(mm.group(2)) == me:
                # a mailbox handing over mail I left there
                conv = base_call(to)
                mid = self.store.find_left(conv, "mail:" + frm, mm.group(1).strip())
                if mid:
                    self.store.set_status(mid, "picked up")
                    self._changed("conv:" + conv)
                    self._notice("%s picked up your mail at %s" % (conv, frm))
                return
        if origin == me and not to_me:
            # a relay passing on my message: it heard me
            conv = base_call(to)
            if self.store.contact(conv):
                self.store.mark_heard_by(conv, frm, now - RELAY_AFTER)
                self._changed("conv:" + conv)
            return
        if self._mail_and_answers(frm, to_me, cmd, body, snr, now):
            return
        sender = origin if (origin and to_me) else frm
        via = frm if sender != frm else ""
        line = {"from": sender, "to": to, "text": body, "utc": now, "snr": snr}
        if cmd in HB_CMDS or to in ("@HB", "@ALLCALL"):
            self.monitor.append(line)
            self._changed("monitor")
            return
        gq = self._group_reply(to_me, cmd, body, now)
        if to.startswith("@") and to in self.store.groups():
            self.store.add_message(to, "in", sender, body, snr=snr)
            self._changed("conv:" + to)
        elif gq:
            # answer to my group query (SNR?, STATUS?, ...): keep it in the group thread
            self.store.mark_heard_by(gq, sender, now - GROUP_REPLY_WINDOW)
            self.store.add_message(gq, "in", sender, body, snr=snr)
            self._changed("conv:" + gq)
        elif to_me and self.store.contact(sender):
            first = body.split(" ")[0] if body else ""
            if cmd.split(" ")[0] in ACKS or first in ACKS:
                self.store.mark_heard_by(sender, sender, now - (RELAY_AFTER if via else 900))
            if cmd != "ACK" and body != "ACK":  # a bare ACK is shown as "Heard by", not a bubble
                if cmd == "MSG" and body.startswith("MSG "):
                    body = body[4:]
                self.store.add_message(sender, "in", sender, body,
                                       snr=None if via else snr, via=via)
            self._changed("conv:" + sender)
        elif to_me:
            if sender not in self.ignored:
                self.requests.setdefault(sender, []).append((body, now, snr, via))
                self.requests.move_to_end(sender)
                self._changed("requests")
        else:
            self.monitor.append(line)
            self._changed("monitor")
