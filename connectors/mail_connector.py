#!/usr/bin/env python3
"""Mail as a connector: what the Mail app keeps on this Mac, and mail in files (mbox, Maildir) on any computer.

One record per mail, with who sent it, to whom, when, the names of attached files, and its text without the quoted
replies. Mails of one conversation count as one search result. A mail that is in several places is one record. A mail
that the Mail app has not downloaded yet has no text, unless one of the files has it.

mbox is what a Google Takeout download of Gmail, Thunderbird, and many mail servers use. Unpack a download first: a
zip is not read. Mail is only read here. Nothing signs in anywhere.

A direct `search` looks at subjects and people. The texts are found through Chronicle's own search, after a refresh.

Options:
    folder        the Mail app's folder; default the newest version under ~/Library/Mail, if there is one. false leaves
                  the Mail app out
    mbox          an mbox file, or a folder with any number of them in it, or a list of such
    maildir       a Maildir, or a folder with any number of them in it, or a list of such
    skip          people whose mail to leave out: an address, a name, or "@example.com" for everyone there
    skip_folders  mailboxes and labels to leave out, such as ["Private"]; a mail that is also in another folder is
                  left out too
    ignore        folders whose copies do not count; default Trash, Junk, Spam, Drafts and their other names
    accounts      only these: the address of each account, as mail to it is addressed. Default all
    text_chars    how much of a mail's text to keep (6000)
    start         leave out everything before this day, such as "2024-01-31", and mail without a date
    timezone      the zone that days are counted in, such as "Europe/Berlin"; default the computer's
"""
import bisect
import calendar
import collections
import csv
import email
import email.policy
import functools
import html
import itertools
import json
import os
import re
import stat
import sys
import threading
import time
import zlib
from contextlib import closing
from email.errors import MessageError
from email.header import decode_header
from email.utils import getaddresses, parsedate_tz
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import unquote

if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.append(str(Path(__file__).resolve().parent))

from connector_common import (PART, Files, OptionError, Skip, Source, columns, pick, readonly, run, short_hash, tidy,  # noqa: E402
                              tidy_lines, whole)

IGNORE = ["Trash", "Deleted Messages", "Deleted Items", "Bin", "Junk", "Junk E-mail", "Junk Email", "Spam", "Bulk Mail",
          "Drafts", "Outbox", "SendLater", "Unsent Messages",
          # the same in other languages, as Gmail and mail programs name them
          "Papierkorb", "Gelöschte Elemente", "Entwürfe", "Corbeille", "Brouillons", "Papelera", "Borradores", "Cestino", "Bozze",
          "Lixeira", "Rascunhos", "Prullenbak", "Concepten"]
SENT = {"sent", "sent mail", "sent messages", "sent items", "gesendet", "gesendete elemente", "messages envoyés", "enviados", "posta inviata",
        "inviati", "e-mails enviados", "verzonden", "verzonden items"}
STATES = {"unread", "opened", "important", "starred", "archived"}          # labels in a Google download that say nothing of the place
TO, CC, BCC, FROM, SENDER, GOT = range(6)        # the first three as in Mail's own recipients.type; GOT: the mailbox it was delivered to
HEADERS = ((FROM, "From"), (SENDER, "Sender"), (TO, "To"), (CC, "Cc"), (BCC, "Bcc"), (GOT, "Delivered-To"), (GOT, "X-Original-To"),
           (GOT, "Envelope-To"))
MEGA = 1 << 20
LARGEST = 64 * MEGA              # of one mail in a file: more than any mail service passes on
AGAIN = 60                       # seconds after which a direct read looks for new mail files again


# ------------------------------------------------------------------ one mail

def folder_name(url):
    """The path of a mailbox as Mail shows it: imap://account/%5BGmail%5D/Sent%20Mail -> [Gmail]/Sent Mail"""
    return unquote(re.sub(r"^[a-z]+://[^/]*/?", "", str(url or "")))


def names_of(path):
    """A folder answers to its whole path and to its last part."""
    return [path, path.rsplit("/", 1)[-1]]


def plain(source):
    """HTML as text: a line break where the page has one, nothing of its styles or quoted replies."""
    s = re.sub(r"(?is)<(style|script|head|title)\b.*?</\1\s*>|<!--.*?-->", " ", source)
    s = re.sub(r"(?is)<blockquote\b.*?</blockquote\s*>", " ", s)
    s = re.sub(r"(?i)<(br|/p|/div|/tr|/li|/h[1-6])\b[^>]*>", "\n", s)
    s = re.sub(r"(?i)</?(a|b|i|u|em|strong|span|font|small|sup|sub|code)\b[^>]*>", "", s)       # these break no word
    return html.unescape(re.sub(r"(?s)<[^>]+>", " ", s))


def unquoted(text):
    """A mail's own words: without `>` lines and the line that introduces them."""
    text = "\n".join(x for x in text.split("\n") if not x.lstrip().startswith(">"))
    text = re.sub(r"(?m)^(On|Am|Le|El|Il)\b[^\n]{8,200}(\n[^\n]{0,80})?\b(wrote|schrieb|a écrit|escribió|ha scritto)\s?[^\n]{0,60}:\s*$", "", text)
    return re.split(r"(?m)^-{2,} ?Original Message ?-{2,}\s*$", text)[0]


