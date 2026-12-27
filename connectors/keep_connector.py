#!/usr/bin/env python3
"""Google Keep as a connector: notes and lists, from a Google Takeout download or from a local copy.

One record per note. Notes in the trash are left out. A picture counts only through the note's title and text.

Google has no Keep API for personal accounts, so this file does not sign in anywhere. It reads one of:
    folder   an unpacked Takeout download, or its zip (takeout.google.com, choose Keep). It is a snapshot: replace it
             to bring the notes up to date. Takeout can make a new one every two months by itself
    db       a SQLite copy that a sync tool of yours keeps. It needs a table `notes` with note_id, title, content and
             updated_at, and may have created_at, labels (names with commas), web_link, archived and trashed

Options besides those:
    skip_labels     leave out notes with one of these labels
    skip_archived   true to leave out archived notes
    start           leave out notes last edited before this day, such as "2024-01-31"
    timezone        the zone that days are counted in, such as "Europe/Berlin"; default the computer's
"""
import json
import re
import sys
import zipfile
from collections import Counter
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.append(str(Path(__file__).resolve().parent))

from connector_common import OptionError, Skip, Source, columns, part_id, parts, pick, readonly, run, tidy, tidy_lines  # noqa: E402

BULK = 100                       # this many notes edited on one day: a relabel or an import, not news about each note


class Keep(Source):
    NAME, TITLE, TYPES = "keep", "Keep notes", ["note"]
    ABOUT = "Notes and lists from Google Keep, one record per note."
    OPTIONS = {"folder": "", "db": "", "skip_labels": [], "skip_archived": False}

    def setup(self):
        self.skip = Skip(self.o["skip_labels"], "skip_labels")
        if bool(self.o["folder"]) == bool(self.o["db"]):
            raise OptionError("give folder (a Takeout download) or db (a local copy), one of the two")

    # -- the two places

    def _files(self, trouble):
        """Every note of a Takeout download, as its own JSON."""
        at = Path(self.o["folder"]).expanduser()
        if not at.exists():
            raise FileNotFoundError("the Keep download is not there")
        if at.is_file():
            with zipfile.ZipFile(at) as z:
                for n in sorted(z.namelist()):
                    if n.endswith(".json"):
                        yield n, z.read(n)
        else:
            for p in sorted(at.rglob("*.json")):
                try:
                    yield str(p), p.read_bytes()
                except OSError:
                    trouble.append(p)

    def _takeout(self, trouble):
        seen = Counter()
        for name, raw in self._files(trouble):
            try:
                n = json.loads(raw)
            except ValueError:
                trouble.append(name)
                continue
            if not isinstance(n, dict) or not ("textContent" in n or "listContent" in n or "userEditedTimestampUsec" in n):
                continue                                     # another product's file in the same download
            made, edited = (int(n.get(k) or 0) / 1e6 for k in ("createdTimestampUsec", "userEditedTimestampUsec"))
            text = tidy_lines(n.get("textContent"))
            if n.get("listContent"):
                text = "\n".join("[%s] %s" % ("x" if i.get("isChecked") else " ", tidy(i.get("text"))) for i in n["listContent"])
            links = ["%s %s" % (tidy(a.get("title")), a.get("url") or "") for a in n.get("annotations") or [] if a.get("url") and a["url"] not in text]
            rid = "%d" % round((made or edited) * 1e6)       # Takeout gives no id; the moment a note was made is its own
            seen[rid] += 1
            yield {"id": rid if seen[rid] == 1 else "%s-%d" % (rid, seen[rid]), "title": n.get("title"), "text": "\n".join([text, *links]).strip(),
                   "labels": [tidy(x.get("name")) for x in n.get("labels") or []], "made": made, "edited": edited or made,
                   "gone": n.get("isTrashed"), "archived": n.get("isArchived"), "picture": bool(n.get("attachments"))}

    @staticmethod
    def _seconds(v):
        try:
            d = datetime.fromisoformat(str(v).strip().replace("Z", "+00:00"))
            return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).timestamp()
        except ValueError:
            return 0

    def _copy(self):
        with closing(readonly(self.o["db"], "the copy of the notes")) as c:
            have = columns(c, "notes")
            for r in c.execute("SELECT %s FROM notes n" % pick(have, "n", "note_id", "title", "content", "labels", "created_at", "updated_at",
                                                               "web_link", "archived", "trashed")):
                yield {"id": str(r["note_id"]), "title": r["title"], "text": tidy_lines(r["content"]),
                       "labels": [tidy(x) for x in str(r["labels"] or "").split(",") if tidy(x)], "made": self._seconds(r["created_at"]),
                       "edited": self._seconds(r["updated_at"]) or self._seconds(r["created_at"]), "gone": r["trashed"],
                       "archived": r["archived"], "link": r["web_link"], "picture": False}

    def _notes(self, trouble):
        every = list(self._copy() if self.o["db"] else self._takeout(trouble))
        kept = [n for n in every if not n["gone"] and not self.skip.hit(*n["labels"]) and not (self.o["skip_archived"] and n["archived"])
                and not (n["edited"] and self.early(n["edited"]))]
        return every, kept

    # -- the records

    def walk(self, after, trouble):
        _every, notes = self._notes(trouble)
        busy = {d for d, n in Counter(self.day(n["edited"]) for n in notes if n["edited"]).items() if n >= BULK}
        out = []
        for n in notes:
            title = tidy(n["title"])
            if not title and not n["text"]:
                if not n["picture"]:
                    continue
                title = "(a picture without words)"
            when = self.day(n["edited"]) if n["edited"] else None
            if when in busy and n["made"]:
                when = self.day(n["made"])
            head = ["labels: " + ", ".join(n["labels"])] if n["labels"] else []
            pieces = parts(head + n["text"].split("\n")) if n["text"] or head else [""]
            for i, text in enumerate(pieces):
                r = {"id": part_id(n["id"], i), "type": "note", "title": title, "text": text.strip(), "when": when,
                     "updated": self.stamp(n["edited"]) if n["edited"] else None, "group": n["id"] if len(pieces) > 1 else None}
                if re.match(r"https?://\S+$", str(n.get("link") or "")):
                    r["link"] = n["link"]
                out.append({k: v for k, v in r.items() if v})
        for r in sorted(out, key=lambda r: r["id"]):
            if not after or r["id"] > after:
                yield r["id"], r

    def newest(self):
        every, notes = self._notes([])
        lost = self.skip.unknown(x for n in every for x in n["labels"])
        return self.day(max(n["edited"] for n in notes)) if notes else "", "%d of the names under skip_labels match no label" % lost if lost else ""


def connector(options):
    return Keep(options)


if __name__ == "__main__":
    sys.exit(run(connector, __doc__.splitlines()[0]))
