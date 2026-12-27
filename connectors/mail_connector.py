#!/usr/bin/env python3
"""Apple Mail as a connector: the mail that the Mail app keeps on this Mac, from every account in it.

One record per mail, with who sent it, to whom, and its text without the quoted replies. Mails of one conversation
count as one search result. A mail that Mail has not downloaded yet has its subject and people only.

A direct `search` looks at subjects and people. The texts are found through Chronicle's own search, after a refresh.

Options:
    folder        Mail's folder; default the newest version under ~/Library/Mail
    skip          people whose mail to leave out: an address, a name, or "@example.com" for everyone there
    skip_folders  mailboxes and labels to leave out, such as ["Private"]; a mail that is also in another folder is
                  left out too
    ignore        folders whose copies do not count; default Trash, Junk, Spam, Drafts and their other names
    accounts      only these: the address of each account, as mail to it is addressed. Default all
    text_chars    how much of a mail's text to keep (6000)
    start         leave out everything before this day, such as "2024-01-31"
    timezone      the zone that days are counted in, such as "Europe/Berlin"; default the computer's
"""
import email
import email.policy
import glob
import html
import itertools
import os
import re
import sys
from contextlib import closing
from pathlib import Path
from urllib.parse import unquote

if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.append(str(Path(__file__).resolve().parent))

from connector_common import PART, OptionError, Skip, Source, columns, pick, readonly, run, tidy, tidy_lines, whole  # noqa: E402

IGNORE = ["Trash", "Deleted Messages", "Deleted Items", "Bin", "Junk", "Junk E-mail", "Junk Email", "Spam", "Bulk Mail",
          "Drafts", "Outbox", "SendLater"]
TO, CC = 0, 1                    # recipients.type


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


def body_of(path):
    """The readable text of a mail file (.emlx: a byte count, the mail, and Mail's own notes)."""
    with open(path, "rb") as f:
        size = int(f.readline().strip() or 0)
        msg = email.message_from_bytes(f.read(size), policy=email.policy.default)
    for kind in ("plain", "html"):
        try:
            part = msg.get_body((kind,))
            text = part.get_content() if part else ""
        except (KeyError, LookupError, ValueError, AttributeError):      # a broken or unknown encoding
            text = ""
        text = tidy_lines(unquoted(tidy_lines(plain(text) if kind == "html" else text)))
        if len(text) > 20 or (text and kind == "html"):
            return text
    return ""


