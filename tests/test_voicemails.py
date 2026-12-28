"""The voicemails connector: what it returns and what it leaves out."""
import re
import unittest

import stores
import test_with_chronicle as chronicle
from base import UTC, Base, common, listed
from stores import voicemails

import voicemails_connector


class Store(Base):
    def make(self, **o):
        db = self.dir / "vm.sqlitedb"
        if not db.exists():
            voicemails.build(db)
        return voicemails_connector.connector({"db": str(db), "contacts": self.book, **UTC, **o})


class TestVoicemails(Store):
    def test_transcripts_of_both_kinds(self):
        got = listed(self.make())
        self.assertEqual([r["title"] for r in got], ["Voicemail from Pat Testley: Hi, the glaze has arrived.",
                                                      "Voicemail from %s: Your book on heather honey is ready" % stores.KIM, "Voicemail from Pat Testley"])
        self.assertEqual(got[0]["text"], "voicemail left on Friday 2026-01-02, 9:00 AM, 21 s long\nnumber: +12025550101\nHi, the glaze has arrived.")
        self.assertIn("heather honey", got[1]["text"])
        self.assertIn("FaceTime message", got[2]["text"])
        self.assertIn("(no transcript)", got[2]["text"])

    def test_left_out(self):
        text = self.text(self.make())
        self.assertNotIn("yacht", text)                      # blocked
        self.assertNotIn("deleted on the phone", text)
        self.assertEqual(self.titles(self.make(skip=["Pat Testley"])), ["Voicemail from %s: Your book on heather honey is ready" % stores.KIM])

    def test_a_transcript_of_an_unknown_kind(self):
        for blob in (b"", b"junk", voicemails.pieces(), None):
            self.assertEqual(voicemails_connector.transcript(blob), "")

    def test_an_older_mac(self):
        h = voicemails_connector.connector({"db": str(self.dir / "none")}).health()
        self.assertEqual((h["ok"], h["detail"]), (False, "the voicemail store (macOS 26 or newer) is not there"))

    def test_ids_are_those_of_the_first_release(self):
        """Whoever uses 1.0.0 keeps what is in memory. If this fails, change that and not the test."""
        self.assertEqual([r["id"] for r in listed(self.make())], [voicemails.uid(n) for n in (1, 2, 5)])

    def test_the_first_words_are_in_the_title(self):
        opening = voicemails_connector.opening
        for words, title in (
                ("", ""), ("Call me back.", "Call me back."), ("x" * 60, "x" * 60),
                ("Hello, this is the pottery studio about your order. The two blue bowls are ready", "Hello, this is the pottery studio about your order. The two ..."),
                ("word " * 11 + "work, and so on", "word " * 11 + "work ..."),
                ("x" * 70, "x" * 60 + " ..."),                               # a language without spaces, too
                ("a" * 30 + " " + "b" * 50, "a" * 30 + " ...")):
            self.assertEqual(opening(words), title)
        for number in ("4821", "4 8 2 1", "4. 8. 2. 1.", "four eight two one", "482 913", "48-21", "4,8,2,1", "Four, eight, two, one"):
            for before in range(64):                                         # wherever the cut falls: no long number, and no part of one
                got = opening(("Good morning " * 6)[:before].strip() + " it is " + number + " and thank you for everything that you did for us in the garden")
                self.assertNotRegex(got, r"(?i)\d|four|eight|two|one\b")
                self.assertLessEqual(len(got), 64)
        self.assertEqual(opening("4821 is the gate code, " + "and so on " * 8), "")
        self.assertEqual(opening("9" * 70), "")
        self.assertEqual(opening("We meet at 10:30 on the 5th, room 214, and Robin has the key to the shed"),
                         "We meet at 10:30 on the 5th, room 214, and Robin has the key ...")

    def test_how_complete_it_is(self):
        self.assertEqual(self.make().health()["coverage"], {"from": "2026-01-02", "without_text": 1, "unnamed": 1, "left_out": 0})
        self.assertEqual(self.make(skip=["Pat Testley"], start="2026-01-03").health()["coverage"],
                         {"from": "2026-01-03", "without_text": 0, "unnamed": 1, "left_out": 2})
        c = self.make(start="2027-01-01")
        self.assertEqual((c.health()["ok"], c.health()["coverage"]), (True, {"without_text": 0, "unnamed": 0, "left_out": 3}))

    def test_nothing_is_ranked_lower(self):
        """A number without a name may be the voicemail that is looked for."""
        self.assertEqual(self.make().describe()["suggest"], {"by_date": True})

    def test_without_the_option_every_list_is_a_whole_one(self):
        c = self.make()
        first = c.changes(None, 50)
        self.assertEqual((first["full"], first.get("next"), first["deleted"]), (True, None, []))
        voicemails.clear(c.o["db"], 1)
        self.assertEqual([r["id"] for r in c.changes(None, 50)["records"]], [voicemails.uid(n) for n in (2, 5)])


