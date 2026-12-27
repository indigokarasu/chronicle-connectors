#!/usr/bin/env python3
"""WhatsApp as a connector: the chats that WhatsApp for Mac keeps on this computer.

One record per chat and day. A photo, video or voice message shows as a mark with its caption. Channels, status
updates, broadcast lists and calls are left out. WhatsApp for Mac holds as much history as the phone sent it, which
can be less than the phone has.

Options:
    db        WhatsApp's ChatStorage.sqlite; default where WhatsApp for Mac keeps it
    contacts  the folder of the Mac's contacts, for names; "" for none
    skip      people (a name or number: every chat they are in) and group names to leave out
    start     leave out everything before this day, such as "2024-01-31"
    timezone  the zone that days are counted in, such as "Europe/Berlin"; default the computer's
"""
import re
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.append(str(Path(__file__).resolve().parent))

from connector_common import APPLE, ChatDays, People, columns, pick, readonly, run, tidy  # noqa: E402

PRIVATE, GROUP = 0, 1            # ZWACHATSESSION.ZSESSIONTYPE; the others are broadcasts, status and channels
NOTICE = (6, 10, 14)             # ZWAMESSAGE.ZMESSAGETYPE: group events, system notices, deleted messages
MEDIA = {1: "photo", 2: "video", 3: "voice message", 4: "contact", 5: "location", 8: "file", 11: "GIF", 15: "sticker"}


def hidden_numbers(folder):
    """WhatsApp now files many people under an address without a number (…@lid). It keeps the numbers beside the chats."""
    out = {}
    for name, table, who, phone in (("LID.sqlite", "ZWAZACCOUNT", "ZIDENTIFIER", "ZPHONENUMBER"),
                                    ("ContactsV2.sqlite", "ZWAADDRESSBOOKCONTACT", "ZLID", "ZPHONENUMBER")):
        try:
            with closing(readonly(folder / name, name)) as c:
                if {who, phone} <= columns(c, table):
                    out.update((str(r[0]).split("@")[0], "+" + re.sub(r"\D", "", str(r[1]))) for r in c.execute(
                        "SELECT %s, %s FROM %s WHERE %s > '' AND %s > ''" % (who, phone, table, who, phone)))
        except (OSError, sqlite3.Error):                     # an older version has no such file
            pass
    return out


class WhatsApp(ChatDays):
    NAME, TITLE, TYPES = "whatsapp", "WhatsApp", ["conversation"]
    ABOUT = "WhatsApp chats on this Mac: one record per chat and day."
    OPTIONS = {"db": "~/Library/Group Containers/group.net.whatsapp.WhatsApp.shared/ChatStorage.sqlite",
               "contacts": "~/Library/Application Support/AddressBook"}

    def setup(self):
        super().setup()
        self.people = People(self.o["contacts"]) if self.o["contacts"] else None

    def open(self):
        return readonly(self.o["db"], "the WhatsApp database")

    def _names(self, c):
        """(address -> name, address -> phone number)"""
        lids = hidden_numbers(Path(self.o["db"]).expanduser().parent)

        def number(jid):
            user, _, host = str(jid or "").partition("@")
            user = user.split(":")[0]
            return "+" + user if host == "s.whatsapp.net" and user.isdigit() else lids.get(user) if host == "lid" else None
        book = self.people.lookup(strict=bool(self.skip.by_name())) if self.people else lambda _h: None
        said = {}                # what people call themselves
        if columns(c, "ZWAPROFILEPUSHNAME"):
            said = {r[0]: tidy(r[1]) for r in c.execute("SELECT ZJID, ZPUSHNAME FROM ZWAPROFILEPUSHNAME WHERE ZPUSHNAME > ''")}
        return (lambda jid: book(number(jid)) or said.get(jid)), number

    def _members(self, c):
        """member number -> (chat, address, name in the group)"""
        have = columns(c, "ZWAGROUPMEMBER")
        return {r["Z_PK"]: (r["ZCHATSESSION"], r["ZMEMBERJID"], tidy(r["ZCONTACTNAME"]) or tidy(r["ZFIRSTNAME"])) for r in c.execute(
            "SELECT g.Z_PK, %s FROM ZWAGROUPMEMBER g" % pick(have, "g", "ZCHATSESSION", "ZMEMBERJID", "ZCONTACTNAME", "ZFIRSTNAME"))} if have else {}

    def chats(self, c):
        (name, number), inside, out, names = self._names(c), {}, {}, set()
        for chat, jid, own in self._members(c).values():
            inside.setdefault(chat, []).extend([own, name(jid), number(jid)])
        for r in c.execute("SELECT s.Z_PK, %s FROM ZWACHATSESSION s" % pick(
                columns(c, "ZWACHATSESSION"), "s", "ZSESSIONTYPE", "ZCONTACTJID", "ZPARTNERNAME", "ZREMOVED")):
            jid = r["ZCONTACTJID"]
            every = [tidy(r["ZPARTNERNAME"]), name(jid), number(jid), *(inside.get(r["Z_PK"], []) if r["ZSESSIONTYPE"] == GROUP else [])]
            names.update(every)
            if r["ZSESSIONTYPE"] not in (PRIVATE, GROUP) or r["ZREMOVED"] or not jid or self.skip.hit(*every):
                continue
            title = every[0] if r["ZSESSIONTYPE"] == GROUP else every[1] or every[0]
            out[r["Z_PK"]] = (every[2] or jid, title or every[2] or "(no name)", every)
        return out, names

    def messages(self, c, chats, begin):
        (name, number), members = self._names(c), self._members(c)
        for r in c.execute(
                "SELECT m.Z_PK AS n, m.ZMESSAGEDATE AS at, m.ZCHATSESSION AS chat, m.ZISFROMME AS mine, m.ZMESSAGETYPE AS kind, m.ZTEXT AS text, "
                "m.ZGROUPMEMBER AS member, i.ZTITLE AS caption, s.ZSESSIONTYPE AS sort FROM ZWAMESSAGE m "
                "JOIN ZWACHATSESSION s ON s.Z_PK = m.ZCHATSESSION LEFT JOIN ZWAMEDIAITEM i ON i.Z_PK = m.ZMEDIAITEM "
                "WHERE m.ZMESSAGEDATE >= ? ORDER BY m.ZMESSAGEDATE, m.Z_PK", (begin - APPLE if begin else 0,)):
            if r["chat"] not in chats or r["kind"] in NOTICE:
                continue
            text = tidy(r["text"])
            if r["kind"] in MEDIA:
                text = tidy("[%s] %s" % (MEDIA[r["kind"]], text or tidy(r["caption"])))
            if not text:
                continue
            if r["mine"]:
                who = "me"
            elif r["sort"] == GROUP:
                _chat, jid, own = members.get(r["member"], (None, None, None))
                who = name(jid) or own or number(jid) or "someone"
            else:
                who = chats[r["chat"]][1]
            yield r["at"] + APPLE, r["chat"], r["n"], who, text

    def last(self, c, chats):
        got = [r[1] for r in c.execute("SELECT ZCHATSESSION, max(ZMESSAGEDATE) FROM ZWAMESSAGE GROUP BY 1") if r[0] in chats and r[1]]
        return max(got) + APPLE if got else None


def connector(options):
    return WhatsApp(options)


if __name__ == "__main__":
    sys.exit(run(connector, __doc__.splitlines()[0]))
