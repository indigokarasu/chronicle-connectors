"""A made-up folder of the Mail app, and made-up mail in files: mbox and Maildir."""
import re
from email.message import EmailMessage
from email.utils import format_datetime, getaddresses
from datetime import datetime, timedelta, timezone
from pathlib import Path

from stores import at, make


REPLY = "Sounds good, see you at the kiln.\n\nOn Fri, 2 Jan 2026 at 09:00, Pat Testley <pat@example.com> wrote:\n> Shall we fire the kiln on Sunday?\n> Pat\n"
PAGE = "<html><head><style>p{color:red}</style></head><body><p>The guild meets&nbsp;on <b>Tuesday</b>.</p><p>Bring clay.</p><blockquote>old words</blockquote></body></html>"


def build(folder):
    folder = Path(folder)
    boxes = {1: "imap://ACCOUNT-1/INBOX", 2: "imap://ACCOUNT-1/%5BGmail%5D/Sent%20Mail", 3: "imap://ACCOUNT-1/Private/Diary", 4: "imap://ACCOUNT-1/Junk",
             5: "imap://ACCOUNT-2/INBOX", 6: "imap://ACCOUNT-1/Clubs"}
    people = {1: ("pat@example.com", "Pat Testley"), 2: ("me@example.org", "Me"), 3: ("news@shop.example.net", "Fakeville Shop"), 4: ("robin@example.com", ""),
              5: ("me@example.net", "")}
    subjects = {1: "Firing the kiln", 2: "Guild meeting", 3: "Win a yacht", 4: "My diary", 5: "Sale on bowls"}
    rows = [  # number, mail, subject, prefix, from, time, box, conversation, deleted, to, file (kind, text)
        (11, 9001, 1, "", 1, "2026-01-02 09:00", 1, 70, 0, 2, ("plain", "Shall we fire the kiln on Sunday?\nPat")),
        (12, 9002, 1, "Re: ", 2, "2026-01-02 10:00", 2, 70, 0, 1, ("plain", REPLY)),
        (13, 9003, 2, "", 4, "2026-01-03 09:00", 1, 71, 0, 2, ("html", PAGE)),
        (14, 9003, 2, "", 4, "2026-01-03 09:00", 6, 71, 0, 2, ("html", PAGE)),
        (15, 9004, 3, "", 3, "2026-01-03 10:00", 4, 72, 0, 2, ("plain", "yacht")),
        (16, 9005, 4, "", 2, "2026-01-04 10:00", 3, 73, 0, 2, ("plain", "Dear diary, nobody may read this")),
        (17, 9005, 4, "", 2, "2026-01-04 10:00", 1, 73, 0, 2, ("plain", "Dear diary, nobody may read this")),
        (18, 9006, 5, "", 3, "2026-01-05 10:00", 5, 74, 0, 5, None),
        (19, 9007, 1, "", 1, "2026-01-05 11:00", 1, 75, 1, 2, ("plain", "deleted"))]
    make(folder / "MailData" / "Envelope Index",
         "CREATE TABLE mailboxes(ROWID INTEGER PRIMARY KEY, url TEXT); CREATE TABLE addresses(ROWID INTEGER PRIMARY KEY, address TEXT, comment TEXT);"
         "CREATE TABLE subjects(ROWID INTEGER PRIMARY KEY, subject TEXT); CREATE TABLE labels(message_id INTEGER, mailbox_id INTEGER);"
         "CREATE TABLE recipients(ROWID INTEGER PRIMARY KEY, message INTEGER, address INTEGER, type INTEGER, position INTEGER);"
         "CREATE TABLE messages(ROWID INTEGER PRIMARY KEY, message_id INTEGER, subject INTEGER, subject_prefix TEXT, sender INTEGER, date_received INTEGER,"
         " mailbox INTEGER, conversation_id INTEGER, deleted INTEGER, type INTEGER DEFAULT 0);",
         [("INSERT INTO mailboxes VALUES(?,?)", boxes.items()), ("INSERT INTO addresses VALUES(?,?,?)", [(k, *v) for k, v in people.items()]),
          ("INSERT INTO subjects VALUES(?,?)", subjects.items()),
          ("INSERT INTO messages(ROWID, message_id, subject, subject_prefix, sender, date_received, mailbox, conversation_id, deleted) VALUES(?,?,?,?,?,?,?,?,?)",
           [(*r[:5], int(at(r[5])), *r[6:9]) for r in rows]),
          ("INSERT INTO recipients(message, address, type, position) VALUES(?,?,0,0)", [(r[0], r[9]) for r in rows])])
    for r in rows:
        if r[10]:
            letter = ("From: x@example.com\r\nSubject: x\r\nMIME-Version: 1.0\r\nContent-Type: text/%s; charset=utf-8\r\n\r\n%s" % r[10]).encode()
            name = "%d.%semlx" % (r[0], "partial." if r[0] == 13 else "")
            d = folder / "ACCOUNT" / "Box.mbox" / "Data" / "Messages"
            d.mkdir(parents=True, exist_ok=True)
            (d / name).write_bytes(b"%d\n" % len(letter) + letter + b"<?xml version='1.0'?><plist></plist>")
    return str(folder)