class TestKeeping(Store):
    """keep_expired: what the phone has cleared stays, and what an option leaves out goes."""

    def follow(self, c, since=None, page=2):
        """(numbers of the voicemails listed, ids named as gone, cursor, whether the list was a whole one)"""
        ids, gone, full = [], [], False
        while True:
            r = c.changes(since, page)
            ids, gone, full, since = ids + [x["id"] for x in r["records"]], gone + r["deleted"], full or r.get("full", False), r.get("next")
            if not r["more"]:
                numbers = {voicemails.uid(n): n for n in range(200)}
                return [numbers[i] for i in ids], [numbers[i] for i in gone], since, full

    def test_a_cleared_one_is_not_named_as_gone(self):
        c = self.make(keep_expired=True)
        every, gone, end, full = self.follow(c)
        self.assertEqual((every, gone, full), ([1, 2, 5], [3], False))       # 3 is from a blocked caller
        self.assertEqual(self.follow(c, end), ([], [3], end, False))
        voicemails.clear(c.o["db"], 1, 5)
        self.assertEqual(self.follow(c, end)[:2], ([], [3]))
        voicemails.leave(c.o["db"], 20, "2026-02-01 09:00", stores.ROBIN, "The train is late")
        self.assertEqual(self.follow(c, end)[:2], ([20], [3]))

    def test_a_late_transcript(self):
        """However late: also when newer voicemails are in memory already."""
        c = self.make(keep_expired=True)
        voicemails.leave(c.o["db"], 20, "2026-02-01 09:00", stores.ROBIN, None)
        voicemails.leave(c.o["db"], 21, "2026-02-02 09:00", stores.ROBIN, "The train is late")
        _every, _gone, end, _full = self.follow(c)
        stores.run_sql(c.o["db"], "UPDATE ZSTOREDMESSAGE SET ZTRANSCRIPT = ? WHERE Z_PK = 20", (voicemails.whole("Start without me"),))
        (r,) = c.changes(end, 50)["records"]
        self.assertEqual((r["id"], r["title"]), (voicemails.uid(20), "Voicemail from Robin Samplewood: Start without me"))
        self.assertEqual(self.follow(c, c.changes(end, 50)["next"])[0], [])

    def test_a_new_name_and_one_that_was_taken_back_from_the_deleted(self):
        c = self.make(keep_expired=True)
        voicemails.clear(c.o["db"], 1)
        end = self.follow(c)[2]
        stores.run_sql(self.dir / "contacts" / "Sources" / "A" / "AddressBook-v22.abcddb", "INSERT INTO ZABCDPHONENUMBER(ZOWNER, ZFULLNUMBER) VALUES(3, ?)", (stores.KIM,))
        c = self.make(keep_expired=True)
        self.assertEqual([r["title"] for r in c.changes(end, 50)["records"]], ["Voicemail from Fakeville Kiln Works: Your book on heather honey is ready"])
        end = self.follow(c, end)[2]
        stores.run_sql(c.o["db"], "UPDATE ZSTOREDMESSAGE SET ZDATEDELETED = NULL, ZFROM = ?, ZMAILBOXTYPEV2 = 0 WHERE Z_PK = 1", (stores.PAT,))
        self.assertEqual(self.follow(c, end)[0], [1])

    def test_what_is_left_out_is_named_whenever_it_comes_to_that(self):
        end = self.follow(self.make(keep_expired=True))[2]
        every, gone, _end, full = self.follow(self.make(keep_expired=True, skip=["Pat Testley"]), end)
        self.assertEqual((every, sorted(gone), full), ([2], [1, 3, 5], True))       # a whole list: what is not in it goes
        every, gone, _end, full = self.follow(self.make(keep_expired=True, start="2026-01-03"))
        self.assertEqual((every, sorted(gone), full), ([2, 5], [1, 3], False))      # and from nothing, by name

        c = self.make(keep_expired=True, skip=["Fakeville Kiln Works"])      # skipped by a name that the contacts get later
        end = self.follow(c)[2]
        stores.run_sql(self.dir / "contacts" / "Sources" / "A" / "AddressBook-v22.abcddb", "INSERT INTO ZABCDPHONENUMBER(ZOWNER, ZFULLNUMBER) VALUES(3, ?)", (stores.KIM,))
        c = self.make(keep_expired=True, skip=["Fakeville Kiln Works"])
        self.assertEqual(sorted(self.follow(c, end)[1]), [2, 3])
        stores.run_sql(c.o["db"], "UPDATE ZSTOREDMESSAGE SET ZMAILBOXTYPEV2 = 1 WHERE Z_PK = 5")        # a caller who was blocked since
        self.assertEqual(sorted(self.follow(c, end)[1]), [2, 3, 5])

    def test_a_large_mailbox(self):
        """The cursor remembers a thousand voicemails that may change; older ones count as settled."""
        c = self.make(keep_expired=True)
        rows = [(n, stores.at("2026-02-01 09:00") - common.APPLE + n, stores.ROBIN, bytes.fromhex(voicemails.uid(n))) for n in range(100, 1300)]
        for row in rows[:1]:
            stores.run_sql(c.o["db"], "INSERT INTO ZSTOREDMESSAGE(Z_PK, ZDATECREATED, ZFROM, ZRECORDUUID) VALUES(?,?,?,?)", row)
        stores.run_sql(c.o["db"], "WITH RECURSIVE k(n) AS (SELECT 101 UNION ALL SELECT n + 1 FROM k WHERE n < 1299) "
                                  "INSERT INTO ZSTOREDMESSAGE(Z_PK, ZDATECREATED, ZFROM, ZRECORDUUID) SELECT n, 790000000 + n, ?, NULL FROM k", (stores.ROBIN,))
        r, ids = c.changes(None, 500), []
        while True:
            ids += [x["id"] for x in r["records"]]
            if not r["more"]:
                break
            r = c.changes(r["next"], 500)
        self.assertEqual((len(ids), len(set(ids))), (1203, 1203))
        self.assertLess(len(r["next"]), 40000)
        self.assertEqual(c.changes(r["next"], 500)["records"], [])


