"""The calls connector: what it returns and what it leaves out."""
import json
import re
import unittest

import stores
import test_with_chronicle as chronicle
from base import UTC, Base, common, listed
from stores import calls

import calls_connector


class TestCalls(Base):
    def make(self, **o):
        db = self.dir / "calls.storedata"
        if not db.exists():
            calls.build(db)
        return calls_connector.connector({"db": str(db), "contacts": self.book, **UTC, **o})

    def test_what_a_call_says(self):
        r = {r["id"]: r for r in listed(self.make())}
        self.assertEqual(r["C1"]["title"], "Call from Pat Testley")
        self.assertEqual(r["C1"]["text"], "incoming phone call on Friday 2026-01-02, 9:00 AM\na conversation, they did speak: talked for 12 min 34 s\n"
                                          "number: +12025550101")
        self.assertEqual((r["C2"]["title"], r["C2"]["text"].split("\n")[1]), ("Missed call from K MOCKFORD", "not answered"))
        self.assertEqual((r["C3"]["title"], r["C3"]["text"].split("\n")[1]), ("Called Pat Testley, not reached", "nobody picked up"))
        self.assertEqual((r["C4"]["title"], r["C4"]["text"].split("\n")[1]),
                         ("Called Pat Testley, Robin Samplewood", "a conversation, they did speak: talked for 1 h 2 min"))
        self.assertEqual(r["call-5"]["title"], "Call from an unknown number")

    def more(self, *rows, **o):
        """{id: record} of these calls, added to the store."""
        c = self.make(**o)
        for row in rows:
            calls.call(c.o["db"], *row)
        return {r["id"]: r for r in listed(c)}

    def test_who_talked(self):
        r = self.more((20, "2026-02-01 09:00", 9, stores.PAT), (21, "2026-02-01 10:00", 10, stores.PAT), (22, "2026-02-01 11:00", 4, stores.PAT, 1),
                      (23, "2026-02-01 12:00", 0, stores.PAT, 0, 1), (24, "2026-02-01 13:00", None, stores.PAT))
        self.assertEqual([(r["Q%d" % n]["title"], r["Q%d" % n]["text"].split("\n")[1]) for n in range(20, 25)], [
            ("Call from Pat Testley", "connected for only 9 s"), ("Call from Pat Testley", "a conversation, they did speak: talked for 10 s"),
            ("Called Pat Testley", "connected for only 4 s"),
            ("Missed call from Pat Testley", "not answered"),            # taken by the phone, for a message, and not by the person
            ("Missed call from Pat Testley", "not answered")])
        for n in (20, 22, 23, 24):                                       # a search by words reads over a "not"
            self.assertNotRegex(r["Q%d" % n]["text"], "(?i)talk|spoke|speak|conversation")

    def test_one_result_a_day_for_one_person(self):
        r = self.more((20, "2026-02-01 09:00", 0, stores.PAT), (21, "2026-02-01 10:00", 60, "2025550101"), (22, "2026-02-02 10:00", 60, stores.PAT),
                      (23, "2026-02-01 11:00", 60, stores.ROBIN), (24, "2026-01-05 13:00", 60, None))
        self.assertEqual(r["Q20"]["group"], r["Q21"]["group"])
        self.assertEqual(len({r[i]["group"] for i in ("C1", "C3", "C4", "Q21", "Q22", "Q23")}), 6)
        self.assertFalse([i for i in ("call-5", "Q24") if "group" in r[i]])          # nobody knows whether these are one person

    def test_only_strangers_who_were_missed_rank_lower(self):
        r = self.more((20, "2026-02-01 09:00", 0, calls.STRANGER), (21, "2026-02-01 10:00", 60, calls.STUDIO), (22, "2026-02-01 11:00", 0, calls.STUDIO, 1),
                      (23, "2026-02-01 12:00", 60, calls.STUDIO, 1), (24, "2026-02-01 13:00", 0, stores.PAT), (25, "2026-02-01 14:00", 0, None),
                      (26, "2026-02-01 15:00", 0, calls.STRANGER, 0, 0, "(202) 555-0161"))
        lower = re.compile(self.make().describe()["suggest"]["demote"], re.I)        # as Chronicle reads it: the title, a line, the text
        self.assertEqual({i for i, x in r.items() if lower.search("%s\n%s" % (x["title"], x["text"]))}, {"Q20", "Q25", "Q26"})

    def test_how_complete_it_is(self):
        self.assertEqual(self.make().health()["coverage"], {"from": "2026-01-02", "unnamed": 1, "left_out": 0})
        self.assertEqual(self.make(contacts="").health()["coverage"]["unnamed"], 4)
        self.assertEqual(self.make(known_only=True, start="2026-01-03").health()["coverage"], {"from": "2026-01-03", "unnamed": 0, "left_out": 3})
        self.assertEqual(self.make(start="2027-01-01").health()["coverage"], {"unnamed": 0, "left_out": 5})

    def test_left_out(self):
        self.assertEqual({r["id"] for r in listed(self.make(skip=["Pat Testley"]))}, {"C2", "call-5"})
        self.assertEqual({r["id"] for r in listed(self.make(known_only=True))}, {"C1", "C3", "C4"})

    def test_keep_expired_lists_only_what_is_new(self):
        c = self.make(keep_expired=True)
        first = c.changes(None, 50)
        self.assertNotIn("full", first)
        self.assertEqual(c.changes(first["next"], 50)["records"], [])
        self.assertEqual(c.changes(first["next"], 50)["next"], first["next"])
        stores.run_sql(c.o["db"], "INSERT INTO ZCALLRECORD VALUES(6, 789000000, 5, ?, NULL, 0, 1, 1, 'com.apple.Telephony', 'C6')", (stores.PAT,))
        self.assertEqual([r["id"] for r in c.changes(first["next"], 50)["records"]], ["C6"])

    def test_a_new_skip_lists_everything_once_more(self):
        end = self.make(keep_expired=True).changes(None, 50)["next"]
        c, ids, since = self.make(keep_expired=True, skip=["Pat Testley"]), [], end
        while True:                                          # so that Chronicle drops what is now to be left out
            r = c.changes(since, 1)
            self.assertTrue(r["full"])
            ids += [x["id"] for x in r["records"]]
            if not r["more"]:
                break
            since = r["next"]
        self.assertEqual(ids, ["C2", "call-5"])


