#!/usr/bin/env python3
"""Voicemails as a connector: the ones the Phone app on a Mac shows, with Apple's transcripts.

One record per voicemail or FaceTime message: from whom, when, how long, and what was said when Apple wrote a
transcript, whose first words are in the title. Deleted and blocked ones are left out. It needs macOS 26 or newer,
where the Phone app came to the Mac. A transcript is a machine's guess: names and numbers in it can be wrong.

Options:
    db        the message store; default where the Phone app keeps it
    contacts  the folder of the Mac's contacts, for names; "" for none
    skip      people to leave out: a name, number or address
    keep_expired  true to keep voicemails in memory after the phone clears them. One that you delete yourself then stays
              in memory too. A change to any option later makes the source start over, and what has been cleared is gone then
    start     leave out everything before this day, such as "2024-01-31"
    timezone  the zone that days are counted in, such as "Europe/Berlin"; default the computer's
"""
import plistlib
import re
import sys
from contextlib import closing
from pathlib import Path

if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.append(str(Path(__file__).resolve().parent))

from connector_common import APPLE, People, Skip, Source, columns, pick, readonly, run, tidy  # noqa: E402

BLOCKED, DELETED = 1, 2          # the mailbox a message is in; 0 is the inbox
OPENING = 60                     # characters of a transcript in the title
# Numbers as a transcript writes them, "4821", "4 8 2 1" or "four eight two one", and a time of day, which is none of these
NUMBER = re.compile(r"(?:(?:\d[\d:/]*|\b(?:zero|oh|one|two|three|four|five|six|seven|eight|nine)\b)[\s.,\-]*)+", re.I)
CLOCK = re.compile(r"(?<!\d)\d{1,2}:\d\d(?!\d)")


def transcript(blob):
    """The words in an archived transcript. Apple writes two kinds: one object with the whole text, or a list of pieces."""
    if not blob:
        return ""
    try:
        d = plistlib.loads(blob)
        objects, root = d["$objects"], d["$top"]["root"]

        def item(uid):
            return objects[uid.data] if isinstance(uid, plistlib.UID) else uid
        top = item(root)
        if "transcriptionString" in top:
            return tidy(item(top["transcriptionString"]))
        return tidy(" ".join(str(item(item(x)["text"])) for x in top["NS.objects"]))
    except Exception:                                        # a kind we do not know: better no text than a crash
        return ""


def opening(words):
    """The first words of a transcript, cut at a word, and before a number of four digits or more. It may be a code, and
    Chronicle hides one by the words around it, which can stand in the part that is cut."""
    if len(words) <= OPENING:
        return words
    end = words.rfind(" ", 0, OPENING + 1)
    end = end if end > 0 else OPENING                        # a language without spaces
    for m in NUMBER.finditer(words):
        if m.start() >= end:
            break
        if len(re.findall(r"\d|[a-z]+", CLOCK.sub(" ", m[0]), re.I)) >= 4:
            end = m.start()
            break
    head = words[:end].rstrip(" ,;:-")
    return head + " ..." if head else ""


