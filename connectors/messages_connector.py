#!/usr/bin/env python3
"""Apple Messages as a connector: iMessage, SMS and RCS chats on a Mac.

One record per chat and day, with the times in it. Reactions, group notices, spam and unsent messages are left out.

Options:
    db            the Messages database; default ~/Library/Messages/chat.db
    contacts      the folder of the Mac's contacts, for names; "" for none
    skip          people (a name, number or address: every chat they are in) and group names to leave out
    skip_unknown  true to leave out chats that Messages files under Unknown Senders
    keep_deleted  true to keep the days of a chat in memory after it was deleted in Messages, and what else is deleted there
                  after a week. Then a day is read again for a week only: a name added to the contacts later does not reach
                  older days. A change to any option reads everything anew, and what Messages no longer has is gone then
    start         leave out everything before this day, such as "2024-01-31"
    timezone      the zone that days are counted in, such as "Europe/Berlin"; default the computer's
"""
import sys
from contextlib import closing
from pathlib import Path

if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.append(str(Path(__file__).resolve().parent))

from connector_common import APPLE, ChatDays, People, columns, pick, readonly, run, tidy  # noqa: E402

JUNK = 2                         # chat.is_filtered: 0 known, 1 unknown sender, 2 junk
# Ranked below people: a short code, whatever was said, and a bare number that was only listened to. A number that
# somebody writes back to is most often a person who is not in the contacts.
MACHINES = r"\A(?:\+?\d{3,6}\n|\+?[\d ().-]{7,}\n(?!(?:.*\n)*me: ))"


def body_text(blob):
    """The text in a message's attributedBody (Apple's typedstream): the first string in it."""
    if not blob:
        return ""
    i = blob.find(b"NSString")
    j = blob.find(b"\x2b", i) if i >= 0 else -1              # '+': a length and that many bytes follow
    if j < 0 or j > i + 40 or j + 1 >= len(blob):
        return ""
    n, k = blob[j + 1], j + 2
    if n in (0x81, 0x82):                                    # the length itself takes two or four bytes
        wide = 2 if n == 0x81 else 4
        n, k = int.from_bytes(blob[k:k + wide], "little"), k + wide
    return blob[k:k + n].decode("utf-8", "replace")


