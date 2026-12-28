"""The whatsapp connector: what it returns and what it leaves out."""
import re
import unittest
import zipfile
from pathlib import Path

import stores
import test_with_chronicle as chronicle
from base import UTC, Base, common, listed
from stores import whatsapp
from stores.whatsapp import MARK, export, written

import whatsapp_connector

ME, PAT, KIM = "Alex Placeholder", "Pat Testley", "Kim M"


class Store(Base):
    def make(self, **o):
        db = self.dir / "wa" / "ChatStorage.sqlite"
        if not db.exists():
            whatsapp.build(self.dir / "wa")
        return whatsapp_connector.connector({"db": str(db), "contacts": self.book, **UTC, **o})

    def days(self, c, title=PAT):
        return {r["when"]: r["text"].split("\n") for r in listed(c) if r["title"] == title}


class TestWhatsApp(Store):
    def test_chats_groups_and_captions(self):
        got = {r["title"]: r["text"] for r in listed(self.make())}
        self.assertEqual(got[PAT], "(Friday 2026-01-02, from 9:00 AM)\nPat Testley: The kiln is hot\nme: On my way\nPat Testley: [photo] the blue bowl")
        self.assertEqual(got["Clay buyers"], "(Friday 2026-01-02, from 10:00 AM)\nLee Mockford: Who brings clay?")
        self.assertEqual(set(got), {PAT, "Clay buyers", "Robin Samplewood", KIM})      # no status updates

    def test_ids_are_those_of_the_first_release(self):
        """Whoever uses 1.0.0 keeps what is in memory. If this fails, change that and not the test."""
        self.assertEqual([r["id"] for r in listed(self.make())], ["2026-01-02:0ad2aee0d8bcfaa7", "2026-01-02:b03352f6673a87de", "2026-01-02:ea9e17deffc39355", "2026-01-03:595cced60f361922"])

    def test_the_time_is_said_again_after_an_hour(self):
        c = self.make()
        for n, when in enumerate(("2026-03-02 23:50", "2026-03-03 00:05", "2026-03-03 01:04", "2026-03-03 15:40"), 100):
            whatsapp.say(c.o["db"], n, when, "word %d" % n)
        days = self.days(c)
        self.assertEqual(days["2026-03-02"], ["(Monday 2026-03-02, from 11:50 PM)", "Pat Testley: word 100"])
        self.assertEqual(days["2026-03-03"], ["(Tuesday 2026-03-03, from 12:05 AM)", "Pat Testley: word 101", "Pat Testley: word 102", "(3:40 PM)", "Pat Testley: word 103"])

    def test_skip_by_number_finds_an_address_without_one(self):
        self.assertNotIn("Robin Samplewood", self.titles(self.make(skip=["(202) 555-0102"])))
        self.assertNotIn("Clay buyers", self.titles(self.make(skip=[PAT])))
        self.assertNotIn("Clay buyers", self.titles(self.make(skip=["clay buyers"])))

    def test_broadcasts_removed_chats_and_deleted_messages(self):
        c = self.make()
        before = self.titles(c)
        for number, kind, removed in ((20, 2, 0), (21, 5, 0), (22, 0, 1)):               # a broadcast list, a channel, a chat that was removed
            stores.run_sql(c.o["db"], "INSERT INTO ZWACHATSESSION VALUES(?,?,?,'Somewhere else',?)", (number, kind, "9%d@s.whatsapp.net" % number, removed))
            whatsapp.say(c.o["db"], number, "2026-03-02 09:00", "not for here", number)
        whatsapp.say(c.o["db"], 30, "2026-03-02 09:00", "taken back", 1, kind=14)
        self.assertEqual(self.titles(c), before)
        self.assertNotIn("taken back", self.text(c))

    def test_group_members_without_a_name(self):
        c = self.make()
        stores.run_sql(c.o["db"], "INSERT INTO ZWAGROUPMEMBER VALUES(3, 2, '12025550177@s.whatsapp.net', NULL, NULL)")
        stores.run_sql(c.o["db"], "INSERT INTO ZWAGROUPMEMBER VALUES(4, 2, '999@lid', NULL, NULL)")
        whatsapp.say(c.o["db"], 100, "2026-03-02 09:00", "I have some", 2, member=3)
        whatsapp.say(c.o["db"], 101, "2026-03-02 09:01", "So do I", 2, member=4)
        self.assertEqual(self.days(c, "Clay buyers")["2026-03-02"][1:], ["+12025550177: I have some", "someone: So do I"])
        self.assertEqual(c.health()["coverage"], {"from": "2026-01-02", "unnamed": 2})

    def test_what_ranks_below_people(self):
        told = self.make().describe()["suggest"]
        self.assertEqual(sorted(told), ["by_date", "demote"])
        lower = lambda title, *lines: bool(re.search(told["demote"], "\n".join((title, "(Friday 2026-01-02, from 9:00 AM)", *lines)), re.I))  # noqa: E731
        self.assertTrue(lower(whatsapp.COURIER, whatsapp.COURIER + ": Your parcel arrives today"))
        self.assertTrue(lower("+1 (202) 555-0150", "x"))                                 # as an export writes it
        self.assertFalse(lower(whatsapp.NEIGHBOUR, whatsapp.NEIGHBOUR + ": Your parcel is here", "me: Thank you"))
        self.assertFalse(lower(PAT, "x"))
        self.assertFalse(lower("1984 book club", "x"))


