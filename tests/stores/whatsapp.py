"""A made-up WhatsApp database, and chats as a phone exports them."""
import zipfile
from datetime import datetime
from pathlib import Path

from stores import APPLE, KIM, PAT, ROBIN, at, make, run_sql

COURIER, NEIGHBOUR = "+12025550150", "+12025550151"      # in no address book
THEMES = (("parcel", "courier"),)
MARK = "\u200e"                  # what an iPhone puts before its own words


def build(folder):
    phone = lambda n: n.strip("+") + "@s.whatsapp.net"  # noqa: E731
    folder = Path(folder)
    make(folder / "ContactsV2.sqlite", "CREATE TABLE ZWAADDRESSBOOKCONTACT(ZLID, ZPHONENUMBER, ZFULLNAME);",
         [("INSERT INTO ZWAADDRESSBOOKCONTACT VALUES(?,?,?)", [("777@lid", ROBIN, "Robin Samplewood")])])
    rows = [  # number, chat, time, mine, kind, text, member, media
        (1, 1, "2026-01-02 09:00", 0, 0, "The kiln is hot", None, None), (2, 1, "2026-01-02 09:01", 1, 0, "On my way", None, None),
        (3, 1, "2026-01-02 09:02", 0, 1, None, None, 1), (4, 1, "2026-01-02 09:03", 0, 10, "security code changed", None, None),
        (5, 2, "2026-01-02 10:00", 0, 0, "Who brings clay?", 1, None), (6, 2, "2026-01-02 10:01", 0, 6, "Pat added you", None, None),
        (7, 3, "2026-01-02 11:00", 0, 0, "This is Robin's new address", None, None), (8, 4, "2026-01-02 12:00", 0, 0, "a status update", None, None),
        (9, 3, "2026-01-03 11:00", 0, 14, None, None, None), (10, 5, "2026-01-03 11:00", 0, 0, "See you at the library", None, None)]
    return make(folder / "ChatStorage.sqlite",
                "CREATE TABLE ZWACHATSESSION(Z_PK INTEGER PRIMARY KEY, ZSESSIONTYPE, ZCONTACTJID, ZPARTNERNAME, ZREMOVED);"
                "CREATE TABLE ZWAGROUPMEMBER(Z_PK INTEGER PRIMARY KEY, ZCHATSESSION, ZMEMBERJID, ZCONTACTNAME, ZFIRSTNAME);"
                "CREATE TABLE ZWAPROFILEPUSHNAME(Z_PK INTEGER PRIMARY KEY, ZJID, ZPUSHNAME);"
                "CREATE TABLE ZWAMEDIAITEM(Z_PK INTEGER PRIMARY KEY, ZTITLE);"
                "CREATE TABLE ZWAMESSAGE(Z_PK INTEGER PRIMARY KEY, ZCHATSESSION, ZMESSAGEDATE, ZISFROMME, ZMESSAGETYPE, ZTEXT, ZGROUPMEMBER, ZMEDIAITEM);",
                [("INSERT INTO ZWACHATSESSION VALUES(?,?,?,?,?)", [
                    (1, 0, phone(PAT), "Pat", 0), (2, 1, "120363000000000001@g.us", "Clay buyers", 0), (3, 0, "777@lid", "Robin S", 0),
                    (4, 3, "status@broadcast", "Status", 0), (5, 0, phone(KIM), "Kim M", None)]),
                 ("INSERT INTO ZWAGROUPMEMBER VALUES(?,?,?,?,?)", [(1, 2, "888@lid", None, None), (2, 2, phone(PAT), None, None)]),
                 ("INSERT INTO ZWAPROFILEPUSHNAME(ZJID, ZPUSHNAME) VALUES(?,?)", [("888@lid", "Lee Mockford")]),
                 ("INSERT INTO ZWAMEDIAITEM VALUES(?,?)", [(1, "the blue bowl")]),
                 ("INSERT INTO ZWAMESSAGE VALUES(?,?,?,?,?,?,?,?)", [(r[0], r[1], at(r[2]) - APPLE, *r[3:]) for r in rows])])