def options(folder, book):
    return {"folder": build(folder)}


# ------------------------------------------------------------------ any mails, written in each of the three ways

ME, PAT, ROBIN = "Me <me@example.org>", "Pat Testley <pat@example.com>", "Robin Samplewood <robin@example.com>"
THEMES = (("send", "sent"), ("pottery", "studio"), ("invoice", "bill"), ("fair", "stall"), ("spreadsheet", "xlsx"), ("recipe",))


def mail(n, sender, to, subject, when, text="", page="", files=(), folder="INBOX", labels=None, answers=(), **headers):
    """One mail as a dictionary. `n` makes its Message-ID, `files` are the names of what comes with it."""
    m = EmailMessage()
    m["Message-ID"], m["From"], m["To"], m["Subject"] = "<%s@mail.example.com>" % n, sender, to, subject
    if when:
        m["Date"] = format_datetime(datetime.fromisoformat(when).replace(tzinfo=timezone.utc))
    if answers:
        m["References"], m["In-Reply-To"] = " ".join("<%s@mail.example.com>" % a for a in answers), "<%s@mail.example.com>" % answers[-1]
    if labels is not None:
        m["X-Gmail-Labels"] = ",".join(labels)
    for k, v in headers.items():
        m[k.replace("_", "-")] = v
    if text or not page:
        m.set_content(text or "\n")
    if page:
        (m.add_alternative if text else m.set_content)(page, subtype="html")
    for name in files:
        m.add_attachment(b"%PDF made up " * 300, maintype="application", subtype="octet-stream", filename=name)
    return {"n": n, "raw": m.as_bytes(), "when": when, "from": sender, "to": to, "subject": subject, "folder": folder, "files": files}


