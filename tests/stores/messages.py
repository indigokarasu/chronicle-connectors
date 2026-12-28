"""A made-up Messages database."""
from stores import APPLE, KIM, PAT, ROBIN, SPAMMER, at, make, run_sql

COURIER, NEIGHBOUR, CODES = "+12025550150", "+12025550151", "55501"      # in no address book
THEMES = (("parcel", "courier"),)


def typedstream(text):
    """The few bytes of an attributedBody that matter: a class name, then '+', a length, and the text."""
    b = text.encode()
    size = bytes([len(b)]) if len(b) < 0x80 else b"\x81" + len(b).to_bytes(2, "little")
    return b"\x04\x0bstreamtyped\x81\xe8\x03\x84\x01@\x84\x84\x84\x12NSAttributedString\x00\x84\x84\x08NSObject\x00\x85\x92\x84\x84\x84\x08NSString\x01\x94\x84\x01+" + size + b + b"\x86\x84"


CHATS = [  # number, identifier, name, style (45 one person, 43 a group), filter, people
    (1, PAT, None, 45, 0, [PAT]), (2, "pat@example.com", None, 45, 0, ["pat@example.com"]), (3, "chat100200300", "Kiln club", 43, 0, [PAT, ROBIN]),
    (4, KIM, None, 45, 1, [KIM]), (5, SPAMMER, None, 45, 2, [SPAMMER]), (6, PAT, None, 45, 0, [PAT])]


def build(path):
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


def options(folder, book):
    return {"db": build(folder / "chat.db"), "contacts": book}


def chat(db, number, who):
    """One more chat with one person, whose handle gets the same number."""
    run_sql(db, "INSERT INTO handle VALUES(?,?)", (number, who))
    run_sql(db, "INSERT INTO chat VALUES(?,?,NULL,45,0)", (number, who))
    run_sql(db, "INSERT INTO chat_handle_join VALUES(?,?)", (number, number))


def say(db, number, when, text, chat=1, handle=0):
    """One more message, from `handle` or, without one, from me."""
    nanos = int((at(when) - APPLE) * 1e9)
    run_sql(db, "INSERT INTO message(ROWID, text, date, is_from_me, handle_id) VALUES(?,?,?,?,?)", (number, text, nanos, not handle, handle))
    run_sql(db, "INSERT INTO chat_message_join VALUES(?,?,?)", (chat, number, nanos))


def questions(folder, book):
    """The same store with a busy day, and with numbers that are in no address book."""
    o = options(folder, book)
    for number, who in ((11, COURIER), (12, NEIGHBOUR), (13, CODES)):
        chat(o["db"], number, who)
    pat, robin = 1, 2
    busy = [("09:00", pat, "Good morning, the kettle is on"), ("09:02", 0, "On my way with bread"), ("11:30", pat, "Did you see the heron by the canal?")]
    busy += [("13:%02d" % i, pat if i % 2 else 0, "Row %d of the hedge is done, the long one by the fence comes after lunch and tea" % i) for i in range(14)]
    busy += [("15:40", pat, "Shall we meet at the bridge at half past four?"), ("15:41", 0, "Yes, by the north steps")]
    busy += [("20:%02d" % i, 0 if i % 2 else pat, "Song %d on the old radio was a good one, the one with the slow trumpet at the end" % i) for i in range(14)]
    rows = [(1, "2026-01-06 " + t, handle, text) for t, handle, text in busy]
    rows += [(1, "2026-01-14 18:15", pat, "The deposit for the studio is paid, half of it comes back in June"),
             (3, "2026-01-15 12:00", robin, "Who can meet the new members on Friday?"),
             (1, "2026-02-03 07:50", 0, "Happy birthday, Pat!"),
             (11, "2026-02-04 08:00", 11, "Your parcel arrives today"), (13, "2026-02-04 08:01", 13, "Your parcel arrives today"),
             (12, "2026-02-04 08:02", 12, "Your parcel arrives today"), (12, "2026-02-04 08:30", 0, "Thank you, I will come over"),
             (4, "2026-02-05 09:00", 3, "We are open until six")]
    for i, (number, when, handle, text) in enumerate(rows, 1000):
        say(o["db"], i, when, text, number, handle)
    return o
