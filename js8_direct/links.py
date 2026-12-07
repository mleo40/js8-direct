"""Who hears whom, learned from traffic we overhear. No GTK here.

A link (A, B) means A heard B: A decoded B, or A answered B (ACK, SNR
report, HEARING list, QUERY CALL answer...). Only the latest report per pair
and direction is kept. Links where both ends are contacts (or me) are saved;
the rest live in memory while the app runs.
"""
import time

FRESH = 2 * 3600        # older links are not used for relay suggestions
NO_SNR = -15            # stand-in when a report has no signal strength
REVERSE_PENALTY = 3     # only heard the other way round: HF paths can be one way


class Links:
    def __init__(self, store, me=lambda: ""):
        self.store = store
        self.me = me
        self.mem = {}
        for r in store.links():
            self.mem[(r["hearer"], r["heard"])] = {
                "snr": r["snr"], "utc": r["utc"], "how": r["how"]}

    def _keep(self, call):
        return call == self.me() or bool(self.store.contact(call))

    def heard(self, hearer, heard, snr=None, how="", utc=None):
        """hearer heard heard. Returns True if this is news."""
        if not hearer or not heard or hearer == heard or heard.startswith("@"):
            return False
        if snr is not None and snr <= -60:
            snr = None  # JS8Call's "no reading" placeholder
        utc = utc or time.time()
        old = self.mem.get((hearer, heard))
        if old and old["utc"] > utc:
            if old["snr"] is None and snr is not None and old["utc"] - utc < FRESH:
                old["snr"] = snr  # newer report had no reading: take this one's
                if self._keep(hearer) and self._keep(heard):
                    self.store.put_link(hearer, heard, snr, old["utc"], old["how"])
                return True
            return False
        if old and snr is None and old["snr"] is not None and utc - old["utc"] < FRESH:
            snr = old["snr"]  # keep the last reading while it is fresh
        self.mem[(hearer, heard)] = {"snr": snr, "utc": utc, "how": how}
        if self._keep(hearer) and self._keep(heard):
            self.store.put_link(hearer, heard, snr, utc, how)
        return True

    def contact_added(self, call):
        """Save what we already know about a new contact."""
        for (a, b), v in self.mem.items():
            if call in (a, b) and self._keep(a) and self._keep(b):
                self.store.put_link(a, b, v["snr"], v["utc"], v["how"])

    def get(self, hearer, heard, now=None):
        v = self.mem.get((hearer, heard))
        if v and (now or time.time()) - v["utc"] <= FRESH:
            return v
        return None

    def hears(self, call, now=None):
        """Fresh stations call heard, newest first: [(heard, link)]."""
        now = now or time.time()
        out = [(b, v) for (a, b), v in self.mem.items()
               if a == call and now - v["utc"] <= FRESH]
        return sorted(out, key=lambda x: -x[1]["utc"])

    def heard_by(self, call, now=None):
        now = now or time.time()
        out = [(a, v) for (a, b), v in self.mem.items()
               if b == call and now - v["utc"] <= FRESH]
        return sorted(out, key=lambda x: -x[1]["utc"])

    def leg(self, src, dst, now=None):
        """How likely dst hears src. Uses dst-heard-src, else src-heard-dst."""
        fwd, back = self.get(dst, src, now), self.get(src, dst, now)
        v, reverse = (fwd, False) if fwd else (back, True)
        if not v:
            return None
        now = now or time.time()
        snr = v["snr"]
        if snr is None and not reverse and back and back["snr"] is not None:
            snr = back["snr"]  # proof it works this way, strength from the other way
        if snr is None:
            snr = NO_SNR
        score = snr - (REVERSE_PENALTY if reverse else 0) - (now - v["utc"]) / 1200
        return {"snr": None if snr == NO_SNR and v["snr"] is None else snr,
                "utc": v["utc"], "reverse": reverse, "score": score}

    def mailboxes(self, target, candidates, now=None):
        """Stations that could hold mail for target: any report (of any age)
        linking them to target, and I can reach them now. Best first."""
        me = self.me()
        now = now or time.time()
        out = []
        for r in candidates:
            if r in (me, target):
                continue
            ties = [v for v in (self.mem.get((r, target)), self.mem.get((target, r))) if v]
            reach = self.leg(me, r, now)
            if ties and reach:
                out.append({"call": r, "to_relay": reach,
                            "last_tie": max(v["utc"] for v in ties)})
        return sorted(out, key=lambda x: (-x["to_relay"]["score"], -x["last_tie"]))

    def relays(self, target, candidates, now=None):
        """Best relays to reach target, best first.
        Each: {"call", "to_relay": leg(me->relay), "to_target": leg(relay->target), "score"}."""
        me = self.me()
        now = now or time.time()
        out = []
        for r in candidates:
            if r in (me, target):
                continue
            a = self.leg(me, r, now)
            b = self.leg(r, target, now)
            if a and b:
                out.append({"call": r, "to_relay": a, "to_target": b,
                            "score": min(a["score"], b["score"])})
        return sorted(out, key=lambda x: -x["score"])
