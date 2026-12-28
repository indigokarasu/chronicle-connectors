"""The messages connector: what it returns and what it leaves out."""
import re
import sqlite3
import time
import unittest
from pathlib import Path
from unittest import mock

import stores
import test_with_chronicle as chronicle
from base import UTC, Base, common, listed
from stores import messages

import messages_connector


class TestMessages(Base):
    def make(self, **o):
        db = self.dir / "chat.db"
        if not db.exists():
            messages.build(db)
        return messages_connector.connector({"db": str(db), "contacts": self.book, **UTC, **o})

    def test_a_day_of_a_chat_is_one_record(self):
        r = next(r for r in listed(self.make()) if r["title"] == "Pat Testley" and r["when"] == "2026-01-02")
        self.assertEqual(r["text"].split("\n"), ["(Friday 2026-01-02, from 9:00 AM)", "Pat Testley: Is the pottery fair on Saturday?", "me: Yes, in Exampleton. Door code: 4821",
                                                "Pat Testley: [attachment]"])       # two threads with one number, and no reaction
        self.assertEqual((r["type"], r["updated"]), ("conversation", "2026-01-02T09:05:00Z"))
        self.assertNotIn("0101", r["id"])

    def test_what_is_left_out(self):
        text = self.text(self.make())
        self.assertNotIn("yacht", text)                      # junk
        self.assertNotIn("Loved", text)                      # a reaction
        self.assertIn("ash, feldspar", text)                 # a text only the attributedBody holds, longer than 127 bytes
        self.assertIn("library book", text)
        self.assertNotIn("library book", self.text(self.make(skip_unknown=True)))
        self.assertEqual([r["when"] for r in listed(self.make(start="2026-01-05"))], ["2026-01-05"])

    def test_skip_takes_a_name_a_number_an_address_or_a_group(self):
        for who in ("pat testley", "202 555 0101"):
            c = self.make(skip=[who])
            self.assertEqual({r["title"] for r in listed(c)} - {stores.KIM}, set() if who[0] == "p" else {"Pat Testley"}, who)
            self.assertNotIn("bowls", self.text(c))          # nor a group they are in
        self.assertNotIn("other address", self.text(self.make(skip=["PAT@example.com"])))
        c = self.make(skip=["Kiln Club"])
        self.assertNotIn("Kiln club", self.titles(c))
        self.assertIn("pottery fair", self.text(c))
        self.assertEqual(c.search("bowls"), [])
        self.assertIsNone(c.get(next(r["id"] for r in listed(self.make()) if r["title"] == "Kiln club")))

    def test_a_name_that_matches_nobody_is_reported(self):
        self.assertEqual(self.make(skip=["Pat Testly"]).health()["detail"], "1 of the names under skip match no chat")
        self.assertEqual(self.make(skip=["Pat Testley"]).health()["detail"], "read-only")

    def test_skip_by_name_fails_when_names_are_unknown(self):
        db = next(Path(self.book).rglob("*.abcddb"))
        db.write_bytes(b"not a database" * 100)
        with self.assertRaises(sqlite3.DatabaseError):
            self.make(skip=["Pat Testley"]).changes()
        self.assertIn(stores.PAT, self.titles(self.make()))  # without `skip`, numbers are good enough

    def test_ids_hold_when_days_are_cut_and_read_again(self):
        c = self.make()
        ids = [r["id"] for r in listed(c)]
        self.assertEqual(ids, sorted(set(ids)))
        for i in ids:
            self.assertEqual(c.get(i)["id"], i)
        for bad in ("x", "2026-01-02:0000000000000000", "2026-13-99:0000000000000000#002"):
            try:
                self.assertIsNone(c.get(bad))
            except ValueError:
                self.fail("get(%r) raised" % bad)

    def test_a_long_day_becomes_several_records(self):
        c = self.make()
        for i in range(100, 1300):
            stores.run_sql(c.o["db"], "INSERT INTO message(ROWID, text, date, is_from_me, handle_id, associated_message_type, item_type) VALUES(?,?,?,0,1,0,0)",
                           (i, "message number %d about the kiln and its many small troubles" % i, int((stores.at("2026-02-01 09:00") - stores.APPLE + i) * 1e9)))
            stores.run_sql(c.o["db"], "INSERT INTO chat_message_join VALUES(1,?,0)", (i,))
        day = [r for r in listed(c) if r["when"] == "2026-02-01"]
        self.assertGreater(len(day), 1)
        self.assertEqual(len({r["group"] for r in day}), 1)
        self.assertEqual(sum(r["text"].count("message number") for r in day), 1200)
        self.assertTrue(all(len(r["text"]) <= common.PART for r in day))

    def test_a_deleted_message_is_gone_from_the_list(self):
        c = self.make()
        stores.run_sql(c.o["db"], "DELETE FROM chat_message_join WHERE message_id = 7")
        self.assertNotIn("bowls", self.text(c))
        self.assertTrue(c.changes()["full"])

    def say(self, c, number, when, text, chat=1, handle=0):
        messages.say(c.o["db"], number, when, text, chat, handle)

    def day(self, c, day, title="Pat Testley"):
        return [r for r in listed(c) if r["when"] == day and r["title"] == title]

    def test_ids_are_those_of_the_first_release(self):
        """Whoever uses 1.0.0 keeps what is in memory. If this fails, change that and not the test."""
        self.assertEqual([r["id"] for r in listed(self.make())], [
            "2026-01-02:0ad2aee0d8bcfaa7", "2026-01-02:e0478ad9b5e442e2", "2026-01-03:595cced60f361922", "2026-01-03:e0478ad9b5e442e2",
            "2026-01-05:fe9733fcc9650127"])

    def test_times_across_midnight(self):
        c = self.make()
        for n, when in enumerate(("2026-03-02 23:50", "2026-03-02 23:55", "2026-03-03 00:05", "2026-03-03 01:04", "2026-03-03 01:06"), 100):
            self.say(c, n, when, "word %d" % n)
        self.assertEqual(self.day(c, "2026-03-02")[0]["text"].split("\n"), ["(Monday 2026-03-02, from 11:50 PM)", "me: word 100", "me: word 101"])
        self.assertEqual(self.day(c, "2026-03-03")[0]["text"].split("\n"),
                         ["(Tuesday 2026-03-03, from 12:05 AM)", "me: word 102", "me: word 103", "(1:06 AM)", "me: word 104"])

    def test_times_on_the_nights_when_the_clocks_change(self):
        c = self.make(timezone="Europe/Berlin")
        for n, when in enumerate(("2026-10-25 00:30", "2026-10-25 01:30", "2026-10-25 01:40",      # 2:30 comes twice
                                  "2026-03-29 00:50", "2026-03-29 01:10", "2026-03-29 01:50"), 100):    # 2 o'clock is left out
            self.say(c, n, when, "word %d" % n)
        self.assertEqual(self.day(c, "2026-10-25")[0]["text"].split("\n"),
                         ["(Sunday 2026-10-25, from 2:30 AM)", "me: word 100", "(2:30 AM)", "me: word 101", "me: word 102"])
        self.assertEqual(self.day(c, "2026-03-29")[0]["text"].split("\n"),
                         ["(Sunday 2026-03-29, from 1:50 AM)", "me: word 103", "me: word 104", "(3:50 AM)", "me: word 105"])

    def test_a_number_and_an_address_of_one_person_are_one_result(self):
        c = self.make()
        self.say(c, 100, "2026-01-05 09:00", "and from my number", handle=1)
        day = self.day(c, "2026-01-05")
        self.assertEqual((len(day), len({r["id"] for r in day}), len({r["group"] for r in day})), (2, 2, 1))
        others = [r for r in listed(c) if r["title"] != "Pat Testley"]
        self.assertTrue(others)
        self.assertTrue(all("group" not in r for r in others))      # a group chat, and a number without a name

    def test_a_group_with_one_person_left_is_not_that_person(self):
        c = self.make()
        stores.run_sql(c.o["db"], "INSERT INTO chat VALUES(20, 'chat900', NULL, 43, 0)")
        stores.run_sql(c.o["db"], "INSERT INTO chat_handle_join VALUES(20, 1)")
        self.say(c, 100, "2026-01-05 09:00", "is anybody still here", 20, 1)
        r = next(r for r in listed(c) if "anybody" in r["text"])
        self.assertNotIn("group", r)

    def test_what_ranks_below_people(self):
        told = self.make().describe()["suggest"]
        self.assertEqual(sorted(told), ["by_date", "demote"])
        lower = lambda title, *lines: bool(re.search(told["demote"], "\n".join((title, "(Friday 2026-01-02, from 9:00 AM)", *lines)), re.I))  # noqa: E731
        self.assertTrue(lower("55501", "55501: Your code", "me: STOP"))
        self.assertTrue(lower(messages.COURIER, messages.COURIER + ": Your parcel arrives today"))
        self.assertFalse(lower(messages.NEIGHBOUR, messages.NEIGHBOUR + ": Your parcel is here", "me: Thank you"))
        self.assertFalse(lower("Pat Testley", "Pat Testley: 55501"))
        self.assertFalse(lower("%s, %s" % (messages.COURIER, messages.NEIGHBOUR), "x"))         # a group is people
        self.assertFalse(lower("pat@example.com", "x"))
        self.assertFalse(lower("1984 book club", "x"))

    def test_how_complete_it_is(self):
        self.assertEqual(self.make().health()["coverage"], {"from": "2026-01-02", "unnamed": 1})
        self.assertEqual(self.make(start="2026-01-04").health()["coverage"], {"from": "2026-01-05", "unnamed": 0})
        self.assertEqual(self.make(contacts="").health()["coverage"]["unnamed"], 5)
        c = self.make(start="2027-01-01")
        self.assertEqual((c.health()["ok"], c.health()["coverage"]), (True, {"unnamed": 0}))

    def test_a_store_of_an_older_mac(self):
        c = self.make()
        expected = {r["id"]: r["text"] for r in listed(c)}
        stores.run_sql(c.o["db"], "DELETE FROM chat_message_join WHERE message_id IN (9, 10)")      # what only the columns told apart
        for table, column in (("chat", "is_filtered"), ("message", "is_spam"), ("message", "date_retracted")):
            stores.run_sql(c.o["db"], "ALTER TABLE %s DROP COLUMN %s" % (table, column))
        self.assertEqual({r["id"]: r["text"] for r in listed(c)}, expected)
        self.assertEqual(c.health()["coverage"], {"from": "2026-01-02", "unnamed": 1})

    def follow(self, c, since=None):
        """(ids, cursor, whether the list was a whole one)"""
        ids, full = [], False
        while True:
            r = c.changes(since, 2)
            ids, full, since = ids + [x["id"] for x in r["records"]], full or r.get("full", False), r.get("next")
            if not r["more"]:
                return ids, since, full

    def test_a_deleted_chat_goes_or_stays(self):
        with mock.patch.object(time, "time", lambda: stores.at("2026-02-01 12:00")):
            off, on = self.make(), self.make(keep_deleted=True)
            every, end, _full = self.follow(on)
            self.assertEqual(every, [r["id"] for r in listed(off)])
            stores.run_sql(off.o["db"], "DELETE FROM chat_message_join WHERE chat_id = 3")
            self.assertEqual(self.follow(on, end), ([], end, False))         # nothing new, and nothing is said to be gone
            self.assertEqual(self.follow(off)[::2], ([i for i in every if "e0478ad9b5e442e2" not in i], True))
            self.say(on, 100, "2026-02-01 09:00", "a new day")
            self.assertEqual(self.follow(on, end)[0], ["2026-02-01:0ad2aee0d8bcfaa7"])

    def test_skip_wins_over_keeping(self):
        with mock.patch.object(time, "time", lambda: stores.at("2026-02-01 12:00")):
            end = self.follow(self.make(keep_deleted=True))[1]
            ids, _end, full = self.follow(self.make(keep_deleted=True, skip=["Pat Testley"]), end)
            self.assertEqual((ids, full), (["2026-01-03:595cced60f361922"], True))        # a whole list: what is not in it goes