def light(raw):
    """A mail without the contents of the files in it, which nobody reads here: a long one is taken apart much faster."""
    out, at = [], 0
    for m in re.finditer(rb"(?im)^content-transfer-encoding:[ \t]*base64", raw):
        if m.start() < at:
            continue
        head = re.compile(rb"\r?\n\r?\n").search(raw, m.end())
        if not head:
            break
        if re.search(rb"(?im)^content-type:\s*text/", raw[max(at, raw.rfind(b"\n--", at, m.start())):head.end()]):
            continue
        out.append(raw[at:head.end()])
        at = raw.find(b"\n--", head.end())           # base64 has no dash
        if at < 0:
            return b"".join(out)
    return b"".join([*out, raw[at:]])


def content(part):
    """The characters of a text part. Many old mails name no encoding, or one that does not exist."""
    raw, charset = part.get_payload(decode=True) or b"", part.get_content_charset() or "ascii"
    if charset not in ("ascii", "us-ascii"):
        try:
            return raw.decode(charset, "replace")
        except LookupError:
            pass
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("cp1252", "replace")


def text_of(msg):
    short = ""
    for kind in ("plain", "html"):
        try:
            part = msg.get_body((kind,))
            text = content(part) if part else ""
        except (KeyError, LookupError, ValueError, AttributeError, TypeError):       # a broken mail
            text = ""
        text = tidy_lines(unquoted(tidy_lines(plain(text[:MEGA]) if kind == "html" else text)))
        if len(text) > 20 or (text and kind == "html"):
            return text
        short = short or text                # "Yes, seven is fine": unless the page beside it says more
    return short


def attached(msg):
    """The names of the files that came with a mail, without the pictures that belong to its page and signatures."""
    out = []
    for part in msg.walk():
        try:
            name, kind = tidy(part.get_filename()), part.get_content_type()
            inside = part["Content-ID"] and part.get_content_disposition() != "attachment"
        except (KeyError, LookupError, ValueError, AttributeError, TypeError):
            continue
        if name and not (kind.startswith("image/") and inside) and not re.search(r"(pkcs7|pgp)-signature$", kind) and name not in out:
            out.append(name[:120])
    return out


DOCUMENT = re.compile(r"(?i)\.(pdf|docx?|xlsx?|pptx?|odt|ods|odp|rtf|csv|ics|zip|pages|numbers|key)$")


def bulk(msg, files):
    """Whether a mail went to a mailing list, as newsletters do. One that brings a document does not count: the shop that
    sends an invoice often has the same line in it."""
    def says(k):
        try:
            return str(msg[k] or "").strip().lower()
        except (KeyError, LookupError, ValueError, AttributeError, TypeError):
            return ""
    if any(DOCUMENT.search(f) for f in files):
        return False
    return bool(says("List-Unsubscribe") or says("List-Id") or says("Precedence") in ("bulk", "list", "junk"))


def message_id(value):
    """A Message-ID as eight bytes in letters: what the same mail has in common wherever it lies. "" without one."""
    value = tidy(value).strip("<> ")
    return "m" + short_hash(value) if value else ""


class Remembering(email.policy.EmailPolicy):
    """Python takes a header apart again each time somebody asks for it, which is most of the work on a mail."""

    def header_fetch_parse(self, name, value):
        return taken_apart(name, value)


taken_apart = functools.lru_cache(64)(email.policy.default.header_fetch_parse)
QUICK = Remembering()


def letter(raw, chars):
    """What a record needs of a whole mail, packed small: many thousands of these stay in memory."""
    msg = email.message_from_bytes(light(raw), policy=QUICK)
    files = attached(msg)
    try:
        own = message_id(str(msg["Message-ID"] or ""))
    except (KeyError, LookupError, ValueError, AttributeError, TypeError, IndexError):
        own = ""
    return zlib.compress(json.dumps([text_of(msg)[:chars], files, bulk(msg, files), own]).encode(), 1)


def opened(packed):
    return json.loads(zlib.decompress(packed))


def emlx(path):
    """The mail in one of the Mail app's own files: a byte count, the mail, and Mail's notes."""
    with open(path, "rb") as f:
        size = int(f.readline().strip() or 0)
        return f.read(size)


# ------------------------------------------------------------------ headers

def words(value):
    """A header with its encoded words written out."""
    try:
        return "".join(p if isinstance(p, str) else said(p, cs) for p, cs in decode_header(str(value or "")))
    except (MessageError, ValueError):
        return str(value or "")


def said(some, charset):
    try:
        return some.decode(charset or "ascii", "replace")
    except LookupError:                      # a charset that nobody knows
        return some.decode("utf-8", "replace")


def persons(value):
    """[(address, name)] of a header. An address that stands in a broken one counts too, or `skip` would miss it."""
    value = re.sub(r"\s+", " ", str(value or ""))
    try:
        got = [(tidy(a), tidy(words(n))) for n, a in getaddresses([value])]
    except (ValueError, IndexError, TypeError):
        got = []
    got = [(a, n) for a, n in got if "@" in a or n or (a and " " not in a)]
    have = {a.lower() for a, _n in got}
    more = re.findall(r"[^\s<>,;:\"'()\[\]=?]+@[\w.-]*\w", value)
    return got + [(a, "") for a in dict.fromkeys(more) if a.lower() not in have and not any(a.lower() in n.lower() for _a, n in got)]


