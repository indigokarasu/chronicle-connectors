"""What the connectors in this folder share: options, paging, search, names, and leaving people out.

A connector answers to Chronicle's connector interface, version 1:
https://github.com/indigokarasu/chronicle-agent-context-and-memory/blob/main/docs/connectors.md
Nothing here imports Chronicle, so every connector also runs by itself, from a shell.

Every store is opened read-only. Standard library only, Python 3.9 or newer.
"""
import argparse
import glob
import hashlib
import heapq
import itertools
import json
import os
import re
import sqlite3
import sys
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

VERSION = "1.0.0"
APPLE = 978307200               # Apple counts seconds from 2001-01-01
PART = 30_000                   # characters in one record: Chronicle indexes the first 48 passages of up to 900 each
MISSING = object()


class OptionError(ValueError):
    pass


# ------------------------------------------------------------------ reading

def readonly(path, what):
    """A database that cannot be written through this connection."""
    path = Path(str(path)).expanduser()
    if not path.is_file():
        raise FileNotFoundError("%s is not there" % what)
    c = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=30)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA query_only=1")
    return c


def columns(c, table):
    """Apple adds and drops columns between releases: ask before naming one."""
    return {r[1] for r in c.execute('PRAGMA table_info("%s")' % table)}


def pick(have, alias, *names):
    """SELECT list entries for columns that may be absent: those read as NULL."""
    return ", ".join("%s.%s" % (alias, n) if n in have else "NULL AS %s" % n for n in names)


def tidy(s):
    """One line of text without the invisible characters and placeholders that apps put in messages."""
    return " ".join(re.sub(r"[\u034f\u200b-\u200f\u2007\u2060\u2066-\u2069\u202a-\u202e\ufeff\ufffc\ufffd\u00ad\u00a0]+", " ", str(s or "")).split())


def tidy_lines(s):
    """The same for a longer text: line breaks stay, runs of empty lines do not."""
    lines = [tidy(x) for x in re.split(r"\r\n|\r|\n", str(s or ""))]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def cut(lines, size=PART):
    """[(number of its first line, text)]: lines packed into texts of at most `size` characters. Only a line
    that is longer by itself is cut in the middle."""
    out, now, n, first = [], [], 0, 0
    for i, line in enumerate(lines):
        if now and n + len(line) + 1 > size:
            out.append((first, "\n".join(now)))
            now, n = [], 0
        while len(line) > size:
            out.append((i, line[:size]))
            line = line[size:]
        if not now:
            first = i
        now.append(line)
        n += len(line) + 1
    return out + [(first, "\n".join(now))] if now else out


def parts(lines, size=PART):
    return [text for _first, text in cut(lines, size)]


def part_id(rid, i):
    """Part 0 keeps the plain id, so a text that grows does not rename its first record."""
    return rid if not i else "%s#%03d" % (rid, i + 1)


def short_hash(*what):
    return hashlib.sha256("\x00".join(str(w) for w in what).encode("utf-8", "replace")).hexdigest()[:16]


# ------------------------------------------------------------------ people

def key(v):
    """What makes two ways of writing a person or a name the same: the end of a phone number,
    an address in lower case, or the words of a name."""
    v = tidy(v).casefold()
    if "@" in v:
        return v
    d = re.sub(r"\D", "", v)
    return d[-10:] if len(d) >= 7 and not re.search(r"[^\W\d_]", v) else v


def whole(v, option, low, high):
    """An option that is a whole number."""
    if isinstance(v, bool) or not isinstance(v, int) or not low <= v <= high:
        raise OptionError("%s is a number from %d to %d" % (option, low, high))
    return v


class Skip:
    """The people, chats, folders or labels that an option names. Nothing about them leaves the connector."""

    def __init__(self, entries, option):
        if isinstance(entries, str) or not isinstance(entries, (list, tuple)) or not all(isinstance(e, str) and e.strip() for e in entries):
            raise OptionError("%s must be a list of names" % option)
        self.option, self.keys = option, {key(e) for e in entries}

    def __bool__(self):
        return bool(self.keys)

    def hit(self, *values):
        return any(v and key(v) in self.keys for v in values)

    def by_name(self):
        """Entries that only a contact's or a chat's name can match."""
        return {k for k in self.keys if "@" not in k and not k.isdigit()}

    def unknown(self, values):
        """How many entries match none of these: a misspelt one would let through what it should keep out."""
        return len(self.keys - {key(v) for v in values if v})


