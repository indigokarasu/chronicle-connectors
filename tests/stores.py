"""Made-up stores for the tests, with the tables and columns that the connectors read.

Nobody here is real. Numbers are from the range set aside for fiction (555-0100 to 555-0199), addresses from example.com.
"""
import json
import plistlib
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path

APPLE = 978307200
PAT, ROBIN, KIM, SPAMMER = "+12025550101", "+12025550102", "+12025550103", "+12025550199"


def at(text) -> float:
    """Seconds since 1970 of a time in UTC, such as "2026-01-02 09:00"."""
    return datetime.fromisoformat(text).replace(tzinfo=timezone.utc).timestamp()


def make(path, script, rows=()):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(path)
    c.executescript(script)
    for sql, values in rows:
        c.executemany(sql, values)
    c.commit()
    c.close()
    return str(path)


def run_sql(path, sql, values=()):
    c = sqlite3.connect(path)
    c.execute(sql, values)
    c.commit()
    c.close()


def contacts(folder):
    make(Path(folder) / "Sources" / "A" / "AddressBook-v22.abcddb",
         "CREATE TABLE ZABCDRECORD(Z_PK INTEGER PRIMARY KEY, ZFIRSTNAME, ZLASTNAME, ZORGANIZATION, ZNICKNAME);"
         "CREATE TABLE ZABCDPHONENUMBER(Z_PK INTEGER PRIMARY KEY, ZOWNER, ZFULLNUMBER);"
         "CREATE TABLE ZABCDEMAILADDRESS(Z_PK INTEGER PRIMARY KEY, ZOWNER, ZADDRESS);",
         [("INSERT INTO ZABCDRECORD VALUES(?,?,?,?,?)", [(1, "Pat", "Testley", None, None), (2, "Robin", "Samplewood", None, None),
                                                        (3, None, None, "Fakeville Kiln Works", None)]),
          ("INSERT INTO ZABCDPHONENUMBER(ZOWNER, ZFULLNUMBER) VALUES(?,?)", [(1, "(202) 555-0101"), (2, "202-555-0102")]),
          ("INSERT INTO ZABCDEMAILADDRESS(ZOWNER, ZADDRESS) VALUES(?,?)", [(1, "Pat@Example.com")])])
    return str(folder)


# ------------------------------------------------------------------ Messages

def typedstream(text):
    """The few bytes of an attributedBody that matter: a class name, then '+', a length, and the text."""
    b = text.encode()
    size = bytes([len(b)]) if len(b) < 0x80 else b"\x81" + len(b).to_bytes(2, "little")
    return b"\x04\x0bstreamtyped\x81\xe8\x03\x84\x01@\x84\x84\x84\x12NSAttributedString\x00\x84\x84\x08NSObject\x00\x85\x92\x84\x84\x84\x08NSString\x01\x94\x84\x01+" + size + b + b"\x86\x84"


CHATS = [  # number, identifier, name, style (45 one person, 43 a group), filter, people
    (1, PAT, None, 45, 0, [PAT]), (2, "pat@example.com", None, 45, 0, ["pat@example.com"]), (3, "chat100200300", "Kiln club", 43, 0, [PAT, ROBIN]),
    (4, KIM, None, 45, 1, [KIM]), (5, SPAMMER, None, 45, 2, [SPAMMER]), (6, PAT, None, 45, 0, [PAT])]