def seconds(value):
    """A mail's date in seconds, or None. One without a zone counts as UTC, so that it is the same on every computer."""
    try:
        t = parsedate_tz(str(value or ""))
        return sane(calendar.timegm((*t[:6], 0, 1, 0)) - (t[9] or 0))
    except (TypeError, ValueError, IndexError, OverflowError):
        return None


def sane(at):
    return int(at) if at is not None and 315532800 <= at < 4102444800 else None          # 1980 to 2100


MONTHS = b"Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
DATED = re.compile(rb"\b(" + b"|".join(MONTHS) + rb") +(\d{1,2}) +(\d{1,2}):(\d\d)(?::(\d\d))?(?: +([+-]\d{4}|[A-Z]{1,5}))? +(\d{4})(?: +([+-]\d{4}))?\s*$")
OPENS = re.compile(rb"From ([^\r\n]{0,400})\r?\n(?=>?From |[!-9;-~]{1,200}:)")


def noted(line):
    """The time in the line that opens a mail in an mbox file, or None."""
    m = DATED.search(line)
    if not m:
        return None
    zone = (m[8] or m[6] or b"").decode()
    off = (int(zone[1:3]) * 3600 + int(zone[3:5]) * 60) * (-1 if zone[0] == "-" else 1) if re.fullmatch(r"[+-]\d{4}", zone) else 0
    try:
        return sane(calendar.timegm((int(m[7]), MONTHS.index(m[1]) + 1, int(m[2]), int(m[3]), int(m[4]), int(m[5] or 0), 0, 1, 0)) - off)
    except ValueError:
        return None


def places(f):
    """(where its opening line begins, where the mail begins, the opening line) for each mail in an mbox file, which is
    read in pieces, however long it is.

    A line "From ..." opens a mail when a header follows and it either ends in a date or has nothing in it and an empty
    line before it. So "From here on ..." in a letter opens none, also in a file whose writer did not mark such lines."""
    data, base, i, end = b"\n" + f.read(4 * MEGA), -1, 0, False
    while True:
        i = data.find(b"\nFrom ", i)
        if not end and (i < 0 or len(data) - i < 1000):          # the line may go on in the next piece
            more, stay = f.read(4 * MEGA), max(0, (i if i >= 0 else len(data) - 6) - 2)
            end = not more
            data, base, i = data[stay:] + more, base + stay, (i - stay if i >= 0 else 0)
            continue
        if i < 0:
            return
        m = OPENS.match(data, i + 1)
        if m and (DATED.search(m[1]) or (m[1].strip() in (b"", b"-") and (base + i < 0 or data[max(0, i - 2):i].endswith((b"\n", b"\n\r"))))):
            yield base + i + 1, base + m.end(), m[1]
        i += 5


def named(text):
    """A folder's name on disk as people know it: servers write "Entw&APw-rfe" for "Entwürfe"."""
    def one(m):
        try:
            return ("+" + m[1].replace(",", "/") + "-").encode("ascii").decode("utf-7") if m[1] else "&"
        except (UnicodeError, ValueError):
            return m[0]
    return re.sub(r"&([A-Za-z0-9+,]*)-", one, text).encode("utf-8", "replace").decode("utf-8")       # a name on disk can be no text at all


Entry = collections.namedtuple("Entry", "id at title people sent ref thread refs path start size")