class Mail(Source):
    NAME, TITLE, TYPES = "mail", "Mail", ["mail"]
    ABOUT = "Mail in the Mail app on this Mac: one record per mail, with sender, recipients and text."
    OPTIONS = {"folder": "", "skip": [], "skip_folders": [], "ignore": IGNORE, "accounts": [], "text_chars": 6000}

    def setup(self):
        self.skip, self.skip_folders = Skip(self.o["skip"], "skip"), Skip(self.o["skip_folders"], "skip_folders")
        self.ignore, self.accounts = Skip(self.o["ignore"], "ignore"), Skip(self.o["accounts"], "accounts")
        whole(self.o["text_chars"], "text_chars", 0, PART)
        self.files = {}

    def root(self):
        if self.o["folder"]:
            return Path(self.o["folder"]).expanduser()
        found = [p for p in glob.glob(str(Path("~/Library/Mail/V*").expanduser())) if re.search(r"V\d+$", p)]
        if not found:
            raise FileNotFoundError("the Mail folder is not there")
        return Path(max(found, key=lambda p: int(p.rsplit("V", 1)[1])))

    def _db(self):
        return readonly(self.root() / "MailData" / "Envelope Index", "Mail's index")

    def _scan(self, trouble=None):
        """mail number -> its file. A folder that cannot be listed makes the reading a partial one."""
        found = {}
        for d, _dirs, names in os.walk(self.root(), onerror=(trouble.append if trouble is not None else None)):
            for n in names:
                m = re.match(r"(\d+)(\.partial)?\.emlx$", n)
                if m:
                    found[int(m.group(1))] = os.path.join(d, n)
        self.files = found
        return found

    def _boxes(self, c):
        """mailbox -> (its account's id, its path)"""
        return {r[0]: (re.sub(r"^[a-z]+://([^/]*).*$", r"\1", r[1] or ""), folder_name(r[1])) for r in c.execute("SELECT ROWID, url FROM mailboxes")}

    def _allowed(self, c):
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
        lost = len(self.accounts.keys) - len(count)
        if lost:
            raise OptionError("%d of the accounts in the options got no mail here" % lost)
        return {max(ids, key=ids.get) for ids in count.values()}     # the account that most mail to this address is in

    def _blocked(self, address, name):
        address = (address or "").lower()
        host = address.rsplit("@", 1)[-1]
        over = ["@" + ".".join(host.split(".")[i:]) for i in range(host.count("."))] if "." in host else ["@" + host]
        return self.skip.hit(address, name, *over)

    def _mails(self, c, more="", params=()):
        """One mail after another by its number, each with all its copies, those left out already gone."""
        boxes, allowed = self._boxes(c), self._allowed(c)
        labels = {}
        if self.skip_folders and columns(c, "labels"):
            for m, b in c.execute("SELECT message_id, mailbox_id FROM labels"):
                labels.setdefault(m, []).append(b)
        have = columns(c, "messages")
        rows = c.execute(
            "SELECT m.message_id, m.ROWID AS n, m.mailbox, m.date_received AS at, m.conversation_id AS talk, s.subject, a.address, a.comment AS name, %s "
            "FROM messages m LEFT JOIN subjects s ON s.ROWID = m.subject LEFT JOIN addresses a ON a.ROWID = m.sender "
            "WHERE coalesce(m.deleted, 0) = 0 %s ORDER BY m.message_id, m.ROWID" % (pick(have, "m", "subject_prefix", "type"), more), params)
        for mid, copies in itertools.groupby(rows, key=lambda r: r["message_id"]):
            copies = list(copies)
            paths = [boxes.get(b, ("", ""))[1] for r in copies for b in [r["mailbox"], *labels.get(r["n"], [])]]
            if self.skip_folders and any(self.skip_folders.hit(*names_of(p), *p.split("/")) for p in paths):
                continue
            copies = [r for r in copies if not self.ignore.hit(*names_of(boxes.get(r["mailbox"], ("", ""))[1])) and not r["type"]
                      and (allowed is None or boxes.get(r["mailbox"], ("", ""))[0] in allowed)]
            if not copies or not copies[0]["at"] or self.early(copies[0]["at"]) or self._blocked(copies[0]["address"], copies[0]["name"]):
                continue
            people = c.execute("SELECT r.type, a.address, a.comment FROM recipients r JOIN addresses a ON a.ROWID = r.address "
                               "WHERE r.message = ? ORDER BY r.type, r.position", (copies[0]["n"],)).fetchall()
            if any(self._blocked(p[1], p[2]) for p in people):
                continue
            yield mid, copies, people, boxes

    def _record(self, mid, copies, people, boxes, text):
        r = copies[0]

        def said(address, name):
            return "%s <%s>" % (tidy(name), address) if tidy(name) and tidy(name).lower() != (address or "").lower() else address or tidy(name)
        lines = ["From: " + (said(r["address"], r["name"]) or "unknown")]
        for kind, word in ((TO, "To"), (CC, "Cc")):
            who = [said(p[1], p[2]) for p in people if p[0] == kind]
            if who:
                lines.append("%s: %s" % (word, ", ".join(who[:8]) + (" and %d more" % (len(who) - 8) if len(who) > 8 else "")))
        return {"id": str(mid), "type": "mail", "title": tidy("%s%s" % (r["subject_prefix"] or "", r["subject"] or "")) or "(no subject)",
                "text": "\n".join(lines) + ("\n\n" + text if text else ""), "when": self.day(r["at"]), "updated": self.stamp(r["at"]),
                "source_ref": boxes.get(r["mailbox"], ("", ""))[1] or None, **({"group": "talk-%d" % r["talk"]} if r["talk"] else {})}

    def _text(self, copies, trouble):
        for r in copies:
            path = self.files.get(r["n"])
            if path:
                try:
                    return body_of(path)[:self.o["text_chars"]]
                except OSError:                      # moved since the folder was listed, or not readable just now
                    trouble.append(path)
                    return None
                except ValueError:                   # not a mail file, and it will not become one
                    continue
        return ""

    def walk(self, after, trouble):
        if after is None or not self.files:
            self._scan(trouble)
        with closing(self._db()) as c:
            for mid, copies, people, boxes in self._mails(c, "AND m.message_id > ?" if after else "", (int(after),) if after else ()):
                text = self._text(copies, trouble)
                if text is not None:                 # else the record that is there already is better than half of one
                    r = self._record(mid, copies, people, boxes, text)
                    yield r["id"], {k: v for k, v in r.items() if v}

    def _some(self, more, params):
        if not self.files:
            self._scan()
        with closing(self._db()) as c:
            return [self._record(*m, self._text(m[1], []) or "") for m in self._mails(c, more, params)]

    def get(self, id):
        if not re.fullmatch(r"-?\d{1,19}", str(id)):
            return None
        return next(({k: v for k, v in r.items() if v} for r in self._some("AND m.message_id = ?", (int(id),))), None)

    def search(self, query, limit=20, type=None):
        words = list(dict.fromkeys(w for w in re.findall(r"\w+", str(query).casefold()) if len(w) > 1))[:8]
        if not words or type not in (None, "", "mail"):
            return []
        with closing(self._db()) as c:
            found = []
            for mid, copies, people, _boxes in self._mails(c):
                title = tidy(copies[0]["subject"]).casefold()
                rest = " ".join(tidy(x) for x in [copies[0]["address"], copies[0]["name"], *(v for p in people for v in p[1:])]).casefold()
                n = sum(w in title or w in rest for w in words)
                if n:
                    found.append((n, sum(w in title for w in words), copies[0]["at"], mid))
        best = [x[3] for x in sorted(found, reverse=True)[:max(1, int(limit))]]
        got = {r["id"]: r for r in self._some("AND m.message_id IN (%s)" % ",".join("?" * len(best)), best)} if best else {}
        return [{k: v for k, v in got[str(m)].items() if v} for m in best if str(m) in got]

    def newest(self):
        with closing(self._db()) as c:
            boxes = self._boxes(c)
            inside = [n for n, (_a, p) in boxes.items() if not self.ignore.hit(*names_of(p)) and not self.skip_folders.hit(*names_of(p), *p.split("/"))]
            at = c.execute("SELECT max(date_received) FROM messages WHERE coalesce(deleted, 0) = 0 AND mailbox IN (%s)" % ",".join(map(str, inside))).fetchone()[0]
            lost = self.skip_folders.unknown(x for _a, p in boxes.values() for x in [*names_of(p), *p.split("/")])
        return self.day(at) if at else "", "%d of the names under skip_folders match no folder" % lost if lost else ""


def connector(options):
    return Mail(options)


if __name__ == "__main__":
    sys.exit(run(connector, __doc__.splitlines()[0]))