def messages(path):
    long = "The glaze recipe: " + "ash, feldspar, silica; " * 20
    rows = [  # number, chat, time, mine, from, text, body, files, reaction, kind, unsent
        (1, 1, "2026-01-02 09:00", 0, PAT, "Is the pottery fair on Saturday?", None, 0, 0, 0, 0),
        (2, 1, "2026-01-02 09:01", 1, None, None, typedstream("Yes, in Exampleton. Door code: 4821"), 0, 0, 0, 0),
        (3, 1, "2026-01-02 09:02", 0, PAT, "Loved “Yes, in Exampleton”", None, 0, 2000, 0, 0),
        (4, 6, "2026-01-02 09:05", 0, PAT, "\ufffc", None, 1, 0, 0, 0),
        (5, 3, "2026-01-02 10:00", 0, ROBIN, None, typedstream(long), 0, 0, 0, 0),
        (6, 3, "2026-01-02 10:01", 0, ROBIN, None, None, 0, 0, 1, 0),
        (7, 3, "2026-01-03 10:01", 1, None, "I will bring the bowls", None, 0, 0, 0, 0),
        (8, 4, "2026-01-03 11:00", 0, KIM, "Your library book is ready", None, 0, 0, 0, 0),
        (9, 5, "2026-01-03 12:00", 0, SPAMMER, "You have won a yacht", None, 0, 0, 0, 0),
        (10, 1, "2026-01-04 08:00", 1, None, None, None, 0, 0, 0, 1),
        (11, 2, "2026-01-05 08:00", 0, "pat@example.com", "Writing from my other address", None, 0, 0, 0, 0)]
    handles = {PAT: 1, ROBIN: 2, KIM: 3, SPAMMER: 4, "pat@example.com": 5}
    return make(path, "CREATE TABLE chat(ROWID INTEGER PRIMARY KEY, chat_identifier TEXT, display_name TEXT, style INTEGER, is_filtered INTEGER);"
                "CREATE TABLE handle(ROWID INTEGER PRIMARY KEY, id TEXT);"
                "CREATE TABLE chat_handle_join(chat_id INTEGER, handle_id INTEGER);"
                "CREATE TABLE chat_message_join(chat_id INTEGER, message_id INTEGER, message_date INTEGER);"
                "CREATE TABLE message(ROWID INTEGER PRIMARY KEY, text TEXT, attributedBody BLOB, date INTEGER, is_from_me INTEGER, handle_id INTEGER,"
                " cache_has_attachments INTEGER, associated_message_type INTEGER, item_type INTEGER, date_retracted INTEGER, is_spam INTEGER);",
                [("INSERT INTO handle VALUES(?,?)", [(n, h) for h, n in handles.items()]),
                 ("INSERT INTO chat VALUES(?,?,?,?,?)", [c[:5] for c in CHATS]),
                 ("INSERT INTO chat_handle_join VALUES(?,?)", [(c[0], handles[h]) for c in CHATS for h in c[5]]),
                 ("INSERT INTO message VALUES(?,?,?,?,?,?,?,?,?,?,0)", [
                     (r[0], r[5], r[6], int((at(r[2]) - APPLE) * 1e9), r[3], handles.get(r[4], 0), r[7], r[8], r[9], r[10]) for r in rows]),
                 ("INSERT INTO chat_message_join VALUES(?,?,?)", [(r[1], r[0], int((at(r[2]) - APPLE) * 1e9)) for r in rows]
                  + [(6, 1, int((at("2026-01-02 09:00") - APPLE) * 1e9))])])


# ------------------------------------------------------------------ WhatsApp

def whatsapp(folder):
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


# ------------------------------------------------------------------ calls and voicemails

def calls(path):
    rows = [  # number, time, length, address, name, mine, answered, kind, service, id
        (1, "2026-01-02 09:00", 754, PAT, "", 0, 1, 1, "com.apple.Telephony", "C1"), (2, "2026-01-03 10:00", 0, KIM, "K MOCKFORD", 0, 0, 1, "com.apple.Telephony", "C2"),
        (3, "2026-01-03 11:00", 0, PAT, None, 1, 0, 1, "com.apple.Telephony", "C3"), (4, "2026-01-04 12:00", 3725, "pat@example.com", None, 1, 1, 8, "com.apple.FaceTime", "C4"),
        (5, "2026-01-05 12:00", 40, None, None, 0, 1, 1, "com.apple.Telephony", None)]
    return make(path, "CREATE TABLE ZCALLRECORD(Z_PK INTEGER PRIMARY KEY, ZDATE, ZDURATION, ZADDRESS, ZNAME, ZORIGINATED, ZANSWERED, ZCALLTYPE, ZSERVICE_PROVIDER, ZUNIQUE_ID);"
                "CREATE TABLE ZHANDLE(Z_PK INTEGER PRIMARY KEY, ZVALUE);"
                "CREATE TABLE Z_2REMOTEPARTICIPANTHANDLES(Z_2REMOTEPARTICIPANTCALLS INTEGER, Z_4REMOTEPARTICIPANTHANDLES INTEGER);",
                [("INSERT INTO ZCALLRECORD VALUES(?,?,?,?,?,?,?,?,?,?)", [(r[0], at(r[1]) - APPLE, *r[2:]) for r in rows]),
                 ("INSERT INTO ZHANDLE VALUES(?,?)", [(1, PAT), (2, ROBIN), (3, "2025550101")]),
                 ("INSERT INTO Z_2REMOTEPARTICIPANTHANDLES VALUES(?,?)", [(1, 3), (4, 2)])])