class People:
    """Names for numbers and addresses, from the Mac's own contacts."""

    def __init__(self, folder):
        self.folder, self.cached = Path(str(folder)).expanduser(), (None, {})

    def _files(self):
        return sorted(glob.glob(glob.escape(str(self.folder)) + "/**/AddressBook-v22.abcddb", recursive=True))

    def book(self):
        if self.folder.exists():
            os.listdir(self.folder)          # glob would call a folder we may not read an empty one
        files, stamp = self._files(), []
        for f in files:
            for p in (f, f + "-wal"):
                stamp.append((p, os.stat(p).st_mtime_ns) if os.path.exists(p) else (p, 0))
        if self.cached[0] == stamp:
            return self.cached[1]
        out = {}
        for f in files:
            with closing(readonly(f, "the address book")) as c:
                full = {r[0]: tidy(" ".join(x for x in r[1:3] if x)) or tidy(r[3]) or tidy(r[4]) for r in c.execute(
                    "SELECT Z_PK, ZFIRSTNAME, ZLASTNAME, ZORGANIZATION, ZNICKNAME FROM ZABCDRECORD")}
                for sql in ("SELECT ZOWNER, ZFULLNUMBER FROM ZABCDPHONENUMBER", "SELECT ZOWNER, ZADDRESS FROM ZABCDEMAILADDRESS"):
                    for owner, v in c.execute(sql):
                        if v and full.get(owner):
                            out.setdefault(key(v), full[owner])
        self.cached = (stamp, out)
        return out

    def lookup(self, strict):
        """handle -> name or None. `strict`: somebody has to be left out by name, so not knowing the names is an error."""
        try:
            book = self.book()
        except (OSError, sqlite3.Error):
            if strict:
                raise
            book = {}
        return lambda handle: book.get(key(handle)) if handle else None


# ------------------------------------------------------------------ the interface