class Voicemails(Source):
    NAME, TITLE, TYPES = "voicemails", "Voicemails", ["voicemail"]
    ABOUT = "Voicemails and FaceTime messages left for the person, with a transcript where Apple made one."
    OPTIONS = {"db": "~/Library/Group Containers/group.com.apple.FaceTime/com.apple.facetimemessagestored/Data Store/FaceTimeMessageStore-local.sqlitedb",
               "contacts": "~/Library/Application Support/AddressBook", "skip": [], "keep_expired": False}
    # Nothing is ranked lower: a voicemail from a number without a name may be the one that is looked for.
    SUGGEST = {"by_date": True}

    def setup(self):
        self.skip = Skip(self.o["skip"], "skip")
        self.people = People(self.o["contacts"]) if self.o["contacts"] else None

    def settled(self, record):
        """Never: with keep_expired, every voicemail that is still there is compared at each refresh and listed again when it
        changed. A mailbox is small, and a transcript can come late, a caller get a name, a deleted voicemail come back."""
        return False

    def walk(self, after, trouble):
        for row, r, without, _named, _words in self._all(after):
            if not without:
                yield row, r

    def _all(self, after=None):
        """(cursor, record, what leaves it out: "", "option" or "blocked", whether the caller has a name, whether it has a transcript)"""
        name = self.people.lookup(strict=bool(self.skip.by_name())) if self.people else lambda _h: None
        with closing(readonly(self.o["db"], "the voicemail store (macOS 26 or newer)")) as c:
            for r in c.execute("SELECT m.Z_PK, %s FROM ZSTOREDMESSAGE m WHERE m.Z_PK > ? AND m.ZDATECREATED IS NOT NULL ORDER BY m.Z_PK" % pick(
                    columns(c, "ZSTOREDMESSAGE"), "m", "ZDATECREATED", "ZDATEDELETED", "ZDATEMODIFIED", "ZDURATION", "ZFROM", "ZMAILBOXTYPE",
                    "ZMAILBOXTYPEV2", "ZPROVIDER", "ZRECORDUUID", "ZTRANSCRIPT"), (int(after or 0),)):
                box = r["ZMAILBOXTYPE"] if r["ZMAILBOXTYPEV2"] is None or r["ZMAILBOXTYPEV2"] < 0 else r["ZMAILBOXTYPEV2"]
                if r["ZDATEDELETED"] or box == DELETED:      # nothing but the time is left of it
                    continue
                caller = tidy(r["ZFROM"])
                who = name(caller)
                seconds = r["ZDATECREATED"] + APPLE
                without = "blocked" if box == BLOCKED else "option" if self.skip.hit(caller, who) or self.early(seconds) else ""
                facetime = "FaceTime" in str(r["ZPROVIDER"] or "")
                words = transcript(r["ZTRANSCRIPT"])
                lines = ["%s left on %s%s" % ("FaceTime message" if facetime else "voicemail", self.moment(seconds),
                                              ", %d s long" % round(r["ZDURATION"]) if r["ZDURATION"] else "")]
                if caller and who:
                    lines.append("number: " + caller)
                lines.append(words or "(no transcript)")
                uid = r["ZRECORDUUID"]
                yield str(r["Z_PK"]), {
                    "id": uid.hex() if isinstance(uid, bytes) else "voicemail-%d" % r["Z_PK"], "type": "voicemail",
                    "title": ": ".join(filter(None, ["Voicemail from " + (who or caller or "an unknown number"), opening(words)])),
                    "text": "\n".join(lines), "when": self.day(seconds),
                    "updated": self.stamp(max(seconds, (r["ZDATEMODIFIED"] or 0) + APPLE))}, without, bool(who), bool(words)

    def changes(self, since=None, limit=100):
        """With keep_expired, what is left out is named at the end of every list, not only of one that starts from nothing: a
        caller can be blocked later, or the contacts get the name that `skip` gives."""
        out = super().changes(since, limit)
        if self.o["keep_expired"]:
            out["deleted"] = [] if out["more"] else self.without()
        return out

    def without(self):
        """The voicemails that `skip` or `start` leaves out, and those of blocked callers."""
        return [r["id"] for _row, r, without, _named, _words in self._all() if without]

    def coverage(self):
        """From which day on, how many have no transcript, how many callers have no name, and how many the options leave out."""
        rows = list(self._all())
        here = [(r["when"], named, words) for _row, r, without, named, words in rows if not without]
        return {"from": min((day for day, _n, _w in here), default=None), "without_text": sum(not w for _d, _n, w in here),
                "unnamed": sum(not n for _d, n, _w in here), "left_out": sum(x[2] == "option" for x in rows)}


def connector(options):
    return Voicemails(options)


if __name__ == "__main__":
    sys.exit(run(connector, __doc__.splitlines()[0]))
