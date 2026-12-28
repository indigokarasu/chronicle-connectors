"""A made-up call history."""
from stores import APPLE, KIM, PAT, ROBIN, at, make, run_sql

STUDIO, STRANGER = "+12025550160", "+12025550161"                       # in no address book
THEMES = (("talk", "speak", "conversation"),)


def build(path):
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


def options(folder, book):
    return {"db": build(folder / "calls.storedata"), "contacts": book}


def call(db, number, when, seconds, who, mine=0, answered=None, name=None, kind=1):
    """One more call. An iPhone says "answered" only of calls that came in."""
    run_sql(db, "INSERT INTO ZCALLRECORD VALUES(?,?,?,?,?,?,?,?,?,?)", (
        number, at(when) - APPLE, seconds, who, name, mine, int(bool(seconds) and not mine) if answered is None else answered, kind,
        "com.apple.Telephony" if kind == 1 else "com.apple.FaceTime", "Q%d" % number))


def questions(folder, book):
    """The same store with more calls in it, the last one with Pat missed."""
    o = options(folder, book)
    rows = [(20, "2026-01-12 08:15", 95, STUDIO, 1), (21, "2026-01-14 17:00", 610, ROBIN, 1), (22, "2026-01-20 18:30", 1805, PAT, 0),
            (23, "2026-01-23 09:10", 0, STRANGER, 0), (24, "2026-01-27 12:40", 0, ROBIN, 0), (25, "2026-01-28 10:05", 0, STRANGER, 0),
            (26, "2026-01-28 19:20", 245, ROBIN, 0), (27, "2026-02-03 16:45", 1260, PAT, 0), (28, "2026-02-05 11:00", 0, PAT, 1),
            (29, "2026-02-06 13:30", 4, PAT, 0), (30, "2026-02-09 14:20", 0, PAT, 0), (31, "2026-02-09 14:21", 0, PAT, 0),
            (32, "2026-02-10 09:00", 33, KIM, 0), (33, "2026-02-11 15:00", 0, STRANGER, 0)]
    for row in rows:
        call(o["db"], *row)
    return o