@unittest.skipUnless(chronicle.CHRONICLE, "CHRONICLE does not name a checkout of Chronicle")
class TestInMemory(Base):
    """From a refresh to a search."""

    def setUp(self):
        super().setUp()
        self.options = {**voicemails.questions(self.dir / "store", self.book), **UTC}

    def memory(self, **o):
        return chronicle.remember(self, self.dir / "home", {"voicemails": {**self.options, **o}})

    def refresh(self, m):
        rep = m.refresh()
        self.assertEqual(rep["problems"], [])
        rep = rep["sources"]["voicemails"]
        return rep["new"], rep["changed"], rep["gone"]

    def inside(self, m):
        """{number: (title, text)} of what the memory holds"""
        numbers = {voicemails.uid(n): n for n in range(200)}
        c = m.recall.index.writer()
        try:
            return {numbers[rid]: (title, body) for rid, title, body in c.execute("SELECT rid, title, body FROM docs WHERE source = 'voicemails'")}
        finally:
            c.close()

    def other_rules(self, m):
        """Chronicle has new rules for masking: every source is read from the start."""
        c = m.recall.index.writer()
        c.execute("UPDATE state SET v = 'other rules' WHERE k = 'made_by:voicemails'")
        c.commit()
        c.close()

    def test_a_cleared_one_goes_or_stays(self):
        for keep, left in ((False, (0, 0, 1)), (True, (0, 0, 0))):
            m = self.memory(keep_expired=keep)
            self.refresh(m)
            self.assertEqual(self.refresh(m), (0, 0, 0))
            voicemails.clear(self.options["db"], 20 + keep)
            self.assertEqual(self.refresh(m), left)
            self.assertEqual(20 + keep in self.inside(m), keep)
        self.other_rules(m)
        self.assertEqual(self.refresh(m)[2], 0)
        self.assertIn("cleaning", self.inside(m)[21][1])
        self.assertIn("cleaning", m.recall.search("move your cleaning to Friday", 3, ["voicemails"], [])["results"][0]["text"])

    def test_keeping_can_be_turned_off_again(self):
        m = self.memory(keep_expired=True)
        every = self.refresh(m)[0]
        voicemails.clear(self.options["db"], 20)
        self.assertEqual(self.refresh(m), (0, 0, 0))
        m = self.memory()
        self.assertEqual(self.refresh(m), (0, 0, 1))
        self.assertEqual((self.refresh(m), len(self.inside(m))), ((0, 0, 0), every - 1))

    def test_what_is_skipped_goes_when_keeping_begins_or_the_rules_change(self):
        for before in ({}, {"keep_expired": True}):
            m = self.memory(**before)
            self.refresh(m)
            self.other_rules(m)
            m = self.memory(keep_expired=True, skip=["Pat Testley"], start="2026-01-13")
            self.refresh(m)
            self.assertEqual(set(self.inside(m)), {21, 23, 24, 26, 27, 28}, before)

    def test_a_transcript_that_comes_late(self):
        m = self.memory(keep_expired=True)
        self.refresh(m)
        stores.run_sql(self.options["db"], "UPDATE ZSTOREDMESSAGE SET ZTRANSCRIPT = ? WHERE Z_PK = 26", (voicemails.whole("The heron is back"),))
        self.assertEqual(self.refresh(m), (0, 1, 0))
        self.assertEqual(self.inside(m)[26][0], "Voicemail from %s: The heron is back" % voicemails.STRANGER)

    def test_a_code_is_hidden_in_the_title_too(self):
        said = ["your code is 4 8 2 1", "your code is 4821", "the gate code is four eight two one", "your verification code is 482 913, again 482 913",
                "4821 is the gate code", "482913 is your login code", "the PIN is 4821", "your code is 4. 8. 2. 1. thank you"]
        bare = re.compile(r"4\W{0,2}8\W{0,2}2|four\W+eight|8\W{0,2}2\W{0,2}[19]|913")
        n = 30
        for words in said:
            for lead in (0, 18, 30, 40, 48, 55):                             # so that a cut falls before, in and after the code
                for end in ("", " Bye now, and see you on the other side of the canal"):
                    voicemails.leave(self.options["db"], n, "2026-02-10 09:00", stores.KIM, ("Good morning from all of us here, and also this: "[:lead] + " " + words + "." + end).strip())
                    n += 1
        m = self.memory()
        self.refresh(m)
        inside = {k: v for k, v in self.inside(m).items() if k >= 30}
        self.assertEqual(len(inside), n - 30)
        for title, body in inside.values():
            self.assertNotRegex(title, bare)
            self.assertNotRegex(body, bare)
            self.assertIn("hidden: ", body)
            self.assertIn("Voicemail from " + stores.KIM, title)             # the caller's number is not taken for one
        self.assertGreater(sum("hidden: " in title for title, _b in inside.values()), 10)


if __name__ == "__main__":
    unittest.main()