def follow(c, since=None, page=2):
    """(ids, ids named as deleted, cursor, whether the list was a whole one), by paging as Chronicle does."""
    ids, gone, full = [], [], False
    while True:
        r = c.changes(since, page)
        ids, gone, full, since = ids + [x["id"] for x in r["records"]], gone + r["deleted"], full or r.get("full", False), r.get("next")
        if not r["more"]:
            return ids, gone, since, full


class TestAnUpdate(Base):
    """From a memory that release 1.0.0 filled. The Mac forgets calls, and then that memory is the only place that has them:
    nothing here may say that a call is gone, and nothing may be a whole list."""

    def setUp(self):
        super().setUp()
        self.o = {**UTC, "db": calls.build(self.dir / "calls.storedata"), "contacts": self.book, "keep_expired": True}
        # what 1.0.0 left behind: eight letters for its options, and the row of the last call
        first = {"start": "", "timezone": "UTC", "db": self.o["db"], "skip": [], "known_only": False, "contacts": self.book, "keep_expired": True}
        self.mark = common.short_hash(json.dumps(first, sort_keys=True))[:8]
        self.end = self.mark + ":5"

    def make(self, **o):
        return calls_connector.connector({**self.o, **o})

    def forget(self, where):
        stores.run_sql(self.o["db"], "DELETE FROM ZCALLRECORD WHERE " + where)

    def test_what_is_still_there_is_listed_once_more_and_nothing_goes(self):
        self.forget("Z_PK < 3")
        for page in (1, 2, 50):
            ids, gone, since, full = follow(self.make(), self.end, page)
            self.assertEqual((ids, gone, full), (["C3", "C4", "call-5"], [], False))
            self.assertEqual(follow(self.make(), since, page), ([], [], since, False))
        calls.call(self.o["db"], 6, "2026-02-01 09:00", 60, stores.PAT)
        self.assertEqual(follow(self.make(), since)[:2], (["Q6"], []))

    def test_when_the_mac_has_forgotten_all_of_them(self):
        self.forget("1")
        ids, gone, since, full = follow(self.make(), self.end)
        self.assertEqual((ids, gone, full), ([], [], False))
        calls.call(self.o["db"], 6, "2026-02-01 09:00", 60, stores.PAT)
        self.assertEqual(follow(self.make(), since)[:2], (["Q6"], []))

    def test_going_back_to_the_first_release(self):
        """1.0.0 takes what stands after the mark for the row of a call."""
        since = follow(self.make(), self.end)[2]
        self.assertEqual((since[:9], int(since[9:])), (self.mark + ":", 5))

    def test_a_new_store_counts_from_one_again(self):
        since = follow(self.make(), self.end)[2]
        self.forget("1")
        calls.call(self.o["db"], 1, "2026-02-01 09:00", 60, stores.PAT)
        calls.call(self.o["db"], 2, "2026-02-02 09:00", 60, stores.PAT)
        ids, gone, since, full = follow(self.make(), since)
        self.assertEqual((ids, gone, full), (["Q1", "Q2"], [], False))
        self.assertEqual(follow(self.make(), since)[0], [])

    def test_what_is_left_out_goes_also_when_the_list_starts_from_nothing(self):
        every = {"C1", "C2", "C3", "C4", "call-5"}
        for more in ({"skip": ["Pat Testley"]}, {"known_only": True}, {"start": "2026-01-04"}, {}):
            ids, gone, _since, full = follow(self.make(**more))
            self.assertEqual((set(ids) | set(gone), set(ids) & set(gone), full), (every, set(), False), more)
            self.assertEqual(ids, [r["id"] for r in listed(self.make(**more))])
            self.assertEqual(bool(gone), bool(more))
        self.assertEqual(follow(self.make(keep_expired=False, skip=["Pat Testley"]))[1:], ([], None, True))      # a whole list says it