class TestExports(Store):
    ROWS = [("2025-12-03 09:00", PAT, "Shall we glaze the plates?"), ("2025-12-03 09:01", ME, "Yes.\nAfter lunch\n\n12:30: the oven is free"),
            ("2025-12-03 15:40", PAT, "<Media omitted>"), ("2025-12-14 18:15", ME, "The lid fits")]
    DAYS = {"2025-12-03": ["(Wednesday 2025-12-03, from 9:00 AM)", "Pat Testley: Shall we glaze the plates?", "me: Yes. After lunch 12:30: the oven is free",
                           "(3:40 PM)", "Pat Testley: [media]"],
            "2025-12-14": ["(Sunday 2025-12-14, from 6:15 PM)", "me: The lid fits"]}

    def alone(self, *files, **o):
        """The exports without a Mac."""
        return whatsapp_connector.connector({"db": "", "contacts": self.book, "exports": list(files), **UTC, **o})

    def put(self, name, rows, *how):
        return export(self.dir / "phone", name, rows, *how)

    def test_day_first_and_month_first_say_the_same(self):
        for how in (("iphone", "dmy"), ("iphone", "mdy"), ("android", "dmy"), ("android", "mdy")):
            with self.subTest(how):
                self.assertEqual(self.days(self.alone(self.put(PAT, self.ROWS, *how))), self.DAYS)

    def test_dates_and_times_as_phones_write_them(self):
        """After descriptions of real exports in many languages. The last item is the day and time that is meant, or why the file is refused."""
        for text, meant in (
                ("[14/03/2026, 09:41:05] Pat: x", "2026-03-14 9:41 AM"), ("[3/14/26, 9:41:05\u202fPM] Pat: x", "2026-03-14 9:41 PM"),
                ("\u200e[14.03.26, 21:41:05] Pat: x", "2026-03-14 9:41 PM"), ("[14.3.2026 klo 9.41.05] Pat: x", "2026-03-14 9:41 AM"),
                ("[2026/03/14 午後0:41:05] Pat: x", "2026-03-14 12:41 PM"), ("14/03/16, 09:41:05: Pat: x", "2016-03-14 9:41 AM"),
                ("3/14/26, 12:41 AM - Pat: x", "2026-03-14 12:41 AM"), ("14/3/26, 9:41 p.\u00a0m. - Pat: x", "2026-03-14 9:41 PM"),
                ("14/03/2026 à 09:41 - Pat: x", "2026-03-14 9:41 AM"), ("14.03.26, 9:41 nachm. - Pat: x", "2026-03-14 9:41 PM"),
                ("2026-03-14 09:41 - Pat: x", "2026-03-14 9:41 AM"), ("2026. 03. 14. du. 9:41 - Pat: x", "2026-03-14 9:41 PM"),
                ("14.3.26\u202fг., 09:41 ч. - Pat: x", "2026-03-14 9:41 AM"), ("14\u200f/3\u200f/2026، 9:41 م - Pat: x", "2026-03-14 9:41 PM"),
                ("26/3/14, 09:41 - Pat: x\n26/3/15, 09:41 - Pat: x\n26/3/31, 09:41 - Pat: x", "2026-03-14 9:41 AM"),
                ("3/4/26, 9:41 AM - Pat: x\n4/4/26, 9:41 AM - Pat: x", "order"), ("3/4/26, 9:41 AM - Pat: x\n4/13/26, 9:41 AM - Pat: x", "2026-03-04 9:41 AM"),
                ("1/2/26, 09:41 - Pat: x\n3/2/26, 09:41 - Pat: x\n1/3/26, 09:41 - Pat: x", "2026-02-01 9:41 AM"),            # in the other order it goes back
                ("4/4/26, 9:41 AM - Pat: x", "2026-04-04 9:41 AM"), ("3.4.26, 09:41 - Pat: x", "2026-04-03 9:41 AM"),
                ("3/4/26, 9:41 AM - Pat: IMG-20260304-WA0001.jpg (file attached)\n4/4/26, 9:41 AM - Pat: x", "2026-03-04 9:41 AM"),
                ("[3/4/26, 9:41:05 AM] Pat: \u200e<attached: 00000001-PHOTO-2026-04-03-09-41-05.jpg>", "2026-04-03 9:41 AM"),
                ("14/3/2569 09:41 - Pat: x", "clock"), ("14.3.26, 9:41 öösel - Pat: x", "clock"), ("Dear diary\n14/3/26, 09:41 - Pat: x", None)):
            with self.subTest(text):
                try:
                    got = whatsapp_connector.read_export(text, "")
                except whatsapp_connector.Unreadable as e:
                    got = str(e)
                if isinstance(got, list):
                    y, mo, d, h, mi, _s = got[0][0]
                    got = "%d-%02d-%02d %d:%02d %s" % (y, mo, d, h % 12 or 12, mi, "AP"[h > 11] + "M")
                self.assertEqual(got, meant)

    def test_an_export_that_does_not_show_the_order_of_its_dates(self):
        unclear = self.put(KIM, "3/4/26, 9:41 AM - Kim M: The first\n4/4/26, 9:41 AM - Kim M: The second\n", "android")
        self.put(PAT, self.ROWS)
        c = self.make(exports=[str(self.dir / "phone")])
        self.assertIn("2025-12-03", self.days(c))
        self.assertEqual(set(self.days(c, KIM)), {"2026-01-03"})
        self.assertIn("1 of the exports left out: whether the day or the month comes first", c.health()["detail"])
        self.assertNotIn("Kim", c.health()["detail"])
        self.assertEqual(set(self.days(self.alone(unclear, date_order="mdy"), KIM)), {"2026-03-04", "2026-04-04"})
        self.assertEqual(set(self.days(self.alone(unclear, date_order="dmy"), KIM)), {"2026-04-03", "2026-04-04"})
        self.assertEqual(self.days(self.alone(self.put(PAT, self.ROWS), date_order="mdy")), self.DAYS)       # a file that shows it is believed

    def test_a_day_that_the_mac_has_is_the_macs(self):
        """... but for what was said before the Mac's first message."""
        file = self.put(PAT, self.ROWS + [("2026-01-02 08:10:00", PAT, "Awake?"), ("2026-01-02 09:00:00", PAT, "The kiln is hot"), ("2026-01-02 09:01:00", ME, "On my way"),
                                          ("2026-01-02 21:00:00", ME, "Not on the Mac")])
        only, both = self.make(), self.make(exports=[file])
        whatsapp.say(only.o["db"], 100, "2026-01-05 10:00", "The Mac's words")
        ids = {r["id"] for r in listed(only)}
        self.assertEqual(len(listed(both)), len(ids) + 2)
        self.assertLessEqual(ids, {r["id"] for r in listed(both)})
        self.assertEqual({d: t for d, t in self.days(both).items() if d < "2026"}, self.DAYS)
        self.assertEqual(self.days(both)["2026-01-02"], ["(Friday 2026-01-02, from 8:10 AM)", "Pat Testley: Awake?", "Pat Testley: The kiln is hot", "me: On my way",
                                                         "Pat Testley: [photo] the blue bowl"])
        file = self.put(PAT, [("2026-01-05 09:00", PAT, "Taken back on the Mac"), ("2026-01-13 10:00", PAT, "Later")])
        days = self.days(self.make(exports=[file]))
        self.assertEqual(days["2026-01-05"], ["(Monday 2026-01-05, from 10:00 AM)", "Pat Testley: The Mac's words"])
        self.assertEqual(days["2026-01-13"][1], "Pat Testley: Later")

    def test_a_group_on_the_mac_and_in_an_export(self):
        file = self.put("Clay buyers", [("2025-12-14 09:00", "Clay buyers", MARK + "You created this group"), ("2025-12-14 09:01", "Lee Mockford", "Hello all"),
                                        ("2025-12-14 09:02", "+1 (202) 555-0102", "Hello"), ("2025-12-14 09:03", "~\u202fSam", "Hi")])
        c = self.make(exports=[file])
        self.assertEqual(self.days(c, "Clay buyers")["2025-12-14"][1:], ["Lee Mockford: Hello all", "Robin Samplewood: Hello", "Sam: Hi"])
        self.assertEqual(len({r["id"].split(":")[1] for r in listed(c) if r["title"] == "Clay buyers"}), 1)

    def test_who_is_me(self):
        group = self.put("Kiln club", [("2025-12-14 09:00", KIM, "Who is in?"), ("2025-12-14 09:01", ME, "I am"), ("2025-12-14 09:02", "Lee Mockford", "Me too")])
        self.assertEqual(self.days(self.alone(group), "Kiln club")["2025-12-14"][2], "Alex Placeholder: I am")
        for c in (self.alone(group, me=ME), self.alone(group, me=["alex placeholder"]), self.alone(group, self.put(PAT, self.ROWS))):
            self.assertEqual(self.days(c, "Kiln club")["2025-12-14"][1:], ["Kim M: Who is in?", "me: I am", "Lee Mockford: Me too"])
        notices = self.put("Tea", [("2025-12-14 09:00", "Tea", MARK + "Messages and calls are end-to-end encrypted."), ("2025-12-14 09:01", "Lee Mockford", "Tea?")])
        self.assertEqual(self.days(self.alone(notices), "Tea")["2025-12-14"][1:], ["Lee Mockford: Tea?"])         # not a chat of me with one called Tea

    def test_what_is_whatsapps_own_goes_and_what_was_sent_shows_as_a_mark(self):
        says = [(MARK + "Messages and calls are end-to-end encrypted. Only people in this chat can read them.", None), ("Hi", "Hi"),
                (MARK + "image omitted", "[photo]"), (MARK + "audio omitted", "[voice message]"), ("plan.pdf • " + MARK + "3 pages " + MARK + "document omitted", "[file] plan.pdf • 3 pages"),
                (MARK + "<attached: 00000012-PHOTO-2025-12-14-09-00-00.jpg>", "[photo]"), ("2 photos " + MARK + "<attached: 00000013-PHOTO-2025-12-14-09-00-00.jpg>", "[photo] 2 photos"),
                ("plan.pdf • " + MARK + "3 pages " + MARK + "<attached: 00000014-plan.pdf>", "[file] plan.pdf • 3 pages"), (MARK + "This message was deleted.", None),
                ("Half past four " + MARK + "<This message was edited>", "Half past four"), (MARK + "Missed voice call, " + MARK + "Tap to call back", None),
                (MARK + "Pat Testley changed their phone number", None), (MARK + "Location: https://maps.example.com/?q=1,2", "Location: https://maps.example.com/?q=1,2")]
        c = self.alone(self.put(PAT, [("2025-12-14 09:00", PAT, text) for text, _shown in says]))
        self.assertEqual(self.days(c)["2025-12-14"][1:], ["Pat Testley: " + shown for _text, shown in says if shown])
        says = [("", "Messages and calls are end-to-end encrypted. Tap to learn more."), ("", 'Pat Testley changed the subject from "Tea: hot" to "Tea"'),
                (PAT, "<Media omitted>\nthe jug"), (PAT, MARK + "IMG-20251214-WA0003.jpg (file attached)\nthe lid"), (PAT, "PTT-20251214-WA0004.opus (irgendetwas)"),
                (PAT, "notes.txt (the old ones)"), (PAT, "This message was deleted"), (PAT, "Diese Nachricht wurde gelöscht."), (PAT, "<Medien ausgeschlossen>")]
        c = self.alone(self.put(PAT, [("2025-12-14 09:00", who, text) for who, text in says], "android"))
        self.assertEqual(self.days(c)["2025-12-14"][1:], ["Pat Testley: " + t for t in ("[media] the jug", "[photo] the lid", "[voice message]", "notes.txt (the old ones)", "[media]")])

    def test_what_somebody_pasted_stays_in_the_message(self):
        rows = [("2025-12-%02d 09:00" % d, PAT, "Day %d" % d) for d in range(1, 29)]
        text = written(rows, "android") + "[13/12/2025, 09:41:05] Kim M: from an iPhone\n45/45/2025, 09:41 - Kim M: no such day\n2025-12-12 09:41 - Kim M: another form\n"
        days = self.days(self.alone(self.put(PAT, text, "android")))
        self.assertEqual(len(days), 28)
        self.assertEqual(days["2025-12-28"][1], "Pat Testley: Day 28 [13/12/2025, 09:41:05] Kim M: from an iPhone 45/45/2025, 09:41 - Kim M: no such day "
                                                "2025-12-12 09:41 - Kim M: another form")

    def test_nobody_who_is_skipped_comes_in_through_an_export(self):
        group = self.put("Kiln club", [("2025-12-14 09:00", "Robin Samplewood", "Who is in?"), ("2025-12-14 09:01", KIM, "I am"), ("2025-12-14 09:02", "Lee Mockford", "Me too")])
        pat, clay = self.put(PAT, self.ROWS), self.put("Clay buyers", [("2025-12-14 09:00", "Lee Mockford", "Hello all"), ("2025-12-14 09:01", "Sam", "Hi")])
        for skip, gone in ((PAT, {PAT, "Clay buyers"}), ("(202) 555-0101", {PAT, "Clay buyers"}), ("pat@example.com", {PAT}), ("202-555-0102", {"Kiln club"}),
                           ("robin samplewood", {"Kiln club"}), ("kiln club", {"Kiln club"}), ("+1 202 555 0103", {"Kiln club"})):
            with self.subTest(skip):                         # Pat is a member of "Clay buyers" on the Mac, and only there; Kim's number is only on the Mac
                titles = {r["title"] for r in listed(self.make(exports=[group, pat, clay], skip=[skip])) if r["when"] < "2026"}
                self.assertEqual(titles, {PAT, "Clay buyers", "Kiln club"} - gone)
        self.assertIn("1 of the names under skip match no chat", self.alone(pat, skip=["Nobody Here"]).health()["detail"])
        self.assertEqual({r["when"] for r in listed(self.alone(pat, start="2025-12-04"))}, {"2025-12-14"})
        (self.dir / "contacts" / "Sources" / "A" / "AddressBook-v22.abcddb").write_text("broken")
        with self.assertRaises(Exception):                   # a number to leave out, and nobody can say whose it is
            listed(self.alone(pat, skip=["(202) 555-0101"]))

    def test_the_same_chat_exported_twice(self):
        first, second = self.ROWS[:2], self.ROWS[1:]
        Path(self.put(PAT, first)).rename(self.dir / "phone" / "WhatsApp Chat - Pat Testley (1).zip")
        self.put(PAT, second)
        self.assertEqual(set(self.days(self.alone(str(self.dir / "phone")))), set(self.DAYS))
        self.put(PAT, self.ROWS)
        self.assertEqual(self.days(self.alone(str(self.dir / "phone"))), self.DAYS)

    def test_names_of_chats(self):
        name = whatsapp_connector.WhatsApp._chat_name
        for label in ("WhatsApp Chat with %s", "WhatsApp Chat - %s", "WhatsApp-Chat mit %s", "Chat de WhatsApp con %s", "Conversa do WhatsApp com %s", "Discussion WhatsApp avec %s",
                      "WhatsApp Chat with %s (2)", "%s ile WhatsApp Sohbeti", "%s"):
            self.assertEqual(name(label % PAT, {PAT, ME}), PAT)
        self.assertEqual(name("WhatsApp_Chat_with_Pat_Testley", set()), PAT)
        text = written(self.ROWS)
        folder = self.dir / "phone" / "unpacked"
        folder.mkdir(parents=True)
        (folder / "_chat.txt").write_bytes(text.encode())
        self.assertEqual(self.titles(self.alone(str(folder / "_chat.txt"))), ["Alex Placeholder, Pat Testley"] * 2)
        self.assertEqual(self.titles(self.alone(str(folder), me=ME)), [PAT] * 2)

    def test_a_folder_with_other_things_in_it(self):
        self.put(PAT, self.ROWS)
        folder = self.dir / "phone"
        (folder / "shopping.txt").write_text("bread\nmilk")
        (folder / "photo.jpg").write_bytes(b"\xff\xd8")
        with zipfile.ZipFile(folder / "holiday.zip", "w") as z:
            z.writestr("notes.txt", "bread")
        with zipfile.ZipFile(folder / "phone.zip", "w") as z:                # several exports in one, packed on a Mac
            z.writestr("WhatsApp Chat - Kim M/_chat.txt", written([("2025-12-14 09:00", KIM, "Hello")]))
            z.writestr("__MACOSX/WhatsApp Chat - Kim M/._chat.txt", "x")
        c = self.alone(str(folder))
        self.assertEqual(sorted(set(self.titles(c))), [KIM, PAT])
        self.assertEqual(c.health(), {"ok": True, "as_of": "2025-12-14", "detail": "read-only", "coverage": {"from": "2025-12-03", "unnamed": 0}})
        self.assertNotIn("partial", c.changes(None, 100))
        (folder / "WhatsApp Chat - Lee.zip").write_bytes(b"PK half of it")
        self.assertTrue(c.changes(None, 100)["partial"])                     # nothing is forgotten because of it
        self.assertIn("1 of the exports left out", self.alone(str(folder / "shopping.txt")).health()["detail"])
        self.assertIn("1 of the exports left out", self.alone(str(folder / "holiday.zip")).health()["detail"])
        self.assertFalse(self.alone(str(folder / "gone.zip")).health()["ok"])
        with self.assertRaises(FileNotFoundError):
            self.alone(str(folder / "gone.zip")).changes()

    def test_options(self):
        for o in ({"db": ""}, {"exports": [3]}, {"me": [""]}, {"date_order": "ymd"}, {"export": ["x"]}):
            with self.assertRaises(common.OptionError):
                self.make(**o)
        with self.assertRaisesRegex(FileNotFoundError, 'set db to ""'):
            whatsapp_connector.connector({"db": str(self.dir / "none"), "exports": [self.put(PAT, self.ROWS)]}).changes()

    def test_the_night_when_an_hour_comes_twice(self):
        c = self.alone(self.put(PAT, [("2025-10-26 02:50", PAT, "one"), ("2025-10-26 02:10", PAT, "two"), ("2025-10-26 03:05", PAT, "three")]), timezone="Europe/Berlin")
        self.assertEqual([x for x in self.days(c)["2025-10-26"] if ":" in x[4:14]], ["Pat Testley: one", "Pat Testley: two", "Pat Testley: three"])

    def test_paging_and_reading_back(self):
        c = self.make(exports=[self.put(PAT, self.ROWS)])
        every = listed(c, 100)
        self.assertEqual(listed(c, 1), every)
        self.assertEqual([c.get(r["id"]) for r in every], every)


