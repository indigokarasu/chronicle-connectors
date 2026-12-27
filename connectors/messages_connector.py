#!/usr/bin/env python3
"""Apple Messages as a connector: iMessage, SMS and RCS chats on a Mac.

One record per chat and day. Reactions, group notices, spam and unsent messages are left out.

Options:
    db            the Messages database; default ~/Library/Messages/chat.db
    contacts      the folder of the Mac's contacts, for names; "" for none
    skip          people (a name, number or address: every chat they are in) and group names to leave out
    skip_unknown  true to leave out chats that Messages files under Unknown Senders
    start         leave out everything before this day, such as "2024-01-31"
    timezone      the zone that days are counted in, such as "Europe/Berlin"; default the computer's
"""
import sys
from pathlib import Path

if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.append(str(Path(__file__).resolve().parent))

from connector_common import APPLE, ChatDays, People, columns, pick, readonly, run, tidy  # noqa: E402

JUNK = 2                         # chat.is_filtered: 0 known, 1 unknown sender, 2 junk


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
    OPTIONS = {"db": "~/Library/Messages/chat.db", "contacts": "~/Library/Application Support/AddressBook", "skip_unknown": False}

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

    def messages(self, c, chats, begin):
        name, have = self._names(), columns(c, "message")
        spam = " AND coalesce(m.is_spam, 0) = 0" if "is_spam" in have else ""
        for r in c.execute(
                "SELECT j.chat_id, m.ROWID AS n, m.date AS at, m.is_from_me, h.id AS handle, %s FROM message m "
                "JOIN chat_message_join j ON j.message_id = m.ROWID LEFT JOIN handle h ON h.ROWID = m.handle_id "
                "WHERE m.date >= ?%s ORDER BY m.date, m.ROWID" % (pick(
                    have, "m", "text", "attributedBody", "cache_has_attachments", "associated_message_type", "item_type", "date_retracted"), spam),
                (int((begin - APPLE) * 1e9) if begin else 1,)):
            if r["chat_id"] not in chats or r["item_type"] or r["date_retracted"] or (r["associated_message_type"] or 0) >= 1000:
                continue
            text = tidy(r["text"] or body_text(r["attributedBody"])) or ("[attachment]" if r["cache_has_attachments"] else "")
            if text:
                yield r["at"] / 1e9 + APPLE, r["chat_id"], r["n"], "me" if r["is_from_me"] else name(r["handle"]) or r["handle"] or "them", text

    def last(self, c, chats):
        got = [r[1] for r in c.execute("SELECT j.chat_id, max(m.date) FROM chat_message_join j JOIN message m ON m.ROWID = j.message_id "
                                       "GROUP BY j.chat_id") if r[0] in chats and r[1]]
        return max(got) / 1e9 + APPLE if got else None


def connector(options):
    return Messages(options)


if __name__ == "__main__":
    sys.exit(run(connector, __doc__.splitlines()[0]))