class MailFiles:
    """Mail in mbox files and Maildirs: where each mail is and what its headers say. Its text is read when somebody wants it.

    What was read stays in memory as long as the file stays the same."""

    def __init__(self, source):
        self.source, self.roots = source, []
        for option in ("mbox", "maildir"):
            v = source.o[option]
            v = [v] if isinstance(v, str) and v else v or []
            if not isinstance(v, (list, tuple)) or not all(isinstance(p, str) and p.strip() for p in v):
                raise OptionError("%s must be a path or a list of paths" % option)
            self.roots += [(option, Path(p).expanduser()) for p in v]
        self.known, self.letters, self.same = {}, {}, {}
        self.view = None

    def _listed(self, trouble):
        """{file: (what it is, which of the roots it belongs to, its folder's name)}"""
        out = {}
        for n, (option, root) in enumerate(self.roots):
            if not root.exists():
                raise FileNotFoundError("one of the places under %s is not there" % option)
            before = len(out)
            for path, folder in (self._mboxes if option == "mbox" else self._maildirs)(root, trouble):
                out.setdefault(path, (option, n, folder))
            if len(out) == before and not trouble:
                raise FileNotFoundError("there is no %s in one of the places under %s. A download has to be unpacked first" %
                                        ("mbox file" if option == "mbox" else "Maildir with mail", option))
        return out

    def _mboxes(self, root, trouble):
        for d, _dirs, names in os.walk(root, onerror=trouble.append) if root.is_dir() else [(str(root.parent), [], [root.name])]:
            for n in sorted(names):
                path = os.path.join(d, n)
                try:
                    st = os.stat(path)
                    if not stat.S_ISREG(st.st_mode) or not st.st_size:
                        continue
                    if (st.st_mtime_ns, st.st_size) != self.known.get(path, (None,))[0]:
                        with open(path, "rb") as f:
                            if f.read(5) != b"From ":
                                continue
                except OSError:
                    trouble.append(path)
                    continue
                parts = [re.sub(r"(?i)\.(mbox|mbx|sbd)$", "", named(p)) for p in (Path(path).relative_to(root).parts or (n,))]
                yield path, "/".join(parts[:-1] if len(parts) > 1 and parts[-1] == "mbox" else parts)

    def _maildirs(self, root, trouble):
        for d, dirs, _names in os.walk(root, onerror=trouble.append):
            boxes = [b for b in ("cur", "new") if b in dirs]
            if not boxes:
                continue
            dirs[:] = [x for x in dirs if x not in ("cur", "new", "tmp")]
            folder = "/".join(x for p in Path(d).relative_to(root).parts for x in (named(p).strip(".").split(".") if p.startswith(".") else [named(p)])) or "INBOX"
            for b in boxes:
                try:
                    names = sorted(os.listdir(os.path.join(d, b)))
                except OSError as e:
                    trouble.append(e)
                    continue
                for n in names:
                    flags = re.search(r"[:;!]2,([A-Za-z]*)$", n)
                    if not n.startswith(".") and not (flags and set(flags[1]) & {"T", "D"}):       # in the trash, or a draft
                        yield os.path.join(d, b, n), folder

    def look(self, trouble):
        """What there is now. Only files that are new or have changed are read."""
        files, known, news = self._listed(trouble), {}, False
        for path, (option, root, folder) in files.items():
            try:
                st = os.stat(path)
                stamp, old = (st.st_mtime_ns, st.st_size), self.known.get(path)
                if old and old[0] == stamp:
                    known[path] = old
                    continue
                with open(path, "rb") as f:
                    known[path] = (stamp, list(self._mbox(f, path, st.st_size, folder) if option == "mbox" else self._one(f, path, st.st_size, folder)))
                news = True
            except OSError:                  # moved since the folder was listed, or not readable just now
                trouble.append(path)
        if news or self.view is None or set(known) != set(self.known):
            self.known = known
            self.view = self._together(files, known)
            self.letters = {k: v for k, v in self.letters.items() if k in self.view.mails}
        return self.view

    def _head(self, f, start, size):
        f.seek(start)
        raw = f.read(min(size, 1 << 14))
        if len(raw) < size and not re.search(rb"\r?\n\r?\n", raw):
            raw += f.read(min(size, MEGA) - len(raw))
        return re.split(rb"\r?\n\r?\n", raw, maxsplit=1)[0]

    def _mbox(self, f, path, size, folder):
        found = list(places(f))
        for (_from, start, line), nxt in zip(found, [p[0] for p in found[1:]] + [size]):
            r = self._mail(self._head(f, start, nxt - start), noted(line), folder, path, start, nxt - start)
            if r:
                yield r

    def _one(self, f, path, size, folder):
        r = self._mail(self._head(f, 0, size), None, folder, path, 0, size)
        return [r] if r else []

    def _mail(self, head, at, folder, path, start, size):
        """(its id, the entry or None when every copy of it has to stay out, its folders), or None for a copy that does not count"""
        s = self.source
        try:
            msg = email.message_from_string(head.decode("utf-8"))
        except UnicodeDecodeError:
            msg = email.message_from_string(head.decode("latin-1"))
        try:
            labels = [tidy(x) for x in next(csv.reader([tidy(words(msg.get("X-Gmail-Labels")))], skipinitialspace=True), [])]
        except csv.Error:
            labels = tidy(words(msg.get("X-Gmail-Labels"))).split(",")
        folders = [folder, *filter(None, labels)]
        title, people = tidy(words(msg.get("Subject"))), []
        for kind, name in HEADERS:
            for v in msg.get_all(name, []):
                people += [(kind, *self.same.setdefault(p, p)) for p in persons(v)]
        people = tuple(self.same.setdefault(p, p) for p in dict.fromkeys(people))
        when, came = seconds(msg.get("Date")), at or seconds(str(msg.get("Received") or "").rsplit(";", 1)[-1])
        if when is None or (came and when > came + 2 * 86400):       # a clock that ran wrong
            when = came
        rid = message_id(msg.get("Message-ID")) or "m" + short_hash("no id", when, title, *(p[1].lower() for p in people if p[0] == FROM))
        if s.skip_folders and any(s.skip_folders.hit(*names_of(p), *p.split("/")) for p in folders):
            return rid, None, folders
        if any(s._blocked(a, n) for _k, a, n in people):
            return rid, None, folders
        state = re.search(r"^[0-9a-fA-F]{4}$", str(msg.get("X-Mozilla-Status") or "").strip())
        if any(s.ignore.hit(p, *p.split("/")) for p in folders) or (state and int(state[0], 16) & 8) or set(str(msg.get("X-Status") or "")) & {"D", "T"} \
                or title.startswith("DON'T DELETE THIS MESSAGE"):    # deleted but still in the file, a draft, or a server's own note
            return None
        if s.o["start"] and (when is None or s.early(when)):
            return None
        refs = re.findall(r"<([^<>\s]+)>", "%s %s" % (msg.get("References") or "", msg.get("In-Reply-To") or ""))
        thread = tidy(msg.get("X-GM-THRID"))
        refs = tuple(message_id(x) for x in dict.fromkeys([*refs[:1], *refs[-1:]]))
        ref = ", ".join(x for x in labels if x and x.lower() not in STATES and not x.lower().startswith("category ")) or folder
        return rid, Entry(rid, when, title, people, any(p.rsplit("/", 1)[-1].casefold() in SENT for p in folders), self.same.setdefault(ref[:500], ref[:500]),
                          "thread-" + (thread or (refs[0] if refs else rid)), refs, path, start, size), folders

    def _together(self, files, known):
        """One entry per mail, from all the files."""
        mails, out, sent, folders, accounts = {}, set(), set(), set(), set()
        counted = collections.defaultdict(lambda: collections.defaultdict(set))      # root: address: who writes to it
        times, all_from, sent_from, total = collections.Counter(), collections.Counter(), collections.Counter(), collections.Counter()
        want = self.source.accounts
        for path in sorted(known):
            for rid, e, names in known[path][1]:
                folders.update(names)
                if e is None:
                    out.add(rid)
                    continue
                if want:
                    here = {a.lower() for _k, a, _n in e.people if want.hit(a)}
                    if not here:
                        continue
                    accounts |= here
                if e.sent:
                    sent.add(rid)
                mails.setdefault(rid, e)
        for rid in out:
            mails.pop(rid, None)
        for rid, e in mails.items():
            who = next((a.lower() for k, a, _n in e.people if k == FROM), "")
            all_from[who] += 1
            sent_from[who] += rid in sent
            if rid not in sent:
                n = files[e.path][1]
                total[n] += 1
                for a in {a.lower() for k, a, _n in e.people if k in (TO, CC, GOT)}:
                    counted[n][a].add(who)
                    times[n, a] += 1
        own = {a for a, n in sent_from.items() if a and 2 * n > all_from[a]} | {a for n in total for a in most(times, counted[n], total[n], n)}
        order = sorted(("m%010d%s" % (e.at or 0, rid), rid) for rid, e in mails.items())
        return SimpleNamespace(mails=mails, out=out, sent=sent, folders=folders, accounts=accounts, own=own, order=order)

    def letter(self, e):
        """The text and so on of one mail. A file that has changed since `look` is an OSError."""
        old = self.letters.get(e.id)
        if old and old[0] == e.size:
            return opened(old[1])
        with open(e.path, "rb") as f:
            st = os.fstat(f.fileno())
            if e.path in self.known and (st.st_mtime_ns, st.st_size) != self.known[e.path][0]:
                raise OSError("the file has changed")
            f.seek(e.start)
            raw = f.read(min(e.size, LARGEST))
        got = letter(re.sub(rb"(?m)^>(>*From )", rb"\1", raw), self.source.o["text_chars"])
        self.letters[e.id] = (e.size, got)
        return opened(got)


