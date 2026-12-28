#!/usr/bin/env python3
"""Google Keep as a connector: notes and lists, from a Google Takeout download or from a local copy.

One record per note, with the days it was written and last changed. Of a list, what is still open and what is done stand
apart. A saved link brings the title and the description of its page. Notes in the trash are left out.

Google has no Keep API for personal accounts, so this file does not sign in anywhere. It reads one of:
    folder   an unpacked Takeout download, or its zip (takeout.google.com, choose Keep). It is a snapshot: replace it
             to bring the notes up to date. Takeout can make a new one every two months by itself. It holds no words
             of pictures. This was written from descriptions of the format: no real download has been read yet
    db       a SQLite copy that a sync tool of yours keeps. It needs a table `notes` with note_id, title, content and
             updated_at, and may have created_at, labels (names with commas), web_link, archived and trashed. In
             content, a line such as "[ ] milk" or "[x] bread" is an item of a list. These columns make notes easier to
             find, when your tool can fill them:
                 links          the links of the note, as JSON: [{"url": "...", "title": "...", "description": "..."}]
                 pictures       how many pictures and drawings the note has
                 picture_text   the words Google has read in them, with an empty line between two pictures
                 edited_at      when a person last changed the note. updated_at often moves without that, for all notes
                                at once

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

BULK = 30                        # this many notes changed on one day: a relabel or an import, not news about each note
LINE = 300                       # items of a list are joined up to this length: each line says whether they are done
ABOUT_PAGE = 300                 # characters kept of what a page says about itself
WORDLESS = "(a picture without words)"
ITEM = re.compile(r"(?:[-*] )?\[([ xX]?)\](?: |$)(.*)")


def checklist(items):
    """The lines for (done, text) pairs: what is still open first, then what is done."""
    out = []
    for label, wanted in (("still open", False), ("done", True)):
        line = ""
        for text in (t for done, t in items if t and bool(done) == wanted):
            if line and len(line) + len(text) > LINE:
                out.append(line)
                line = ""
            line = "%s; %s" % (line, text) if line else "%s: %s" % (label, text)
        out += [line] if line else []
    return out


def with_lists(text):
    """A text in which each run of lines such as "[ ] milk" is written as `checklist` does. A line right below an item
    belongs to it."""
    out, items = [], []
    for line in [*text.split("\n"), ""]:
        m = ITEM.match(line)
        if m:
            items.append((m.group(1).strip(), m.group(2).strip()))
        elif items and line:
            items[-1] = (items[-1][0], ("%s %s" % (items[-1][1], line)).strip())
        else:
            out += [*checklist(items), line]
            items = []
    return "\n".join(out).strip()


def bare(url):
    """An address without what may differ between two ways of writing it."""
    return re.sub(r"^https?://(www\.)?|/$", "", tidy(url).casefold())


def link_list(v):
    """The links of a note as a list of dicts, whatever the column holds."""
    try:
        v = json.loads(v) if isinstance(v, (str, bytes)) else v
    except ValueError:
        return []
    return [x for x in v if isinstance(x, dict) and x.get("url")] if isinstance(v, list) else []


class Keep(Source):
    NAME, TITLE, TYPES = "keep", "Keep notes", ["note"]
    ABOUT = "Notes and lists from Google Keep, one record per note."
    OPTIONS = {"folder": "", "db": "", "skip_labels": [], "skip_archived": False}
    SUGGEST = {"by_date": True}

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
                text = "\n".join(checklist([(i.get("isChecked"), tidy(i.get("text"))) for i in n["listContent"]]))
            rid = "%d" % round((made or edited) * 1e6)       # Takeout gives no id; the moment a note was made is its own
            seen[rid] += 1
            yield {"id": rid if seen[rid] == 1 else "%s-%d" % (rid, seen[rid]), "title": n.get("title"), "text": text, "links": link_list(n.get("annotations")),
                   "labels": [tidy(x.get("name")) for x in n.get("labels") or []], "made": made, "edited": edited or made,
                   "gone": n.get("isTrashed"), "archived": n.get("isArchived"), "picture": bool(n.get("attachments")), "seen": ""}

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
                                                               "web_link", "archived", "trashed", "links", "pictures", "picture_text", "edited_at")):
                yield {"id": str(r["note_id"]), "title": r["title"], "text": with_lists(tidy_lines(r["content"])), "links": link_list(r["links"]),
                       "labels": [tidy(x) for x in str(r["labels"] or "").split(",") if tidy(x)], "made": self._seconds(r["created_at"]),
                       "edited": next(filter(None, (self._seconds(r[k]) for k in ("edited_at", "updated_at", "created_at"))), 0),
                       "gone": r["trashed"], "archived": r["archived"], "link": r["web_link"],
                       "picture": bool(r["pictures"] or r["picture_text"]), "seen": tidy_lines(r["picture_text"])}

    def _notes(self, trouble):
        every = list(self._copy() if self.o["db"] else self._takeout(trouble))
        kept = [n for n in every if not n["gone"] and not self.skip.hit(*n["labels"]) and not (self.o["skip_archived"] and n["archived"])
                and not (n["edited"] and self.early(n["edited"]))]
        return every, kept

    # -- the records

    @staticmethod
    def _pages(n, title):
        """(title, lines) for a note with links: what their pages are called and what they say about themselves. A note
        that is nothing but one link takes the title of the page."""
        lines, only = [], not title and len(n["links"]) == 1 and not re.sub(r"https?://\S+", "", n["text"]).strip()
        there = {bare(u) for u in re.findall(r"https?://\S+", n["text"])}
        for x in n["links"]:
            url, name, about = tidy(x["url"]), tidy(x.get("title")), tidy(x.get("description"))[:ABOUT_PAGE].strip()
            if bare(name) == bare(url):
                name = ""
            title = title or (name if only else "")
            told = [w for w in (name, about) if w and w not in title and w not in n["text"]]
            if len(told) == 2 and (told[1] in told[0] or told[0] in told[1]):
                told = [max(told, key=len)]
            line = " ".join([*(w if w[-1] in ".!?" else w + "." for w in told), *([] if bare(url) in there else [url])])
            lines += ["link: " + line] if line else []
        return title, lines

    def _days(self, n, busy):
        """(the day of the note, the days in words)"""
        if not n["edited"]:
            return None, []
        edited, made = self.day(n["edited"]), self.day(n["made"]) if n["made"] else None
        if made and (edited in busy or edited <= made):
            return made if edited in busy else edited, ["(written %s)" % self._named(n["made"])]
        return edited, ["(%slast changed %s)" % ("written %s, " % self._named(n["made"]) if made else "", self._named(n["edited"]))]

    def _named(self, seconds):
        return self.moment(seconds).split(",")[0]

    def walk(self, after, trouble):
        _every, notes = self._notes(trouble)
        busy = {d for d, n in Counter(self.day(n["edited"]) for n in notes if n["edited"]).items() if n >= BULK}
        out = []
        for n in notes:
            title, pages = self._pages(n, tidy(n["title"]))
            seen = ["in the picture: " + tidy(p) for p in n["seen"].split("\n\n") if p]
            if not (n["text"] or pages or seen):
                if not (title or n["picture"]):
                    continue
                if n["picture"]:
                    title, seen = title or WORDLESS, [WORDLESS] if title else []
            when, days = self._days(n, busy)
            head = ["labels: " + ", ".join(n["labels"])] if n["labels"] else []
            pieces = parts([*head, *(n["text"].split("\n") if n["text"] else []), *pages, *seen, *days]) or [""]
            for i, text in enumerate(pieces):
                r = {"id": part_id(n["id"], i), "type": "note", "title": title, "text": text.strip(), "when": when,
                     "updated": self.stamp(n["edited"]) if n["edited"] else None, "group": n["id"] if len(pieces) > 1 else None}
                if re.match(r"https?://\S+$", str(n.get("link") or "")):
                    r["link"] = n["link"]
                out.append({k: v for k, v in r.items() if v})
        for r in sorted(out, key=lambda r: r["id"]):
            if not after or r["id"] > after:
                yield r["id"], r

    def coverage(self):
        every, notes = self._notes([])
        first = min((n["made"] or n["edited"] for n in notes if n["made"] or n["edited"]), default=0)
        return {"from": self.day(first) if first else None, "without_text": sum(not (n["text"] or n["links"] or n["seen"]) for n in notes),
                "left_out": sum(not n["gone"] for n in every) - len(notes) or None}

    def newest(self):
        every, notes = self._notes([])
        lost = self.skip.unknown(x for n in every for x in n["labels"])
        return self.day(max(n["edited"] for n in notes)) if notes else "", "%d of the names under skip_labels match no label" % lost if lost else ""


def connector(options):
    return Keep(options)


if __name__ == "__main__":
    sys.exit(run(connector, __doc__.splitlines()[0]))