def whole(text):
    """A transcript as one object, as Apple archives it."""
    U = plistlib.UID
    return plistlib.dumps({"$version": 100000, "$archiver": "NSKeyedArchiver", "$top": {"root": U(1)}, "$objects": [
        "$null", {"transcriptionString": U(2), "confidence": 0.9, "$class": U(3)}, text, {"$classname": "VMVoicemailTranscript"}]}, fmt=plistlib.FMT_BINARY)


def pieces(*texts):
    """A transcript as a list of pieces."""
    U, n = plistlib.UID, len(texts)
    return plistlib.dumps({"$version": 100000, "$archiver": "NSKeyedArchiver", "$top": {"root": U(1)}, "$objects": [
        "$null", {"NS.objects": [U(2 + i) for i in range(n)], "$class": U(2 + 2 * n)}, *({"text": U(2 + n + i), "confidence": 0.8} for i in range(n)),
        *texts, {"$classname": "NSArray"}]}, fmt=plistlib.FMT_BINARY)


def voicemails(path):
    rows = [  # number, time, deleted, length, from, box, newer box, provider, transcript
        (1, "2026-01-02 09:00", None, 21.4, PAT, 2, 0, "com.apple.coretelephony", pieces("Hi, the glaze", "has arrived.")),
        (2, "2026-01-03 09:00", None, 9.0, KIM, 2, 0, "com.apple.coretelephony", whole("Your book on heather honey is ready")),
        (3, "2026-01-03 10:00", None, 3.0, SPAMMER, 1, -1, "com.apple.coretelephony", whole("You have won a yacht")),
        (4, "2026-01-03 11:00", "2026-01-04 09:00", 5.0, "", 2, -1, "com.apple.coretelephony", None),
        (5, "2026-01-05 09:00", None, 2.0, PAT, 0, None, "com.apple.telephonyutilities.callservicesd.FaceTimeProvider", None),
        (6, "2026-01-05 10:00", None, 2.0, PAT, 2, -1, "com.apple.coretelephony", whole("deleted on the phone"))]
    return make(path, "CREATE TABLE ZSTOREDMESSAGE(Z_PK INTEGER PRIMARY KEY, ZDATECREATED, ZDATEDELETED, ZDATEMODIFIED, ZDURATION, ZFROM, ZMAILBOXTYPE,"
                " ZMAILBOXTYPEV2, ZPROVIDER, ZTRANSCRIPT BLOB, ZRECORDUUID BLOB);",
                [("INSERT INTO ZSTOREDMESSAGE VALUES(?,?,?,?,?,?,?,?,?,?,?)", [
                    (r[0], at(r[1]) - APPLE, at(r[2]) - APPLE if r[2] else None, None, *r[3:], uuid.uuid5(uuid.NAMESPACE_DNS, str(r[0])).bytes) for r in rows])])


# ------------------------------------------------------------------ Mail

REPLY = "Sounds good, see you at the kiln.\n\nOn Fri, 2 Jan 2026 at 09:00, Pat Testley <pat@example.com> wrote:\n> Shall we fire the kiln on Sunday?\n> Pat\n"
PAGE = "<html><head><style>p{color:red}</style></head><body><p>The guild meets&nbsp;on <b>Tuesday</b>.</p><p>Bring clay.</p><blockquote>old words</blockquote></body></html>"