def most(times, writers, total, n):
    """The address that most mail to a mailbox goes to, if there is one: it gets a quarter of it, and not from one person only."""
    best = max(writers, key=lambda a: (times[n, a], a), default=None)
    return [best] if best and 4 * times[n, best] >= total and len(writers[best]) > 1 else []


# ------------------------------------------------------------------ the connector

class Mail(Source):
    NAME, TITLE, TYPES = "mail", "Mail", ["mail"]
    ABOUT = "Mail from the Mail app on this Mac or from mail files: one record per mail, with sender, recipients, date, names of attached files and text."
    OPTIONS = {"folder": "", "mbox": [], "maildir": [], "skip": [], "skip_folders": [], "ignore": IGNORE, "accounts": [], "text_chars": 6000}
    SUGGEST = {"by_date": True, "demote": r"(?m)^bulk: mailing list$"}

    def setup(self):
        self.skip, self.skip_folders = Skip(self.o["skip"], "skip"), Skip(self.o["skip_folders"], "skip_folders")
        self.ignore, self.accounts = Skip(self.o["ignore"], "ignore"), Skip(self.o["accounts"], "accounts")
        whole(self.o["text_chars"], "text_chars", 0, PART)
        self.other = MailFiles(self)
        if self.o["folder"] is not False and not isinstance(self.o["folder"], (str, Path)):
            raise OptionError("folder is a path, or false to leave the Mail app out")
        if self.o["folder"] is False and not self.other.roots:
            raise OptionError("with folder false, name mail files in mbox or maildir")
        self.letters, self.now, self.lock = Files(), None, threading.Lock()

    def root(self):
        """The Mail app's folder, or None when only mail files are read."""
        if self.o["folder"] is False:
            return None
        if self.o["folder"]:
            return Path(self.o["folder"]).expanduser()
        home = Path("~/Library/Mail").expanduser()
        found = [n for n in os.listdir(home) if re.fullmatch(r"V\d+", n)] if home.exists() else []       # one we may not read is an error
        if found:
            return home / max(found, key=lambda n: int(n[1:]))
        if self.other.roots:
            return None
        raise FileNotFoundError("the Mail folder is not there. Mail files can be named in mbox or maildir")

    def _db(self):
        return readonly(self.root() / "MailData" / "Envelope Index", "Mail's index")

    # -- what there is

    def _look(self, trouble):
        """The files of the mails, the mails in files, and which of those the Mail app has too."""
        with self.lock:
            now = SimpleNamespace(files={}, other=None, own=set(), mails={}, order=[], names={}, at=time.monotonic(), app=self.root() is not None)
            if self.other.roots:
                now.other = self.other.look(trouble)
                now.own |= now.other.own
            if now.app:
                now.files = self._scan(trouble)
                self.letters.only(now.files.values())
                with closing(self._db()) as c:
                    now.own |= self._own(c)
                    if columns(c, "attachments"):
                        for n, name in c.execute("SELECT message, name FROM attachments ORDER BY ROWID"):
                            if DOCUMENT.search(name or ""):          # a picture there is often a part of the page
                                now.names.setdefault(n, []).append(tidy(name)[:120])
                    if now.other:                # Message-ID: the conversation it is in, or None when it has to stay out
                        for mid, copies, _people, _boxes in self._mails(c, now, tell=now.mails):
                            now.mails[self._id(copies, now)] = copies[0]["talk"] or 0
            elif self.accounts and now.other:
                self._all_there(now.other.accounts)
            if now.other:
                now.order = [x for x in now.other.order if x[1] not in now.mails]
            self.now = now
            return now

    def _ready(self):
        """For a direct read: what the last look saw, unless that was a while ago."""
        now = self.now
        return now if now and time.monotonic() - now.at < AGAIN else self._look([])

    def _all_there(self, got):
        lost = len(self.accounts.keys - {a.lower() for a in got})
        if lost:
            raise OptionError("%d of the accounts in the options got no mail here" % lost)

    def _scan(self, trouble):
        """mail number -> its file. A folder that cannot be listed makes the reading a partial one."""
        found = {}
        for d, _dirs, names in os.walk(self.root(), onerror=trouble.append):
            for n in names:
                m = re.match(r"(\d+)(\.partial)?\.emlx$", n)
                if m:
                    found[int(m.group(1))] = os.path.join(d, n)
        return found

    def _boxes(self, c):
        """mailbox -> (its account's id, its path)"""
        return {r[0]: (re.sub(r"^[a-z]+://([^/]*).*$", r"\1", r[1] or ""), folder_name(r[1])) for r in c.execute("SELECT ROWID, url FROM mailboxes")}

    def _own(self, c):
        """The addresses of the accounts. Mail does not say, but most mail in an account goes to its address."""
        boxes, seen = self._boxes(c), collections.defaultdict(set)
        times, writers = collections.Counter(), collections.defaultdict(lambda: collections.defaultdict(set))
        for box, mid, sender, address in c.execute("SELECT m.mailbox, m.message_id, m.sender, a.address FROM messages m "
                                                   "JOIN recipients r ON r.message = m.ROWID JOIN addresses a ON a.ROWID = r.address"):
            account, path = boxes.get(box, ("", ""))
            if path.rsplit("/", 1)[-1].casefold() not in SENT and address:
                seen[account].add(mid)
                if sender not in writers[account][address.lower()]:
                    writers[account][address.lower()].add(sender)
                times[account, address.lower()] += 1
        return {a for n in seen for a in most(times, writers[n], len(seen[n]), n)}

    def _allowed(self, c, now):
        """The ids of the accounts to read, or None for all of them."""
        if not self.accounts:
            return None
        count = {}
        for account, address, n in c.execute(
                "SELECT substr(b.url, instr(b.url, '://') + 3), a.address, count(*) FROM recipients r JOIN messages m ON m.ROWID = r.message "
                "JOIN mailboxes b ON b.ROWID = m.mailbox JOIN addresses a ON a.ROWID = r.address GROUP BY m.mailbox, a.address"):
            if self.accounts.hit(address):
                k = account.split("/")[0]
                count.setdefault(address.lower(), {}).setdefault(k, 0)
                count[address.lower()][k] += n
        self._all_there([*count, *(now.other.accounts if now.other else ())])
        return {max(ids, key=ids.get) for ids in count.values()}     # the account that most mail to this address is in

    def _blocked(self, address, name):
        address = (address or "").lower()
        host = address.rsplit("@", 1)[-1]
        over = ["@" + ".".join(host.split(".")[i:]) for i in range(host.count("."))] if "." in host else ["@" + host]
        return self.skip.hit(address, name, *over)

    def _id(self, copies, now):
        """The Message-ID of a mail in the Mail app: from its index, or on an older Mac from the mail itself."""
        got = message_id(copies[0]["header"])
        return got or next((x[3] for x in [self._letter(copies, now, [])] if x), "") or "-%d" % copies[0]["message_id"]

    def _mails(self, c, now, more="", params=(), tell=None):
        """One mail after another by its number, each with all its copies, those left out already gone.

        `tell` gets the Message-IDs of those that have to stay out of the mail files too."""
        boxes, allowed = self._boxes(c), self._allowed(c, now)
        labels = {}
        if self.skip_folders and columns(c, "labels"):
            for m, b in c.execute("SELECT message_id, mailbox_id FROM labels"):
                labels.setdefault(m, []).append(b)
        have, out = columns(c, "messages"), now.other.out if now.other else ()
        head = ("g.message_id_header", "LEFT JOIN message_global_data g ON g.message_id = m.message_id") \
            if now.other and "message_id_header" in columns(c, "message_global_data") else ("NULL", "")
        rows = c.execute(
            "SELECT m.message_id, m.ROWID AS n, m.mailbox, m.date_received AS at, m.conversation_id AS talk, s.subject, a.address, a.comment AS name, %s AS header, %s "
            "FROM messages m LEFT JOIN subjects s ON s.ROWID = m.subject LEFT JOIN addresses a ON a.ROWID = m.sender %s "
            "WHERE coalesce(m.deleted, 0) = 0 %s ORDER BY m.message_id, m.ROWID" % (head[0], pick(have, "m", "subject_prefix", "type"), head[1], more), params)
        for mid, copies in itertools.groupby(rows, key=lambda r: r["message_id"]):
            copies = list(copies)
            paths = [boxes.get(b, ("", ""))[1] for r in copies for b in [r["mailbox"], *labels.get(r["n"], [])]]
            if self.skip_folders and any(self.skip_folders.hit(*names_of(p), *p.split("/")) for p in paths):
                if tell is not None:
                    tell[self._id(copies, now)] = None
                continue
            if out and self._id(copies, now) in out:
                continue
            copies = [r for r in copies if not self.ignore.hit(*names_of(boxes.get(r["mailbox"], ("", ""))[1])) and not r["type"]
                      and (allowed is None or boxes.get(r["mailbox"], ("", ""))[0] in allowed)]
            if not copies or not copies[0]["at"] or self.early(copies[0]["at"]):
                continue
            people = c.execute("SELECT r.type, a.address, a.comment FROM recipients r JOIN addresses a ON a.ROWID = r.address "
                               "WHERE r.message = ? ORDER BY r.type, r.position", (copies[0]["n"],)).fetchall() if self.skip or tell is None else []
            if self._blocked(copies[0]["address"], copies[0]["name"]) or any(self._blocked(p[1], p[2]) for p in people):
                if tell is not None:
                    tell[self._id(copies, now)] = None
                continue
            yield mid, copies, people, boxes

    # -- records

    def _record(self, id, title, at, people, got, sent, ref, group):
        """`people` as (kind, address, name), `got` as `letter` gives it."""
        def said(address, name):
            return "%s <%s>" % (tidy(name), address) if tidy(name) and address and tidy(name).lower() != address.lower() else address or tidy(name)
        text, files, listed, _id = got
        lines = ["From: " + (", ".join(filter(None, (said(a, n) for k, a, n in people if k == FROM))) or "unknown")]
        for kind, word in ((TO, "To"), (CC, "Cc")):
            who = [said(a, n) for k, a, n in people if k == kind]
            if who:
                lines.append("%s: %s" % (word, ", ".join(who[:8]) + (" and %d more" % (len(who) - 8) if len(who) > 8 else "")))
        if at is not None:
            lines.append("Date: " + self.moment(at))
        if files:
            lines.append("attached: " + ", ".join(files[:10]) + (" and %d more" % (len(files) - 10) if len(files) > 10 else ""))
        if sent:
            lines.append("sent by you")
        elif listed:                                 # high up: Chronicle looks for it in the first lines only
            lines.insert(1, "bulk: mailing list")
        r = {"id": id, "type": "mail", "title": title or "(no subject)", "text": "\n".join(lines) + ("\n\n" + text if text else ""),
             "when": self.day(at) if at is not None else "", "updated": self.stamp(at) if at is not None else "", "source_ref": ref, "group": group}
        return {k: v for k, v in r.items() if v}

    def _letter(self, copies, now, trouble):
        """What the Mail app has of a mail's own text. None when nothing could be read just now, [] when it has nothing."""
        best = []
        for r in copies:
            path = now.files.get(r["n"])
            if path:
                try:
                    got = opened(self.letters.read(path, lambda p: letter(emlx(p), self.o["text_chars"])))
                except OSError:                      # moved since the folder was listed, or not readable just now
                    trouble.append(path)
                    return None
                except ValueError:                   # not a mail file, and it will not become one
                    continue
                if got[0]:
                    return got
                best = best or got
        return best

    def _of_app(self, now, mid, copies, people, boxes, trouble):
        got = self._letter(copies, now, trouble)
        if got is None:                              # the record that is there already is better than half of one
            return None
        if not (got and got[0]) and now.other:       # not downloaded, but perhaps one of the files has it
            e = now.other.mails.get(self._id(copies, now))
            try:
                got = self.other.letter(e) if e else got
            except OSError:
                trouble.append(e.path)
                return None
        got = got or ["", [], False, ""]
        more = [x for r in copies for x in now.names.get(r["n"], []) if x not in got[1]]     # of files that are not downloaded
        if more:
            got = [got[0], [*got[1], *dict.fromkeys(more)], False, got[3]]
        r, paths = copies[0], [boxes.get(x["mailbox"], ("", ""))[1] for x in copies]
        sent = any(p.rsplit("/", 1)[-1].casefold() in SENT for p in paths) or (r["address"] or "").lower() in now.own
        return self._record(str(mid), tidy("%s%s" % (r["subject_prefix"] or "", r["subject"] or "")), r["at"],
                            [(FROM, r["address"], r["name"]), *map(tuple, people)], got, sent, paths[0],
                            "talk-%d" % r["talk"] if r["talk"] else "")

    def _of_files(self, now, e, trouble):
        try:
            got = self.other.letter(e)
        except OSError:
            trouble.append(e.path)
            return None
        who = next((a.lower() for k, a, _n in e.people if k == FROM), "")
        talk = next((now.mails[r] for r in e.refs if now.mails.get(r)), None)            # an answer to a mail in the Mail app
        return self._record(e.id, e.title, e.at, e.people, got, e.id in now.other.sent or who in now.own, e.ref, "talk-%d" % talk if talk else e.thread)

    def walk(self, after, trouble):
        now = self._look(trouble) if after is None or not self.now else self.now
        if now.app and not (after or "").startswith("m"):
            with closing(self._db()) as c:
                for mid, copies, people, boxes in self._mails(c, now, "AND m.message_id > ?" if after else "", (int(after),) if after else ()):
                    r = self._of_app(now, mid, copies, people, boxes, trouble)
                    if r:
                        yield r["id"], r
        for at, rid in itertools.islice(now.order, bisect.bisect_right(now.order, (after, "n")) if (after or "").startswith("m") else 0, None):
            r = self._of_files(now, now.other.mails[rid], trouble)
            if r:
                yield at, r

    def _some(self, now, more, params):
        with closing(self._db()) as c:
            return [r for r in (self._of_app(now, *m, []) for m in self._mails(c, now, more, params)) if r]

    def _direct(self, rid, now):
        """One mail from the files. When its file has changed since the last look, there is another look."""
        for again in (False, True):
            now = self._look([]) if again else now
            e = now.other.mails.get(rid) if now.other and rid not in now.mails else None
            r = self._of_files(now, e, []) if e else None
            if r or not e:
                return r
        return None

    def get(self, id):
        id, now = str(id), self._ready()
        if re.fullmatch(r"m[0-9a-f]{16}", id):
            return self._direct(id, now)
        if not now.app or not re.fullmatch(r"-?\d{1,19}", id):
            return None
        return next(iter(self._some(now, "AND m.message_id = ?", (int(id),))), None)

    def search(self, query, limit=20, type=None):
        asked = list(dict.fromkeys(w for w in re.findall(r"\w+", str(query).casefold()) if len(w) > 1))[:8]
        if not asked or type not in (None, "", "mail"):
            return []
        now, found = self._ready(), []

        def look(title, who, at, k):
            title, rest = title.casefold(), " ".join(tidy(x) for x in who).casefold()
            n = sum(w in title or w in rest for w in asked)
            if n:
                found.append((n, sum(w in title for w in asked), at or 0, k))
        if now.app:
            with closing(self._db()) as c:
                for mid, copies, people, _boxes in self._mails(c, now):
                    look(tidy(copies[0]["subject"]), [copies[0]["address"], copies[0]["name"], *(v for p in people for v in p[1:])], copies[0]["at"], str(mid))
        for _at, rid in now.order:
            e = now.other.mails[rid]
            look(e.title, [v for p in e.people if p[0] != GOT for v in p[1:]], e.at, rid)
        best = [x[3] for x in sorted(found, reverse=True)[:max(1, int(limit))]]
        mine = [int(k) for k in best if not k.startswith("m")]
        got = {r["id"]: r for r in self._some(now, "AND m.message_id IN (%s)" % ",".join("?" * len(mine)), mine)} if mine else {}
        got.update((k, self._direct(k, now)) for k in best if k.startswith("m"))
        return [got[k] for k in best if got.get(k)]

    # -- how it stands

    def newest(self):
        now, at, names = self._ready(), [], set()
        if now.app:
            with closing(self._db()) as c:
                boxes = self._boxes(c)
                inside = [n for n, (_a, p) in boxes.items() if not self.ignore.hit(*names_of(p)) and not self.skip_folders.hit(*names_of(p), *p.split("/"))]
                at.append(c.execute("SELECT max(date_received) FROM messages WHERE coalesce(deleted, 0) = 0 AND mailbox IN (%s)" % ",".join(map(str, inside))).fetchone()[0])
                names.update(p for _a, p in boxes.values())
        if now.other:
            soon = time.time() + 2 * 86400           # a sender's clock can be years ahead
            at.append(max((e.at for e in now.other.mails.values() if e.at and e.at < soon), default=None))
            names |= now.other.folders
        at, lost = max((x for x in at if x), default=None), self.skip_folders.unknown(x for p in names for x in [*names_of(p), *p.split("/")])
        return self.day(at) if at else "", "%d of the names under skip_folders match no folder" % lost if lost else ""

    def coverage(self):
        """From which day on there is mail, and how much of it is known by its subject and people only."""
        now, first, bare = self._ready(), [], 0
        if now.app:
            with closing(self._db()) as c:
                for _mid, copies, _people, _boxes in self._mails(c, now):
                    first.append(copies[0]["at"])
                    bare += not any(r["n"] in now.files for r in copies) and not (now.other and self._id(copies, now) in now.other.mails)
        first += [now.other.mails[rid].at for _at, rid in now.order if now.other.mails[rid].at]
        return {"from": self.day(min(first)) if first else "", "without_text": bare or None}


def connector(options):
    return Mail(options)


if __name__ == "__main__":
    sys.exit(run(connector, __doc__.splitlines()[0]))