class Source:
    """One store. A subclass names itself and its options and writes `walk`."""

    NAME, TITLE, ABOUT, TYPES = "", "", "", []
    OPTIONS = {}                 # name: default
    COMMON = {"start": "", "timezone": ""}

    def __init__(self, options):
        known = {**self.COMMON, **self.OPTIONS}
        extra = sorted(set(options or {}) - set(known))
        if extra:                # a misspelt `skip` must never pass in silence
            raise OptionError("unknown option %s (known: %s)" % (", ".join(extra), ", ".join(sorted(known))))
        self.o = {**known, **(options or {})}
        if self.o["start"] and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(self.o["start"])):
            raise OptionError("start is a day, such as 2024-01-31")
        self.zone = None         # None is the computer's own zone
        if self.o["timezone"]:
            from zoneinfo import ZoneInfo
            try:
                self.zone = ZoneInfo(self.o["timezone"])
            except Exception:
                raise OptionError("timezone %r is not known on this computer" % self.o["timezone"])
        self.setup()

    def setup(self):
        pass

    def walk(self, after, trouble):
        """(cursor, record) for everything there is, in the order of the cursors, starting after `after`.

        `trouble` is a list: put something in it when a part of the store could not be read."""
        raise NotImplementedError

    def newest(self):
        """The day of the newest thing in the store, and a sentence for the reader or ''."""
        days = [(r.get("updated") or r.get("when") or "")[:10] for _c, r in self.walk(None, [])]
        return max(days, default=""), ""

    # -- time

    def at(self, seconds):
        return datetime.fromtimestamp(seconds, self.zone)

    def day(self, seconds):
        return self.at(seconds).strftime("%Y-%m-%d")

    def stamp(self, seconds):
        return datetime.fromtimestamp(seconds, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    def begins(self, day):
        """The first second of a day here."""
        return datetime.fromisoformat(day).replace(tzinfo=self.zone).timestamp()

    def early(self, seconds):
        return bool(self.o["start"]) and self.day(seconds) < self.o["start"]

    # -- the methods Chronicle calls

    def describe(self):
        return {"interface": 1, "name": self.NAME, "version": VERSION, "title": self.TITLE, "about": self.ABOUT,
                "record_types": self.TYPES, "supports": ["describe", "health", "get", "search", "changes"]}

    def health(self):
        try:
            as_of, note = self.newest()
        except FileNotFoundError as e:
            return {"ok": False, "detail": str(e)}
        except (PermissionError, sqlite3.DatabaseError) as e:
            return {"ok": False, "detail": "it could not be opened (%s). On a Mac, the program that runs this needs Full Disk Access" % type(e).__name__}
        return {"ok": True, **({"as_of": as_of} if as_of else {}), "detail": note or "read-only"}

    def get(self, id):
        return next((r for _c, r in self.walk(None, []) if r["id"] == id), None)

    def search(self, query, limit=20, type=None):
        words = list(dict.fromkeys(w for w in re.findall(r"\w+", str(query).casefold()) if len(w) > 1))[:8]
        if not words or (type and type not in self.TYPES):
            return []

        def scored():
            for n, (_c, r) in enumerate(self.walk(None, [])):
                if type and r["type"] != type:
                    continue
                title, text = (r.get("title") or "").casefold(), (r.get("text") or "").casefold()
                hits = sum((w in title) * 2 + (w in text) for w in words if w in title or w in text)
                if hits:
                    yield sum(w in title or w in text for w in words), hits, r.get("when") or "", -n, r
        return [x[-1] for x in heapq.nlargest(max(1, int(limit)), scored(), key=lambda x: x[:4])]

    def changes(self, since=None, limit=100):
        """The whole list every time, so that what is gone here also goes from memory.

        With `keep_expired`, only what is new since the last time: what the store threw away stays in memory. The
        cursor then begins with a mark of the options. After a change to them, `skip` above all, one whole list
        follows, or something that is now to be left out would stay."""
        trouble, limit, keep = [], max(1, int(limit)), bool(self.o.get("keep_expired"))
        mark, whole, after = short_hash(json.dumps(self.o, sort_keys=True, default=str))[:8], not keep, since or None
        if keep and since:
            whole = since[:8] != mark or since[8:9] == "!"
            after = (since[9:] or None) if since[:8] == mark else None
        got = list(itertools.islice(self.walk(after, trouble), limit + 1))
        more, got = len(got) > limit, got[:limit]
        at = got[-1][0] if got else after or ""
        out = {"records": [r for _c, r in got], "deleted": [], "more": more}
        if whole:
            out.update(full=True, next=(mark + "!" + at if keep else at) if more else None)
        else:
            out["next"] = mark + ":" + at
        if trouble:
            out["partial"] = True
        return {k: v for k, v in out.items() if v is not None}


class ChatDays(Source):
    """A messenger: one record per chat and day. A single message says too little to be found by its meaning.

    A subclass writes `chats(c)` -> {number: (key, title, everyone's names and addresses)}, leaving out what
    `skip` names, and `messages(c, chats, begin)` -> (seconds, chat number, message number, who, text) by time."""

    COMMON = {**Source.COMMON, "skip": []}

    def setup(self):
        self.skip = Skip(self.o["skip"], "skip")

    def open(self):
        raise NotImplementedError

    def chats(self, c):
        raise NotImplementedError

    def messages(self, c, chats, begin):
        raise NotImplementedError

    def last(self, c, chats):
        """Seconds of the newest message in these chats, or None."""
        raise NotImplementedError

    def walk(self, after, trouble):
        first = max(after[:10] if after else "", self.o["start"] or "")
        with closing(self.open()) as c:
            chats, _names = self.chats(c)
            rows = self.messages(c, chats, self.begins(first) if first else 0)
            for day, group in itertools.groupby(rows, key=lambda m: self.day(m[0])):
                talk = {}
                for seconds, chat, number, who, text in group:
                    k, title, _who = chats[chat]
                    d = talk.setdefault(k, {"title": title, "lines": [], "seen": set(), "last": 0})
                    if number not in d["seen"]:              # one message can hang in two threads with one person
                        d["seen"].add(number)
                        d["lines"].append("%s: %s" % (who, text))
                        d["last"] = max(d["last"], seconds)
                out = []
                for k, d in talk.items():
                    rid = "%s:%s" % (day, short_hash(k))
                    pieces = parts(d["lines"])
                    for i, text in enumerate(pieces):
                        out.append({"id": part_id(rid, i), "type": "conversation", "title": d["title"], "text": text,
                                    "when": day, "updated": self.stamp(d["last"]), **({"group": rid} if len(pieces) > 1 else {})})
                for r in sorted(out, key=lambda r: r["id"]):
                    if not after or r["id"] > after:
                        yield r["id"], r

    def get(self, id):
        m = re.fullmatch(r"([12]\d{3}-\d{2}-\d{2}):[0-9a-f]{16}(#\d{3})?", str(id))
        try:
            self.begins(m.group(1) if m else "")
        except (ValueError, OverflowError):      # not a day
            m = None
        if m:
            for at, r in self.walk(m.group(1), []):
                if at == id:
                    return r
                if at[:10] > m.group(1):
                    break
        return None

    def newest(self):
        with closing(self.open()) as c:
            chats, names = self.chats(c)
            last = self.last(c, chats)
        lost = self.skip.unknown(names)
        return self.day(last) if last else "", "%d of the names under skip match no chat" % lost if lost else ""


def run(make, about):
    """The connector from a shell: a method, its arguments as JSON, and the options as JSON."""
    ap = argparse.ArgumentParser(description=about)
    ap.add_argument("method", choices=["describe", "health", "get", "search", "changes"])
    ap.add_argument("arguments", nargs="?", default="{}", help='a JSON object, such as {"query": "..."}, {"id": "..."} or {"limit": 5}')
    ap.add_argument("--options", default="{}", help="the connector's options, as a JSON object")
    a = ap.parse_args()
    try:
        out = getattr(make(json.loads(a.options)), a.method)(**json.loads(a.arguments))
    except (OSError, ValueError, TypeError, sqlite3.Error) as e:
        print("error: %s" % e, file=sys.stderr)
        return 1
    print(json.dumps(out, indent=1, ensure_ascii=False))
    return 0