class Messages(ChatDays):
    NAME, TITLE, TYPES = "messages", "Messages", ["conversation"]
    ABOUT = "Text messages on this Mac (iMessage, SMS, RCS): one record per chat and day."
    OPTIONS = {"db": "~/Library/Messages/chat.db", "contacts": "~/Library/Application Support/AddressBook", "skip_unknown": False,
               "keep_deleted": False}
    KEEP, PAUSE = "keep_deleted", 3600
    SUGGEST = {"by_date": True, "demote": MACHINES}

    def setup(self):
        super().setup()
        self.people = People(self.o["contacts"]) if self.o["contacts"] else None

    def open(self):
        return readonly(self.o["db"], "the Messages database")

    def _names(self):
        return self.people.lookup(strict=bool(self.skip.by_name())) if self.people else lambda _h: None

    def chats(self, c):
        name, who, out, names = self._names(), {}, {}, set()
        for r in c.execute("SELECT j.chat_id, h.id FROM chat_handle_join j JOIN handle h ON h.ROWID = j.handle_id"):
            who.setdefault(r[0], set()).add(r[1])
        for r in c.execute("SELECT ROWID, %s FROM chat x" % pick(columns(c, "chat"), "x", "chat_identifier", "display_name", "style", "is_filtered")):
            group = r["style"] == 43
            handles = sorted(who.get(r["ROWID"], ())) or [r["chat_identifier"] or ""]
            known = [name(h) for h in handles]
            every = [r["display_name"], r["chat_identifier"], *handles, *known]
            names.update(every)
            if self.skip.hit(*every) or r["is_filtered"] == JUNK or (self.o["skip_unknown"] and r["is_filtered"]):
                continue
            people = [n or h for n, h in zip(known, handles)]
            title = tidy(r["display_name"]) or ", ".join(people[:6]) + (" and %d more" % (len(people) - 6) if len(people) > 6 else "")
            # a person's iMessage and SMS threads are one chat; a group keeps its own number whoever joins it
            out[r["ROWID"]] = (r["chat_identifier"] if group and r["chat_identifier"] else ",".join(handles), title or "(no name)", every)
        return out, names

    def joined(self, chat):
        """The name of the one person in this chat, if the contacts know it: a number and a mail address are two chats."""
        k, _title, every = chat
        return every[3] or "" if len(every) == 4 and k == every[2] else ""

    @staticmethod
    def _nanos(begin):
        return int((begin - APPLE) * 1e9) if begin else 1

    @staticmethod
    def _wanted(have):
        """The condition for a message that somebody wrote: no spam, group notice, unsent message or reaction."""
        return " AND ".join(["m.date >= ?", *("coalesce(m.%s, 0) = 0" % n for n in ("is_spam", "item_type", "date_retracted") if n in have),
                             *("coalesce(m.%s, 0) < 1000" % n for n in ("associated_message_type",) if n in have)])

    def messages(self, c, chats, begin):
        name, have = self._names(), columns(c, "message")
        for r in c.execute(
                "SELECT j.chat_id, m.ROWID AS n, m.date AS at, m.is_from_me, h.id AS handle, %s FROM message m "
                "JOIN chat_message_join j ON j.message_id = m.ROWID LEFT JOIN handle h ON h.ROWID = m.handle_id "
                "WHERE %s ORDER BY m.date, m.ROWID" % (pick(have, "m", "text", "attributedBody", "cache_has_attachments"), self._wanted(have)),
                (self._nanos(begin),)):
            if r["chat_id"] not in chats:
                continue
            text = tidy(r["text"] or body_text(r["attributedBody"])) or ("[attachment]" if r["cache_has_attachments"] else "")
            if text:
                yield r["at"] / 1e9 + APPLE, r["chat_id"], r["n"], "me" if r["is_from_me"] else name(r["handle"]) or r["handle"] or "them", text

    def without(self):
        """The days that `skip`, `skip_unknown` or `start` leaves out."""
        listed = {at for at, _r in self.walk(None, [])}
        every = type(self)({**self.o, "skip": [], "skip_unknown": False, "start": ""})
        return [at for at, _r in every.walk(None, []) if at not in listed]

    def coverage(self):
        """From which day on, and how many messages are from somebody whose name is not in the contacts."""
        name, start = self._names(), self.o["start"]
        with closing(self.open()) as c:                  # "+": SQLite would go chat by chat otherwise, which takes half a minute
            rows = c.execute(
                "SELECT h.id, m.is_from_me, count(DISTINCT m.ROWID), min(m.date) FROM message m JOIN chat_message_join j ON j.message_id = m.ROWID "
                "LEFT JOIN handle h ON h.ROWID = m.handle_id WHERE %s AND +j.chat_id IN (%s) GROUP BY 1, 2" % (
                    self._wanted(columns(c, "message")), ",".join("%d" % n for n in self.chats(c)[0])),
                (self._nanos(self.begins(start) if start else 0),)).fetchall()
        return {"from": self.day(min(r[3] for r in rows) / 1e9 + APPLE) if rows else None,
                "unnamed": sum(r[2] for r in rows if not r[1] and not name(r[0]))}

    def last(self, c, chats):
        got = [r[1] for r in c.execute("SELECT j.chat_id, max(m.date) FROM chat_message_join j JOIN message m ON m.ROWID = j.message_id "
                                       "GROUP BY j.chat_id") if r[0] in chats and r[1]]
        return max(got) / 1e9 + APPLE if got else None


def connector(options):
    return Messages(options)


if __name__ == "__main__":
    sys.exit(run(connector, __doc__.splitlines()[0]))