def mail(folder):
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


# ------------------------------------------------------------------ Keep

def keep(folder):
    folder = Path(folder) / "Takeout" / "Keep"
    folder.mkdir(parents=True, exist_ok=True)
    usec = lambda t: int(at(t) * 1e6)  # noqa: E731
    notes = {
        "Glaze": {"title": "Glaze", "textContent": "Ash glaze needs cone 10\r\n\r\n\r\n\r\nAsk Pat", "labels": [{"name": "Pottery"}],
                  "createdTimestampUsec": usec("2025-05-01 09:00"), "userEditedTimestampUsec": usec("2026-01-02 09:00"), "isTrashed": False, "isArchived": False},
        "List": {"title": "", "listContent": [{"text": "clay", "isChecked": True}, {"text": "sponge", "isChecked": False}],
                 "createdTimestampUsec": usec("2025-06-01 09:00"), "userEditedTimestampUsec": usec("2025-06-02 09:00"), "isTrashed": False, "isArchived": True},
        "Diary": {"title": "Diary", "textContent": "nobody may read this", "labels": [{"name": "Private"}], "createdTimestampUsec": usec("2025-07-01 09:00"),
                  "userEditedTimestampUsec": usec("2026-01-09 09:00"), "isTrashed": False, "isArchived": False},
        "Old": {"title": "Old", "textContent": "thrown away", "createdTimestampUsec": usec("2025-08-01 09:00"),
                "userEditedTimestampUsec": usec("2025-08-01 09:00"), "isTrashed": True, "isArchived": False},
        "Photo": {"title": "", "textContent": "", "attachments": [{"filePath": "a.jpg", "mimetype": "image/jpeg"}], "createdTimestampUsec": usec("2025-09-01 09:00"),
                  "userEditedTimestampUsec": usec("2025-09-01 09:00"), "isTrashed": False, "isArchived": False}}
    for name, n in notes.items():
        (folder / (name + ".json")).write_text(json.dumps(n), encoding="utf-8")
    (folder / "Labels.txt").write_text("Pottery\nPrivate\n")
    return str(folder.parent)


def keep_copy(path):
    return make(path, "CREATE TABLE notes(note_id TEXT, title TEXT, content TEXT, labels TEXT, created_at TEXT, updated_at TEXT, web_link TEXT, archived INTEGER);",
                [("INSERT INTO notes VALUES(?,?,?,?,?,?,?,?)", [
                    ("n1", "Glaze", "Ash glaze needs cone 10", "Pottery", "2025-05-01T09:00:00Z", "2026-01-02T09:00:00Z", "https://keep.example.com/n1", 0),
                    ("n2", "Diary", "nobody may read this", "Private, Home", "2025-07-01T09:00:00Z", "2026-01-09T09:00:00Z", None, 0)])])


# ------------------------------------------------------------------ AI chats

def claude_export(path, updated="2026-01-02T10:00:00.123456Z", answer="Cone 10, in reduction."):
    text = lambda t: [{"type": "text", "text": t}]  # noqa: E731
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps([
        {"uuid": "aaaa-1", "name": "Firing an ash glaze", "created_at": "2026-01-02T09:00:00Z", "updated_at": updated, "account": {"uuid": "z"}, "chat_messages": [
            {"uuid": "m1", "sender": "human", "created_at": "2026-01-02T09:00:00Z", "text": "", "content": text("How hot for an ash glaze?")},
            {"uuid": "m2", "sender": "assistant", "created_at": "2026-01-02T09:01:00Z", "text": "", "content": [
                {"type": "thinking", "thinking": "a private thought"}, {"type": "tool_use", "name": "web", "input": {"q": "x"}}, *text(answer)]}]},
        {"uuid": "aaaa-2", "name": "", "created_at": "2026-01-03T09:00:00Z", "updated_at": "2026-01-03T09:00:00Z", "chat_messages": []}]), encoding="utf-8")
    return str(path)