def written(rows, phone="iphone", order="dmy"):
    """The text of an exported chat. rows: time, who ("" for a notice), text. The form is that of a phone in Britain
    or, with "mdy", in the United States."""
    out = []
    for when, who, text in rows:
        t = datetime.fromisoformat(when)
        day = "%02d/%02d/%d" % (t.day, t.month, t.year) if order == "dmy" else "%d/%d/%02d" % (t.month, t.day, t.year % 100)
        hour, end = (t.hour, "") if order == "dmy" else (t.hour % 12 or 12, "\u202f" + "AP"[t.hour > 11] + "M")
        clock = ("%02d" if order == "dmy" else "%d") % hour + ":%02d" % t.minute
        head = "[%s, %s:%02d%s] " % (day, clock, t.second, end) if phone == "iphone" else "%s, %s%s - " % (day, clock, end)
        out.append(head + (who + ": " if who else "") + text + ("\r\n" if phone == "iphone" else "\n"))
    return "".join(out)


def export(folder, name, rows, phone="iphone", order="dmy"):
    """The file that comes out of a phone: a zip with _chat.txt in it, or a text file. `rows` may be the text itself."""
    text, folder = rows if isinstance(rows, str) else written(rows, phone, order), Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    if phone != "iphone":
        path = folder / ("WhatsApp Chat with %s.txt" % name)
        path.write_bytes(text.encode())
        return str(path)
    path = folder / ("WhatsApp Chat - %s.zip" % name)
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("_chat.txt", text)
    return str(path)


def options(folder, book):
    folder = Path(folder)
    export(folder / "phone", "Pottery walkers", [
        ("2025-12-14 18:15", "Pottery walkers", MARK + "Messages and calls are end-to-end encrypted."),
        ("2025-12-14 18:15", "Lee Mockford", "Shall we walk to the old mill?"), ("2025-12-14 18:20", "Kim M", MARK + "image omitted")])
    return {"db": build(folder), "contacts": book, "exports": [str(folder / "phone")]}


def chat(db, number, who):
    """One more chat with one person."""
    run_sql(db, "INSERT INTO ZWACHATSESSION VALUES(?,0,?,NULL,0)", (number, who.strip("+") + "@s.whatsapp.net"))


def say(db, number, when, text, chat=1, mine=False, kind=0, member=None):
    """One more message."""
    run_sql(db, "INSERT INTO ZWAMESSAGE VALUES(?,?,?,?,?,?,?,NULL)", (number, chat, at(when) - APPLE, int(mine), kind, text, member))


def questions(folder, book):
    """A busy day, numbers that are in no address book, and an export that goes further back than the Mac."""
    o = {"db": build(Path(folder)), "contacts": book, "exports": [str(Path(folder) / "phone")]}
    for number, who in ((11, COURIER), (12, NEIGHBOUR)):
        chat(o["db"], number, who)
    busy = [("09:00", 0, "Good morning, the kettle is on"), ("09:02", 1, "On my way with bread"), ("11:30", 0, "Did you see the heron by the canal?")]
    busy += [("13:%02d" % i, 1 - i % 2, "Row %d of the hedge is done, the long one by the fence comes after lunch and tea" % i) for i in range(14)]
    busy += [("15:40", 0, "Shall we meet at the bridge at half past four?"), ("15:41", 1, "Yes, by the north steps")]
    busy += [("20:%02d" % i, i % 2, "Song %d on the old radio was a good one, the one with the slow trumpet at the end" % i) for i in range(14)]
    rows = [(1, "2026-01-06 " + t, mine, text) for t, mine, text in busy]
    rows += [(11, "2026-02-04 08:00", 0, "Your parcel arrives today"), (12, "2026-02-04 08:02", 0, "Your parcel arrives today"),
             (12, "2026-02-04 08:30", 1, "Thank you, I will come over"), (1, "2026-02-03 07:50", 1, "The bread is still warm")]
    rows += [(1, "2026-02-01 10:%02d" % i, i % 2, "Shelf %d is up, the screws for the next one are in the blue tin under the stairs" % i) for i in range(8)]
    rows += [(1, "2026-02-01 10:08", 0, "And the hedge wants water")]
    for i, (number, when, mine, text) in enumerate(rows, 1000):
        say(o["db"], i, when, text, number, mine)
    old = [("2025-11-04 18:15", "Pat Testley", "The deposit is 200, half of it now"), ("2025-11-04 18:16", "Alex Placeholder", "I will bring it on Friday"),
           ("2025-11-20 07:30", "Pat Testley", "The otter was back at the weir"), ("2025-11-20 12:10", "Alex Placeholder", "Did you take a picture?")]
    export(Path(folder) / "phone", "Pat Testley", old + [
        ("2026-01-06 " + t, "Alex Placeholder" if mine else "Pat Testley", text) for t, mine, text in busy], "android", "mdy")
    return o