@unittest.skipUnless(chronicle.CHRONICLE, "CHRONICLE does not name a checkout of Chronicle")
class TestInMemory(Base):
    """From a refresh to a search, with chats that were deleted in Messages."""

    def memory(self, **o):
        return chronicle.remember(self, self.dir / "home", {"messages": {**self.options, **UTC, **o}})

    def found(self, m, query):
        return m.recall.search(query, 20, ["messages"], [])["results"]

    def deleted(self, **o):
        self.options = messages.questions(self.dir / "store", self.book)
        m = self.memory(**o)
        self.assertEqual(m.refresh()["problems"], [])
        stores.run_sql(self.options["db"], "DELETE FROM chat_message_join WHERE chat_id IN (3, 11)")
        messages.say(self.options["db"], 5000, "2026-02-06 10:00", "The heron is back", 1, 1)
        rep = m.refresh()
        self.assertEqual(rep["problems"], [])
        return m, rep["sources"]["messages"]

    def test_they_go(self):
        m, rep = self.deleted()
        self.assertEqual((rep["new"], rep["gone"]), (1, 4))
        self.assertNotIn("Kiln club", {r["title"] for r in self.found(m, "bowls for the club")})

    def test_they_stay_when_asked_but_not_what_is_skipped(self):
        m, rep = self.deleted(keep_deleted=True)
        self.assertEqual((rep["new"], rep["gone"]), (1, 0))
        self.assertIn("I will bring the bowls", "".join(r["text"] for r in self.found(m, "bowls for the club")))
        m = self.memory(keep_deleted=True, skip=["Kiln club"])
        self.assertEqual(m.refresh()["problems"], [])
        self.assertNotIn("Kiln club", {r["title"] for r in self.found(m, "bowls for the club")})

    def test_what_is_skipped_goes_when_keeping_begins(self):
        """Both options at once: there is no cursor yet that tells of the change."""
        self.options = messages.questions(self.dir / "store", self.book)
        self.memory().refresh()
        stores.run_sql(self.options["db"], "DELETE FROM chat_message_join WHERE chat_id = 11")
        m = self.memory(keep_deleted=True, skip=["Kiln club"], start="2026-01-03")
        self.assertEqual(m.refresh()["sources"]["messages"]["gone"], 4)              # three days of the club, and one before the start
        self.assertNotIn("Kiln club", {r["title"] for r in self.found(m, "bowls for the club")})
        self.assertIn(messages.COURIER, {r["title"] for r in self.found(m, "parcel arrives today")})     # deleted, so it stays

    def test_one_result_a_day_for_two_threads_with_one_person(self):
        self.options = messages.questions(self.dir / "store", self.book)
        messages.say(self.options["db"], 5000, "2026-01-05 09:00", "The other address is for work", 1, 1)
        m = self.memory()
        m.refresh()
        self.assertEqual(len([r for r in self.found(m, "other address") if r["when"] == "2026-01-05"]), 1)


if __name__ == "__main__":
    unittest.main()
