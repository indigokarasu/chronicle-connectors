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
import time
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

VERSION = "1.1.0"
APPLE = 978307200               # Apple counts seconds from 2001-01-01
PART = 30_000                   # characters in one record: Chronicle indexes the first 48 passages of up to 900 each
WATCH = 1000                    # how many records that may still change a cursor remembers
DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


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


class Files:
    """What was read from files, for as long as they stay the same. It lives in memory: a connector writes nothing.

        text = self.files.read(path, body_of)          # body_of(path) runs only when size or time of change is new
        self.files.only(paths)                         # now and then: forget the files that are gone

    What comes back is the kept object itself: do not change it. When what you keep depends on an option, make one
    `Files` per connector, in `setup`. A reading that raises is not kept."""

    def __init__(self):
        self.known = {}

    def read(self, path, how, part=""):
        """`part` tells apart several things read from one file, such as the members of a zip."""
        st, k = os.stat(path), (str(path), part)
        stamp, old = (st.st_mtime_ns, st.st_size), self.known.get(k)
        if old and old[0] == stamp:
            return old[1]
        got = how(path)
        self.known[k] = (stamp, got)         # the stamp from before the reading: a change meanwhile is read next time
        return got

    def only(self, paths):
        wanted = {str(p) for p in paths}
        self.known = {k: v for k, v in list(self.known.items()) if k[0] in wanted}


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
    """One store. A subclass names itself and its options and writes `walk`.

    It may also set SUGGEST, and write `coverage`, `settled` and, with KEEP, `without`."""

    NAME, TITLE, ABOUT, TYPES = "", "", "", []
    OPTIONS = {}                 # name: default
    LATER = ()                   # options that came after the first release of a source with KEEP: see `mark`
    KEEP = "keep_expired"        # the option, if the source has it, that keeps in memory what the store threw away
    SUGGEST = {}                 # how Chronicle should treat the source where its config says nothing. Any of by_date, cards,
    #                              one_per_title (true or false), demote (a pattern), passages (1 to 1000), min_keep (0 to 1), stale_days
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

    def coverage(self):
        """How complete the source is, for `health`: "from" (its first day) and whole numbers "cut", "without_text",
        "unnamed", "left_out". Only what applies."""
        return {}

    def settled(self, record):
        """With KEEP on: False while this record may still change, such as a voicemail whose transcript is not there
        yet. It and what comes after it are then compared again at each refresh, and listed again when they changed.
        It has to become True with time, or the source never stops looking back."""
        return True

    def without(self):
        """With KEEP on: the ids of what is in the store now and is left out by an option. Memory may hold it from before
        `skip` was set, and a source that keeps things takes nothing away unless it is told to. A source with KEEP and an
        option that leaves something out has to write this."""
        return []

    # -- time

    def at(self, seconds):
        return datetime.fromtimestamp(seconds, self.zone)

    def day(self, seconds):
        return self.at(seconds).strftime("%Y-%m-%d")

    def stamp(self, seconds):
        return datetime.fromtimestamp(seconds, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    def clock(self, seconds):
        """9:00 AM"""
        t = self.at(seconds)
        return "%d:%02d %s" % (t.hour % 12 or 12, t.minute, "PM" if t.hour >= 12 else "AM")

    def moment(self, seconds):
        """Tuesday 2027-01-05, 9:00 AM: a time as people ask for it, so that a search by words or meaning finds it."""
        return "%s %s, %s" % (DAYS[self.at(seconds).weekday()], self.day(seconds), self.clock(seconds))

    def span(self, begin, end=None):
        """Tuesday 2027-01-05, 9:00 AM to 10:30 AM, with the second day named too when it is another one."""
        if end is None or end <= begin:
            return self.moment(begin)
        return "%s to %s" % (self.moment(begin), self.clock(end) if self.day(begin) == self.day(end) else self.moment(end))

    def begins(self, day):
        """The first second of a day here."""
        return datetime.fromisoformat(day).replace(tzinfo=self.zone).timestamp()

    def early(self, seconds):
        return bool(self.o["start"]) and self.day(seconds) < self.o["start"]

    # -- the methods Chronicle calls

    def describe(self):
        return {"interface": 1, "name": self.NAME, "version": VERSION, "title": self.TITLE, "about": self.ABOUT,
                "record_types": self.TYPES, "supports": ["describe", "health", "get", "search", "changes"],
                **({"suggest": dict(self.SUGGEST)} if self.SUGGEST else {})}

    def health(self):
        try:
            as_of, note = self.newest()
            covers = {k: v for k, v in self.coverage().items() if v is not None and v != ""}
        except FileNotFoundError as e:
            return {"ok": False, "detail": str(e)}
        except (PermissionError, sqlite3.DatabaseError) as e:
            return {"ok": False, "detail": "it could not be opened (%s). On a Mac, the program that runs this needs Full Disk Access" % type(e).__name__}
        return {"ok": True, **({"as_of": as_of} if as_of else {}), "detail": note or "read-only",
                **({"coverage": covers} if covers else {})}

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

    def mark(self):
        """Eight letters that stand for the options. A cursor of a source with KEEP begins with them.

        A new option would change them for everyone who updates this file, and what has expired would go. So an option
        in LATER counts only once somebody sets it."""
        first = {**self.COMMON, **self.OPTIONS}
        told = {k: v for k, v in self.o.items() if k not in self.LATER or v != first[k]}
        return short_hash(json.dumps(told, sort_keys=True, default=str))[:8]

    def changes(self, since=None, limit=100):
        """The whole list every time, so that what is gone here also goes from memory.

        With KEEP on, only what is new since the last time: what the store threw away stays in memory. The cursor then
        begins with a mark of the options. After a change to them, `skip` above all, one whole list follows, or
        something that is now to be left out would stay. A list that starts from nothing names what `without` gives, for
        the same reason.

        After KEEP is switched off, the cursor from before means nothing to `walk`: the whole list follows."""
        trouble, limit, keep = [], max(1, int(limit)), bool(self.o.get(self.KEEP))
        if since and not keep and self.KEEP in self.o and re.match(r"[0-9a-f]{8}[!:?]", since):
            since = None
        mark, whole, after = self.mark() if keep else "", not keep, since or None
        if keep and since:
            whole = since[:8] != mark or since[8:9] == "!"
            after = (since[8:] if since[8:9] == "?" else since[9:] or None) if since[:8] == mark else None
        if keep and not whole:
            out = self._news(mark, after, limit, trouble)
        else:
            got = list(itertools.islice(self.walk(after, trouble), limit + 1))
            more, got = len(got) > limit, got[:limit]
            at = got[-1][0] if got else after or ""
            out = {"records": [r for _c, r in got], "deleted": [], "more": more, "full": True,
                   "next": (mark + "!" + at if keep else at) if more else None}
        if keep and not since:
            out["deleted"] = list(self.without())
        if trouble:
            out["partial"] = True
        return {k: v for k, v in out.items() if v is not None}

    def _news(self, mark, after, limit, trouble):
        """What is new or changed since the cursor. It holds the point up to which every record is settled and, while
        there are records after it, a fingerprint of each: mark:point or mark?[point, {cursor: fingerprint}]."""
        known = {}
        if after and after[0] == "?":
            after, known = json.loads(after[1:])
        point, watch, ahead, got, more = after or "", {}, dict(known), [], False
        for at, r in self.walk(after or None, trouble):
            final = not watch and self.settled(r)
            now = "" if final and at not in known else short_hash(json.dumps(r, sort_keys=True))
            if not now or known.get(at) != now:
                if len(got) == limit:
                    more = True
                    break
                got.append(r)
            ahead.pop(at, None)
            if final:
                point = at
            else:
                watch[at] = now
        if more:
            watch.update(ahead)                  # the next page gets to these
        for at in list(watch)[:-WATCH]:          # a cursor has to stay small: the oldest count as settled
            point = at
            del watch[at]
        return {"records": got, "deleted": [], "more": more, "next": "%s?%s" % (mark, json.dumps([point, watch])) if watch else "%s:%s" % (mark, point)}


class ChatDays(Source):
    """A messenger: one record per chat and day. A single message says too little to be found by its meaning.

    A subclass writes `chats(c)` -> {number: (key, title, everyone's names and addresses)}, leaving out what
    `skip` names, and `messages(c, chats, begin)` -> (seconds, chat number, message number, who, text) by time."""

    COMMON = {**Source.COMMON, "skip": []}
    PAUSE = 0                    # seconds: how far a message may be from the time above it. "(Tuesday 2027-01-05, from 9:00 AM)" opens
    #                              each day, "(3:40 PM)" follows a silence, or a talk, of that length. 0: no such lines
    STRETCH = 400                # characters after which the time is said again, if it is another: a passage of a day should show one
    LATE = 7                     # days in which messages may still arrive for a day that is over

    def setup(self):
        self.skip = Skip(self.o["skip"], "skip")

    def joined(self, chat):
        """A name that several chats share, such as one person's number and mail address: their records of one day then
        count as one search result. `chat` is what `chats` gave for it. "" for a chat on its own."""
        return ""

    def settled(self, record):
        return record["when"] < self.day(time.time() - self.LATE * 86400)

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
                    d = talk.setdefault(k, {"title": title, "lines": [], "seen": set(), "last": 0, "told": 0, "since": 0,
                                            "with": self.joined(chats[chat])})
                    if number not in d["seen"]:              # one message can hang in two threads with one person
                        d["seen"].add(number)
                        line = "%s: %s" % (who, text)
                        if self.PAUSE and (seconds - d["told"] >= self.PAUSE or (
                                d["since"] >= self.STRETCH and self.clock(seconds) != self.clock(d["told"]))):
                            # Chronicle shows the first line of a day above its later passages too: hence "from"
                            d["lines"].append("(%s)" % (self.clock(seconds) if d["lines"] else self.moment(seconds).replace(", ", ", from ")))
                            d["told"], d["since"] = seconds, 0
                        d["lines"].append(line)
                        d["since"] += len(line)
                        d["last"] = max(d["last"], seconds)
                out = []
                for k, d in talk.items():
                    rid = "%s:%s" % (day, short_hash(k))
                    pieces = parts(d["lines"])
                    group = "%s:%s" % (day, short_hash("joined", d["with"])) if d["with"] else rid if len(pieces) > 1 else ""
                    for i, text in enumerate(pieces):
                        out.append({"id": part_id(rid, i), "type": "conversation", "title": d["title"], "text": text,
                                    "when": day, "updated": self.stamp(d["last"]), **({"group": group} if group else {})})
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
