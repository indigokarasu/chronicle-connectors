#!/usr/bin/env python3
"""Phone calls as a connector: the call history that an iPhone shares with this Mac.

One record per call: with whom, when, how long, missed or not. Nothing of what was said: macOS keeps no such thing.

Options:
    db            the call history; default ~/Library/Application Support/CallHistoryDB/CallHistory.storedata
    contacts      the folder of the Mac's contacts, for names; "" for none
    skip          people to leave out: a name, number or address
    known_only    true to leave out callers who are not in the contacts
    keep_expired  true to keep calls in memory after the Mac drops them. A Mac keeps only the last weeks or months.
                  A call that you delete yourself then stays in memory too
    start         leave out everything before this day, such as "2024-01-31"
    timezone      the zone that days are counted in, such as "Europe/Berlin"; default the computer's
"""
import sys
from contextlib import closing
from pathlib import Path

if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.append(str(Path(__file__).resolve().parent))

from connector_common import APPLE, People, Skip, Source, columns, key, pick, readonly, run, short_hash, tidy  # noqa: E402

KIND = {1: "phone call", 8: "FaceTime video call", 16: "FaceTime audio call"}


def length(seconds):
    s = int(round(seconds or 0))
    return "%d h %d min" % (s // 3600, s % 3600 // 60) if s >= 3600 else "%d min %d s" % (s // 60, s % 60) if s >= 60 else "%d s" % s


def text_of(v):
    return tidy(v.decode("utf-8", "replace") if isinstance(v, bytes) else v)


class Calls(Source):
    NAME, TITLE, TYPES = "calls", "Phone calls", ["call"]
    ABOUT = "Calls made, received and missed on the person's phone line and FaceTime: who, when and how long."
    OPTIONS = {"db": "~/Library/Application Support/CallHistoryDB/CallHistory.storedata", "skip": [], "known_only": False,
               "contacts": "~/Library/Application Support/AddressBook", "keep_expired": False}

    def setup(self):
        self.skip = Skip(self.o["skip"], "skip")
        self.people = People(self.o["contacts"]) if self.o["contacts"] else None

    def _others(self, c):
        """call -> every number or address on it, for calls with several people"""
        out = {}
        for (table,) in c.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name LIKE 'Z\\_%REMOTEPARTICIPANTHANDLES' ESCAPE '\\'").fetchall():
            have = sorted(columns(c, table))
            call, handle = [next((x for x in have if x.endswith(e)), None) for e in ("PARTICIPANTCALLS", "PARTICIPANTHANDLES")]
            if call and handle:
                for r in c.execute('SELECT j."%s", h.ZVALUE FROM "%s" j JOIN ZHANDLE h ON h.Z_PK = j."%s"' % (call, table, handle)):
                    if r[1]:
                        out.setdefault(r[0], []).append(text_of(r[1]))
        return out

    def walk(self, after, trouble):
        name = self.people.lookup(strict=bool(self.skip.by_name())) if self.people else lambda _h: None
        with closing(readonly(self.o["db"], "the call history")) as c:
            others = self._others(c)
            for r in c.execute("SELECT r.Z_PK, %s FROM ZCALLRECORD r WHERE r.Z_PK > ? AND r.ZDATE IS NOT NULL ORDER BY r.Z_PK" % pick(
                    columns(c, "ZCALLRECORD"), "r", "ZDATE", "ZDURATION", "ZADDRESS", "ZNAME", "ZORIGINATED", "ZANSWERED", "ZCALLTYPE",
                    "ZSERVICE_PROVIDER", "ZUNIQUE_ID"), (int(after or 0),)):
                handles = list(dict.fromkeys(filter(None, [text_of(r["ZADDRESS"]), *others.get(r["Z_PK"], [])])))
                handles = [h for i, h in enumerate(handles) if key(h) not in {key(x) for x in handles[:i]}]
                known = [name(h) for h in handles]
                shown = text_of(r["ZNAME"])          # what the phone company or the phone said the caller is called
                seconds = r["ZDATE"] + APPLE
                if self.skip.hit(shown, *handles, *known) or self.early(seconds) or (self.o["known_only"] and not any(known)):
                    continue
                people = ", ".join(n or h for n, h in zip(known, handles)) if any(known) or len(handles) > 1 else shown or (handles or ["an unknown number"])[0]
                kind = KIND.get(r["ZCALLTYPE"]) or "%s call" % (text_of(r["ZSERVICE_PROVIDER"]).split(".")[-1] or "phone")
                if r["ZORIGINATED"]:
                    title, how = "Called " + people, "outgoing " + kind + ("" if r["ZDURATION"] else ", no answer")
                elif r["ZANSWERED"]:
                    title, how = "Call from " + people, "incoming " + kind
                else:
                    title, how = "Missed call from " + people, "missed " + kind
                lines = ["%s on %s" % (how, self.at(seconds).strftime("%A %Y-%m-%d at %H:%M"))]
                if r["ZDURATION"]:
                    lines.append("lasted " + length(r["ZDURATION"]))
                if handles:
                    lines.append("number: " + ", ".join(handles) if all("@" not in h for h in handles) else "with: " + ", ".join(handles))
                yield str(r["Z_PK"]), {
                    "id": r["ZUNIQUE_ID"] or "call-%d" % r["Z_PK"], "type": "call", "title": title, "text": "\n".join(lines),
                    "when": self.day(seconds), "updated": self.stamp(seconds), "group": short_hash(*sorted(key(h) for h in handles))}


def connector(options):
    return Calls(options)


if __name__ == "__main__":
    sys.exit(run(connector, __doc__.splitlines()[0]))
