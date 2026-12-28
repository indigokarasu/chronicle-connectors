#!/usr/bin/env python3
"""Phone calls as a connector: the call history that an iPhone shares with this Mac.

One record per call: with whom, when, and whether anybody talked and how long. Nothing of what was said: macOS keeps no such
thing. It doesn't tell either whether a person or a machine took a call that you made.

Options:
    db            the call history; default ~/Library/Application Support/CallHistoryDB/CallHistory.storedata
    contacts      the folder of the Mac's contacts, for names; "" for none
    skip          people to leave out: a name, number or address
    known_only    true to leave out callers who are not in the contacts
    keep_expired  true to keep calls in memory after the Mac drops them. A Mac keeps only the last weeks or months.
                  A call that you delete yourself then stays in memory too. A change to any option later makes the source
                  start over, and what the Mac no longer has is gone then
    start         leave out everything before this day, such as "2024-01-31"
    timezone      the zone that days are counted in, such as "Europe/Berlin"; default the computer's
"""
import re
import sys
from contextlib import closing
from pathlib import Path

if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.append(str(Path(__file__).resolve().parent))

from connector_common import APPLE, People, Skip, Source, columns, key, pick, readonly, run, short_hash, tidy  # noqa: E402

KIND = {1: "phone call", 8: "FaceTime video call", 16: "FaceTime audio call"}
TALK = 10                        # seconds. In less than that nobody has a conversation: a wrong button, a line that dropped
NOBODY, NUMBER = "an unknown number", re.compile(r"\+?[\d ().-]{3,}")
# Ranked below the rest: a call that was missed, from a number without a name. Not the calls to such a number, nor those
# that were taken: a shop, an office or a doctor is often in no address book.
STRANGERS = r"\AMissed call from (?:%s|%s)\n" % (NOBODY, NUMBER.pattern)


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
    SUGGEST = {"by_date": True, "demote": STRANGERS}
    EDITION = 1                  # of the titles and texts, counted from release 1.0.0. After a new one, every call that is still
    #                              in the store is listed once more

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
        for row, r, without, _named in self._all(after):
            if not without:
                yield row, r

    def _all(self, after=None):
        """(cursor, record, whether an option leaves it out, whether it has a name) for every call.

        The cursor is the call's row, with a zero in front for each edition. Release 1.0.0 reads it as the same number."""
        name = self.people.lookup(strict=bool(self.skip.by_name())) if self.people else lambda _h: None
        with closing(readonly(self.o["db"], "the call history")) as c:
            others = self._others(c)
            for r in c.execute("SELECT r.Z_PK, %s FROM ZCALLRECORD r WHERE r.Z_PK > ? AND r.ZDATE IS NOT NULL ORDER BY r.Z_PK" % pick(
                    columns(c, "ZCALLRECORD"), "r", "ZDATE", "ZDURATION", "ZADDRESS", "ZNAME", "ZORIGINATED", "ZCALLTYPE",
                    "ZSERVICE_PROVIDER", "ZUNIQUE_ID"), (int(after or 0),)):
                handles = list(dict.fromkeys(filter(None, [text_of(r["ZADDRESS"]), *others.get(r["Z_PK"], [])])))
                handles = [h for i, h in enumerate(handles) if key(h) not in {key(x) for x in handles[:i]}]
                known = [name(h) for h in handles]
                shown = text_of(r["ZNAME"])          # what the phone company or the phone said the caller is called
                at = r["ZDATE"] + APPLE
                without = self.skip.hit(shown, *handles, *known) or self.early(at) or (self.o["known_only"] and not any(known))
                named = any(known) or bool(shown and not NUMBER.fullmatch(shown))
                people = ", ".join(n or h for n, h in zip(known, handles)) if any(known) or len(handles) > 1 else shown or (handles or [NOBODY])[0]
                title, lines = self._say(people, KIND.get(r["ZCALLTYPE"]) or "%s call" % (text_of(r["ZSERVICE_PROVIDER"]).split(".")[-1] or "phone"),
                                         r["ZORIGINATED"], r["ZDURATION"] or 0, self.moment(at))
                if handles:
                    lines.append("number: " + ", ".join(handles) if all("@" not in h for h in handles) else "with: " + ", ".join(handles))
                yield "0" * self.EDITION + str(r["Z_PK"]), {
                    "id": r["ZUNIQUE_ID"] or "call-%d" % r["Z_PK"], "type": "call", "title": title, "text": "\n".join(lines),
                    "when": self.day(at), "updated": self.stamp(at),         # one result a day for the calls with one person
                    **({"group": "%s:%s" % (self.day(at), short_hash(*sorted(key(h) for h in handles)))} if handles else {})}, without, named

    @staticmethod
    def _say(people, kind, mine, seconds, when):
        """(title, lines). A search by words reads over a "not" or a "no". So the words for talking stand only where somebody
        talked, and "answered" only where it was the person who did not.

        A call that came in and that the phone calls answered, for no time at all, was not taken by the person: the phone
        itself did, for a message or to ask who is calling, or the caller had hung up. It counts as missed."""
        if seconds:
            return ("Called %s" if mine else "Call from %s") % people, [
                "%s %s on %s" % ("outgoing" if mine else "incoming", kind, when),
                ("a conversation, they did speak: talked for " if seconds >= TALK else "connected for only ") + length(seconds)]
        if mine:
            return "Called %s, not reached" % people, ["outgoing %s on %s" % (kind, when), "nobody picked up"]
        return "Missed call from %s" % people, ["missed %s on %s" % (kind, when), "not answered"]

    def changes(self, since=None, limit=100):
        """With keep_expired, a cursor from an older edition goes back to the first call: what is still in the store gets its
        new title and text, and nothing is taken away. So does one that points behind the last call: the Mac has a new
        store."""
        start = self.mark() + ":" if self.o["keep_expired"] and since else None
        if start and since.startswith(start) and (not since[9:].startswith("0" * self.EDITION) or int(since[9:]) > self._last()):
            since = start
        return super().changes(since, limit)

    def without(self):
        """The calls that `skip`, `known_only` or `start` leaves out."""
        return [r["id"] for _row, r, without, _named in self._all() if without]

    def _last(self):
        with closing(readonly(self.o["db"], "the call history")) as c:
            return c.execute("SELECT max(Z_PK) FROM ZCALLRECORD").fetchone()[0] or 0

    def coverage(self):
        """From which day on, how many calls are with a number that has no name, and how many the options leave out."""
        rows = list(self._all())
        here = [(r["when"], named) for _row, r, without, named in rows if not without]
        return {"from": min((day for day, _named in here), default=None), "unnamed": sum(not named for _day, named in here),
                "left_out": len(rows) - len(here)}


def connector(options):
    return Calls(options)


if __name__ == "__main__":
    sys.exit(run(connector, __doc__.splitlines()[0]))