def chatgpt_export(path):
    def node(role, text, when, parent, **more):
        return {"parent": parent, "message": {"author": {"role": role}, "create_time": at(when), "content": {"content_type": "text", "parts": [text]}, **more}}
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps([{
        "id": "bbbb-1", "conversation_id": "bbbb-1", "title": "Beekeeping in winter", "create_time": at("2026-01-04 09:00"), "update_time": at("2026-01-04 09:10"),
        "current_node": "n4", "mapping": {
            "n0": {"parent": None, "message": None}, "n1": node("system", "hidden rules", "2026-01-04 09:00", "n0"),
            "n2": node("user", "Do bees sleep in winter?", "2026-01-04 09:01", "n1"),
            "n3": node("assistant", "an answer to the question as it was before", "2026-01-04 09:02", "n2"),
            "n5": node("assistant", "search(bees)", "2026-01-04 09:02", "n2", recipient="web.run"),
            "n4": node("assistant", "They cluster for warmth. \ue200cite\ue202turn0\ue201Heather honey helps.", "2026-01-04 09:03", "n5", recipient="all")}}, None, {}]), encoding="utf-8")
    return str(path)


def claude_code(folder):
    lines = [
        {"type": "custom-title", "customTitle": "Kiln timer", "sessionId": "s"}, {"type": "mode", "mode": "x"},
        {"type": "user", "timestamp": "2026-01-05T09:00:00.000Z", "cwd": "/tmp/kiln", "message": {"role": "user", "content": "<system-reminder>rules</system-reminder>\nWrite a kiln timer"}},
        {"type": "assistant", "timestamp": "2026-01-05T09:01:00.000Z", "message": {"role": "assistant", "content": [{"type": "thinking", "thinking": "hm"}]}},
        {"type": "assistant", "timestamp": "2026-01-05T09:01:01.000Z", "message": {"role": "assistant", "content": [{"type": "tool_use", "name": "Bash", "input": {}}]}},
        {"type": "user", "timestamp": "2026-01-05T09:01:02.000Z", "message": {"role": "user", "content": [{"type": "tool_result", "content": "PASSWORD=secret"}]}},
        {"type": "user", "timestamp": "2026-01-05T09:01:03.000Z", "isMeta": True, "message": {"role": "user", "content": "meta"}},
        {"type": "user", "timestamp": "2026-01-05T09:01:04.000Z", "message": {"role": "user", "content": "<task-notification>done</task-notification>"}},
        {"type": "assistant", "timestamp": "2026-01-05T09:02:00.000Z", "message": {"role": "assistant", "content": [{"type": "text", "text": "The timer counts down from cone 10."}]}}]
    d = Path(folder) / "-tmp-kiln"
    (d / "5" / "subagents").mkdir(parents=True, exist_ok=True)
    (d / "cccc-1.jsonl").write_text("\n".join(map(json.dumps, lines)) + "\nnot json\n", encoding="utf-8")
    (d / "5" / "subagents" / "x.jsonl").write_text(json.dumps(lines[2]), encoding="utf-8")
    return str(folder)


# ------------------------------------------------------------------ all of them

def everything(folder):
    """{connector: options}, with each store in a folder of its own."""
    d = Path(folder)
    book = contacts(d / "contacts")
    return {"messages": {"db": messages(d / "m" / "chat.db"), "contacts": book},
            "whatsapp": {"db": whatsapp(d / "w"), "contacts": book},
            "calls": {"db": calls(d / "c" / "calls.storedata"), "contacts": book},
            "voicemails": {"db": voicemails(d / "v" / "vm.sqlitedb"), "contacts": book},
            "mail": {"folder": mail(d / "mail")},
            "keep": {"folder": keep(d / "keep")},
            "ai_chats": {"exports": [claude_export(d / "ai" / "conversations.json"), chatgpt_export(d / "ai2" / "conversations.json")],
                         "claude_code": claude_code(d / "p")}}