def mbox(path, mails, opening="From 1234567890123456789@xxx %s +0000 %s"):
    """An mbox file as a Google download has it: lines that begin with "From " are marked with ">"."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as f:
        for m in mails:
            t = datetime.fromisoformat(m["when"] or "2026-01-01 00:00")
            line = opening % (t.strftime("%a %b %d %H:%M:%S"), t.year) if "%s" in opening else opening
            f.write(line.encode() + b"\n" + re.sub(rb"(?m)^(>*From )", rb">\1", m["raw"]).rstrip(b"\n") + b"\n\n")
    return str(path)


def maildir(folder, mails, flags="S"):
    for m in mails:
        d = Path(folder) / ("" if m["folder"] == "INBOX" else "." + m["folder"].replace("/", ".")) / "cur"
        for x in (d, d.parent / "new", d.parent / "tmp"):
            x.mkdir(parents=True, exist_ok=True)
        (d / ("%s.host:2,%s" % (m["n"], flags))).write_bytes(m["raw"])
    return str(folder)


def app(folder, mails, without=(), header=True):
    """The same mails in the Mail app, numbered from 5001. Those in `without` have no file: not downloaded yet."""
    folder, boxes, people, rows, to = Path(folder), {}, {}, [], []

    def person(value):
        name, address = getaddresses([value])[0]
        return people.setdefault((address, name), len(people) + 1)
    for i, m in enumerate(mails, 1):
        box = boxes.setdefault("imap://ACCOUNT-1/" + m["folder"].replace(" ", "%20").replace("[", "%5B").replace("]", "%5D"), len(boxes) + 1)
        rows.append((i, 5000 + i, i, "", person(m["from"]), int(at(m["when"])), box, i))
        to += [(i, person(x)) for x in m["to"].split(", ")]
        if m["n"] not in without:
            d = folder / "ACCOUNT-1" / "Box.mbox" / str(i // 1000) / "Messages"
            d.mkdir(parents=True, exist_ok=True)
            (d / ("%d.emlx" % i)).write_bytes(b"%d\n" % len(m["raw"]) + m["raw"] + b"<?xml version='1.0'?><plist></plist>")
    make(folder / "MailData" / "Envelope Index",
         "CREATE TABLE mailboxes(ROWID INTEGER PRIMARY KEY, url TEXT); CREATE TABLE addresses(ROWID INTEGER PRIMARY KEY, address TEXT, comment TEXT);"
         "CREATE TABLE subjects(ROWID INTEGER PRIMARY KEY, subject TEXT); CREATE TABLE labels(message_id INTEGER, mailbox_id INTEGER);"
         "CREATE TABLE recipients(ROWID INTEGER PRIMARY KEY, message INTEGER, address INTEGER, type INTEGER, position INTEGER);"
         "CREATE INDEX of_message ON recipients(message); CREATE TABLE attachments(ROWID INTEGER PRIMARY KEY, message INTEGER, attachment_id TEXT, name TEXT);"
         "CREATE TABLE messages(ROWID INTEGER PRIMARY KEY, message_id INTEGER, subject INTEGER, subject_prefix TEXT, sender INTEGER, date_received INTEGER,"
         " mailbox INTEGER, conversation_id INTEGER, deleted INTEGER DEFAULT 0, type INTEGER DEFAULT 0);"
         + ("CREATE TABLE message_global_data(ROWID INTEGER PRIMARY KEY, message_id INTEGER UNIQUE, message_id_header TEXT);" if header else ""),
         [("INSERT INTO mailboxes(url, ROWID) VALUES(?,?)", boxes.items()), ("INSERT INTO addresses VALUES(?,?,?)", [(n, *k) for k, n in people.items()]),
          ("INSERT INTO subjects VALUES(?,?)", [(i, m["subject"]) for i, m in enumerate(mails, 1)]),
          ("INSERT INTO messages(ROWID, message_id, subject, subject_prefix, sender, date_received, mailbox, conversation_id) VALUES(?,?,?,?,?,?,?,?)", rows),
          ("INSERT INTO recipients(message, address, type, position) VALUES(?,?,0,0)", to),
          ("INSERT INTO attachments(message, name) VALUES(?,?)", [(i, x) for i, m in enumerate(mails, 1) for x in (*m["files"], "logo.png")]),
          *([("INSERT INTO message_global_data(message_id, message_id_header) VALUES(?,?)",
              [(5000 + i, "<%s@mail.example.com>" % m["n"]) for i, m in enumerate(mails, 1)])] if header else [])])
    return str(folder)


# ------------------------------------------------------------------ what tests/questions/mail.json asks about

STUDIO, MARKET = "Fakeville Pottery Studio <studio@clay.example.net>", "Craft Market News <news@market.example.net>"
LISTED = {"List_Unsubscribe": "<https://market.example.net/out>"}


def asked():
    """A few mails between people, among many more newsletters that use the same words."""
    out = [
        mail("invoice", STUDIO, ME, "Your kiln firing in March", "2026-03-12 10:00", "Dear member,\nthank you for firing with us. The bill is attached, please pay within 14 days.",
             files=["invoice-0312.pdf"], **LISTED),
        mail("no-invoice", STUDIO, ME, "About the course", "2026-03-10 10:00", "Your invoice for the pottery course follows on Thursday, our printer is broken."),
        mail("fair-asks", PAT, ME, "The craft fair", "2026-04-02 09:00", "Are you coming to the fair, and shall we share a stall?"),
        mail("fair-sent", ME, PAT, "Re: The craft fair", "2026-04-02 18:30", "Yes to the fair. I bring twenty bowls and the blue tablecloth, you bring the cash box.",
             folder="[Gmail]/Sent Mail", labels=["Sent"], answers=["fair-asks"]),
        mail("fair-again", PAT, ME, "Re: The craft fair", "2026-04-03 08:00", "Good. The fair opens for sellers at seven, Pat", answers=["fair-asks", "fair-sent"]),
        mail("recipes", ROBIN, ME, "As promised", "2026-02-07 12:00", "Here it is, tell me what you think.", files=["glaze recipes.xlsx"]),
        mail("kiln-old", ROBIN, ME, "Kiln shelf", "2026-01-11 12:00", "The kiln shelf is cracked, can you order a new kiln shelf?"),
        mail("kiln-new", ROBIN, ME, "Kiln again", "2026-05-20 12:00", "The new kiln shelf fits."),
        mail("kiln-sale", MARKET, ME, "Kiln week", "2026-06-20 12:00", "Any kiln, any kiln shelf: the kiln sale ends on Sunday.", **LISTED),
        mail("dinner", PAT, ME, "Dinner", "2026-02-14 12:00", "Dinner at eight, bring Robin.")]
    day = datetime(2026, 1, 2, 7, 0)
    for i in range(60):
        out.append(mail("news-%d" % i, *((STUDIO, ME, "Pottery studio news %d" % i) if i % 4 == 0 else (MARKET, ME, "Craft fair of the week %d" % i)),
                        (day + timedelta(days=2 * i)).strftime("%Y-%m-%d %H:%M"),
                        "Every fair, every stall. Sell at the fair, send us your pictures. " * 3 if i % 4 else
                        "New at the pottery studio: pay your studio invoice online, sign up for the spring course. " * 3, **LISTED))
    return out


def questions(folder, book):
    """Mail in one file, as on a computer without the Mail app."""
    return {"folder": False, "mbox": mbox(Path(folder) / "Takeout" / "Mail" / "All mail Including Spam and Trash.mbox", asked())}
