#!/usr/bin/env python3
"""Voicemails as a connector: the ones the Phone app on a Mac shows, with Apple's transcripts.

One record per voicemail or FaceTime message: from whom, when, how long, and what was said when Apple wrote a
transcript. Deleted and blocked ones are left out. It needs macOS 26 or newer, where the Phone app came to the Mac.
A transcript is a machine's guess: names and numbers in it can be wrong.

Options:
    db        the message store; default where the Phone app keeps it
    contacts  the folder of the Mac's contacts, for names; "" for none
    skip      people to leave out: a name, number or address
    start     leave out everything before this day, such as "2024-01-31"
    timezone  the zone that days are counted in, such as "Europe/Berlin"; default the computer's
"""
import plistlib
import sys
from contextlib import closing
from pathlib import Path

if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.append(str(Path(__file__).resolve().parent))

from connector_common import APPLE, People, Skip, Source, columns, pick, readonly, run, tidy  # noqa: E402

BLOCKED, DELETED = 1, 2          # the mailbox a message is in; 0 is the inbox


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


class Voicemails(Source):
    NAME, TITLE, TYPES = "voicemails", "Voicemails", ["voicemail"]
    ABOUT = "Voicemails and FaceTime messages left for the person, with a transcript where Apple made one."
    OPTIONS = {"db": "~/Library/Group Containers/group.com.apple.FaceTime/com.apple.facetimemessagestored/Data Store/FaceTimeMessageStore-local.sqlitedb",
               "contacts": "~/Library/Application Support/AddressBook", "skip": []}

    def setup(self):
        self.skip = Skip(self.o["skip"], "skip")
        self.people = People(self.o["contacts"]) if self.o["contacts"] else None

    def walk(self, after, trouble):
        name = self.people.lookup(strict=bool(self.skip.by_name())) if self.people else lambda _h: None
        with closing(readonly(self.o["db"], "the voicemail store (macOS 26 or newer)")) as c:
            for r in c.execute("SELECT m.Z_PK, %s FROM ZSTOREDMESSAGE m WHERE m.Z_PK > ? AND m.ZDATECREATED IS NOT NULL ORDER BY m.Z_PK" % pick(
                    columns(c, "ZSTOREDMESSAGE"), "m", "ZDATECREATED", "ZDATEDELETED", "ZDATEMODIFIED", "ZDURATION", "ZFROM", "ZMAILBOXTYPE",
                    "ZMAILBOXTYPEV2", "ZPROVIDER", "ZRECORDUUID", "ZTRANSCRIPT"), (int(after or 0),)):
                box = r["ZMAILBOXTYPE"] if r["ZMAILBOXTYPEV2"] is None or r["ZMAILBOXTYPEV2"] < 0 else r["ZMAILBOXTYPEV2"]
                caller = tidy(r["ZFROM"])
                who = name(caller)
                seconds = r["ZDATECREATED"] + APPLE
                if r["ZDATEDELETED"] or box in (BLOCKED, DELETED) or self.skip.hit(caller, who) or self.early(seconds):
                    continue
                facetime = "FaceTime" in str(r["ZPROVIDER"] or "")
                words = transcript(r["ZTRANSCRIPT"])
                lines = ["%s left on %s%s" % ("FaceTime message" if facetime else "voicemail", self.at(seconds).strftime("%A %Y-%m-%d at %H:%M"),
                                              ", %d s long" % round(r["ZDURATION"]) if r["ZDURATION"] else "")]
                if caller and who:
                    lines.append("number: " + caller)
                lines.append(words or "(no transcript)")
                uid = r["ZRECORDUUID"]
                yield str(r["Z_PK"]), {
                    "id": uid.hex() if isinstance(uid, bytes) else "voicemail-%d" % r["Z_PK"], "type": "voicemail",
                    "title": "Voicemail from " + (who or caller or "an unknown number"), "text": "\n".join(lines),
                    "when": self.day(seconds), "updated": self.stamp(max(seconds, (r["ZDATEMODIFIED"] or 0) + APPLE))}


def connector(options):
    return Voicemails(options)


if __name__ == "__main__":
    sys.exit(run(connector, __doc__.splitlines()[0]))