@unittest.skipUnless(chronicle.CHRONICLE, "CHRONICLE does not name a checkout of Chronicle")
class TestInMemory(Store):
    def test_an_export_adds_days_and_changes_none(self):
        self.make()
        o = {"db": str(self.dir / "wa" / "ChatStorage.sqlite"), "contacts": self.book, **UTC}
        m = chronicle.remember(self, self.dir / "home", {"whatsapp": o})
        n = m.refresh()["sources"]["whatsapp"]["records"]
        file = export(self.dir / "phone", PAT, TestExports.ROWS)
        m = chronicle.remember(self, self.dir / "home", {"whatsapp": {**o, "exports": [file]}})
        rep = m.refresh()
        self.assertEqual(rep["problems"], [])
        rep = rep["sources"]["whatsapp"]
        self.assertEqual((rep["records"], rep["new"], rep["changed"], rep["gone"]), (n + 2, 2, 0, 0))
        got = m.recall.search("glaze the plates", 5, ["whatsapp"], [])["results"][0]
        self.assertIn("Shall we glaze the plates?", got["text"])
        for left_out, gone in (({"skip": [PAT]}, 4), ({"skip": [PAT], "exports": []}, 0), ({}, 0)):      # at once, and for good
            m = chronicle.remember(self, self.dir / "home", {"whatsapp": {**o, "exports": [file], **left_out}})
            rep = m.refresh()["sources"]["whatsapp"]
            self.assertEqual((rep["gone"], rep["new"]), (gone, 0 if left_out else 4), left_out)
            self.assertEqual(bool(left_out), "glaze the plates" not in str(m.recall.search("glaze the plates", 5, ["whatsapp"], [])))


if __name__ == "__main__":
    unittest.main()