@unittest.skipUnless(chronicle.CHRONICLE, "CHRONICLE does not name a checkout of Chronicle")
class TestInMemory(Base):
    """From a refresh to a search, with calls that the Mac has forgotten."""

    def setUp(self):
        super().setUp()
        self.options = {**calls.questions(self.dir / "store", self.book), **UTC}

    def memory(self, **o):
        return chronicle.remember(self, self.dir / "home", {"calls": {**self.options, **o}})

    def refresh(self, m):
        rep = m.refresh()
        self.assertEqual(rep["problems"], [])
        return rep["sources"]["calls"]

    def inside(self, m):
        c = m.recall.index.writer()
        try:
            return {r[0] for r in c.execute("SELECT rid FROM docs WHERE source = 'calls'")}
        finally:
            c.close()

    def forget(self, where):
        stores.run_sql(self.options["db"], "DELETE FROM ZCALLRECORD WHERE " + where)

    def test_forgotten_calls_stay(self):
        m = self.memory(keep_expired=True)
        every = self.refresh(m)["records"]
        self.forget("Z_PK < 25")
        calls.call(self.options["db"], 40, "2026-02-12 08:00", 300, stores.ROBIN)
        rep = self.refresh(m)
        self.assertEqual((rep["new"], rep["changed"], rep["gone"], rep["records"]), (1, 0, 0, every + 1))
        self.assertTrue({"C1", "Q22", "Q40"} <= self.inside(m))
        c = m.recall.index.writer()                                      # Chronicle has new rules for masking: everything is read anew
        c.execute("UPDATE state SET v = 'other rules' WHERE k = 'made_by:calls'")
        c.commit()
        c.close()
        self.assertEqual(self.refresh(m)["records"], every + 1)

    def test_what_is_skipped_goes_when_keeping_begins_or_the_rules_change(self):
        for before in ({}, {"keep_expired": True}):
            m = self.memory(**before)
            self.refresh(m)
            c = m.recall.index.writer()
            c.execute("UPDATE state SET v = 'other rules' WHERE k = 'made_by:calls'")
            c.commit()
            c.close()
            m = self.memory(keep_expired=True, skip=["Pat Testley"], start="2026-01-05")
            self.refresh(m)
            self.assertEqual(self.inside(m), {"call-5", "Q20", "Q21", "Q23", "Q24", "Q25", "Q26", "Q32", "Q33"}, before)


if __name__ == "__main__":
    unittest.main()
