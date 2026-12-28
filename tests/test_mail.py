"""The mail connector: what it returns and what it leaves out."""
import gc
import os
import shutil
import tracemalloc
import unittest
from unittest import mock

import stores
from base import UTC, Base, listed
from stores import mail

import mail_connector
import test_with_chronicle as chronicle


class TestMail(Base):
    def make(self, **o):
        root = self.dir / "V10"
        if not root.exists():
            mail.build(root)
        return mail_connector.connector({"folder": str(root), **UTC, **o})

    def test_a_mail(self):
        r = {r["id"]: r for r in listed(self.make())}
        self.assertEqual(r["9001"]["text"], "From: Pat Testley <pat@example.com>\nTo: Me <me@example.org>\nDate: Friday 2026-01-02, 9:00 AM\n\nShall we fire the kiln on Sunday?\nPat")
        self.assertEqual((r["9002"]["title"], r["9002"]["source_ref"]), ("Re: Firing the kiln", "[Gmail]/Sent Mail"))
        self.assertTrue(r["9002"]["text"].endswith("see you at the kiln."))                       # no quoted reply
        self.assertIn("\nsent by you\n", r["9002"]["text"])
        self.assertEqual(r["9001"]["group"], r["9002"]["group"])
        self.assertTrue(r["9003"]["text"].endswith("The guild meets on Tuesday.\nBring clay."))  # HTML, no styles, no quote
        self.assertEqual(r["9006"]["text"], "From: Fakeville Shop <news@shop.example.net>\nTo: me@example.net\nDate: Monday 2026-01-05, 10:00 AM")      # not downloaded yet
        self.assertEqual(set(r), {"9001", "9002", "9003", "9005", "9006"})                       # no junk, nothing deleted, one of two copies

    def test_left_out(self):
        for name in ("Private", "Diary", "private/diary"):   # and a copy in the inbox does not save it
            self.assertNotIn("9005", {r["id"] for r in listed(self.make(skip_folders=[name]))}, name)
        self.assertIsNone(self.make(skip_folders=["Private"]).get("9005"))
        self.assertEqual({r["id"] for r in listed(self.make(skip=["@example.com"]))}, {"9005", "9006"})
        self.assertEqual({r["id"] for r in listed(self.make(skip=["@example.net"]))}, {"9001", "9002", "9003", "9005"})      # and its subdomains
        self.assertEqual({r["id"] for r in listed(self.make(skip=["Pat Testley"]))}, {"9003", "9005", "9006"})
        self.assertEqual({r["id"] for r in listed(self.make(accounts=["me@example.net"]))}, {"9006"})
        self.assertEqual(self.make(skip_folders=["Secrets"]).health()["detail"], "1 of the names under skip_folders match no folder")
        with self.assertRaises(ValueError):
            self.make(accounts=["nobody@example.net"]).changes()

    def test_a_label_counts_as_a_folder(self):
        c = self.make(skip_folders=["Clubs"])
        stores.run_sql(str(self.dir / "V10/MailData/Envelope Index"), "INSERT INTO labels VALUES(11, 6)")
        self.assertNotIn("9001", {r["id"] for r in listed(c)})

    def test_a_file_that_cannot_be_read_makes_the_list_partial(self):
        c = self.make()
        c.changes()
        next((self.dir / "V10").rglob("11.emlx")).unlink()   # between two pages
        r = c.changes("9000", 50)
        self.assertTrue(r["partial"])
        self.assertNotIn("9001", {x["id"] for x in r["records"]})
        self.assertNotIn("partial", c.changes(None, 50))

    def test_search_looks_at_subjects_and_people(self):
        c = self.make()
        self.assertEqual({r["id"] for r in c.search("kiln")}, {"9001", "9002"})
        self.assertEqual([r["id"] for r in c.search("Fakeville")], ["9006"])
        self.assertEqual(len(c.search("kiln", 1)), 1)

    def test_numbers(self):
        self.assertEqual(self.make(text_chars=5).get("9001")["text"].split("\n")[-1], "Shall")
        for bad in (-1, 10 ** 6, True, "x"):
            with self.assertRaises(ValueError):
                self.make(text_chars=bad)

    def test_how_it_stands(self):
        c = self.make()
        self.assertEqual(c.health()["coverage"], {"from": "2026-01-02", "without_text": 1})
        self.assertEqual(set(c.describe()["suggest"]), {"by_date", "demote"})


def of(n):
    return mail_connector.message_id("<%s@mail.example.com>" % n)


class Files(Base):
    """Some mails in a download, and what a connector makes of them."""

    def some(self):
        m = mail.mail
        return [m("a", mail.PAT, mail.ME, "Bowls", "2026-01-02 09:00", "Three bowls are ready.\n\nFrom here on we meet at 10:00.\nFrom: nobody", labels=["Inbox", "Opened"]),
                m("b", mail.ME, mail.PAT, "Re: Bowls", "2026-01-02 10:00", mail.REPLY, labels=["Sent"], answers=["a"], folder="Sent"),
                m("c", mail.MARKET, mail.ME, "Market week", "2026-01-03 09:00", page=mail.PAGE, labels=["Inbox", "Category Promotions", "Unread"], **mail.LISTED),
                m("d", mail.ROBIN, mail.ME, "The bill", "2026-01-04 09:00", "Here is the bill for the clay.", files=["bill.pdf", "Größe.xlsx"], labels=["Clubs/Guild"]),
                m("e", mail.ROBIN, mail.ME, "Diary", "2026-01-05 09:00", "nobody may read this", labels=["Private/Diary", "Inbox"], folder="Private/Diary"),
                m("f", mail.MARKET, mail.ME, "Win a yacht", "2026-01-05 10:00", "yacht", labels=["Spam"], folder="Junk"),
                m("g", mail.PAT, mail.ME, "Thrown away", "2026-01-05 11:00", "gone", labels=["Papierkorb"], folder="Trash")]

    def box(self, mails=None, name="All mail Including Spam and Trash.mbox", **more):
        return mail.mbox(self.dir / "Takeout" / "Mail" / name, self.some() if mails is None else mails, **more)

    def make(self, **o):
        return mail_connector.connector({"folder": False, **UTC, **o})

    def all(self, **o):
        got = listed(self.make(**o))
        self.assertEqual(len({r["id"] for r in got}), len(got))
        return {r["id"]: r for r in got}


class TestMbox(Files):
    def test_the_mails_of_a_download(self):
        r = self.all(mbox=self.box())
        self.assertEqual(set(r), {of(n) for n in "abcde"})               # no spam, no trash, whatever its language calls it
        self.assertEqual(r[of("a")]["text"], "From: Pat Testley <pat@example.com>\nTo: Me <me@example.org>\nDate: Friday 2026-01-02, 9:00 AM\n\n"
                         "Three bowls are ready.\n\nFrom here on we meet at 10:00.\nFrom: nobody")
        self.assertEqual((r[of("a")]["title"], r[of("a")]["when"], r[of("a")]["source_ref"]), ("Bowls", "2026-01-02", "Inbox"))
        self.assertTrue(r[of("b")]["text"].endswith("sent by you\n\nSounds good, see you at the kiln."))
        self.assertEqual(r[of("a")]["group"], r[of("b")]["group"])
        self.assertEqual(r[of("c")]["text"].split("\n")[1], "bulk: mailing list")
        self.assertTrue(r[of("c")]["text"].endswith("\n\nThe guild meets on Tuesday.\nBring clay."))
        self.assertIn("\nattached: bill.pdf, Größe.xlsx\n\nHere is", r[of("d")]["text"])
        self.assertEqual(sum("sent by you" in x["text"] for x in r.values()), 1)

    def test_a_folder_of_boxes_as_thunderbird_has_them(self):
        a, b, c, d, e, f, g = self.some()
        top = self.dir / "Profile" / "Mail"
        for name, mails in (("Inbox", [a, c]), ("Sent", [b]), ("Inbox.sbd/Private.sbd/Diary", [e]), ("Junk", [f]), ("Trash.sbd/old", [g]), ("Archive", [a, d])):
            mail.mbox(top / name, [{**m, "raw": m["raw"].replace(b"X-Gmail-Labels", b"X-Nothing")} for m in mails], opening="From - %s %s")
        (top / "Inbox.msf").write_text("// not mail")
        (top / "Templates").write_text("")
        r = self.all(mbox=str(top))
        self.assertEqual(set(r), {of(n) for n in "abcde"})
        self.assertEqual({n: r[of(n)]["source_ref"] for n in "bde"}, {"b": "Sent", "d": "Archive", "e": "Inbox/Private/Diary"})
        self.assertIn("sent by you", r[of("b")]["text"])
        self.assertNotIn(of("e"), self.all(mbox=str(top), skip_folders=["Private"]))
        # deleted in Thunderbird, and still in the file until it is compacted
        box = mail.mbox(self.dir / "x", [mail.mail("k", mail.PAT, mail.ME, "Kept", "2026-01-02 09:00", "one", X_Mozilla_Status="0001"),
                                         mail.mail("l", mail.PAT, mail.ME, "Deleted", "2026-01-02 09:00", "two", X_Mozilla_Status="0009")])
        self.assertEqual(set(self.all(mbox=box)), {of("k")})

    def test_what_is_left_out(self):
        box = self.box()
        for name in ("Private", "Diary", "private/diary"):
            self.assertNotIn(of("e"), self.all(mbox=box, skip_folders=[name]), name)
        self.assertEqual(set(self.all(mbox=box, skip=["Pat Testley"])), {of(n) for n in "cde"})
        self.assertEqual(set(self.all(mbox=box, skip=["@example.net"])), {of(n) for n in "abde"})
        self.assertEqual(set(self.all(mbox=box, start="2026-01-04")), {of(n) for n in "de"})
        c = self.make(mbox=box, skip=["pat@example.com"], skip_folders=["Private", "Secrets"])
        self.assertEqual((c.get(of("a")), c.get(of("e")), c.search("bowls diary")), (None, None, []))
        self.assertEqual(c.health()["detail"], "1 of the names under skip_folders match no folder")
        # one copy in a folder to skip, or with a hidden recipient to skip, keeps the other copies out
        more = [mail.mail("a", mail.PAT, mail.ME, "Bowls", "2026-01-02 09:00", "x", labels=["Private"]),
                mail.mail("d", mail.ROBIN, mail.ME, "The bill", "2026-01-04 09:00", "x", labels=["Sent"], Bcc="Kim <kim@example.com>")]
        both = [box, mail.mbox(self.dir / "more.mbox", more)]
        self.assertEqual(set(self.all(mbox=both, skip_folders=["Private"], skip=["kim@example.com"])), {of(n) for n in "bc"})

    def test_accounts(self):
        other = mail.mail("o", mail.PAT, "me@example.net", "Other", "2026-01-06 09:00", "to the other account")
        box = self.box([*self.some(), other])
        self.assertEqual(set(self.all(mbox=box, accounts=["me@example.net"])), {of("o")})
        self.assertEqual(set(self.all(mbox=box, accounts=["me@example.org"])), {of(n) for n in "abcde"})
        with self.assertRaises(ValueError):
            self.make(mbox=box, accounts=["me@example.net", "nobody@example.net"]).changes()

    def test_mails_that_are_not_as_they_should_be(self):
        raw = {
            "latin": b"Message-ID: <latin@x>\nFrom: J\xf6rg <joerg@example.com>\nTo: me@example.org\nSubject: Gr\xfc\xdfe\nDate: Fri, 2 Jan 2026 09:00:00 +0000\n\nSch\xf6ne Gr\xfc\xdfe\n",
            "charset": b"Message-ID: <charset@x>\nFrom: =?x-nothing?B?UGF0?= <pat@example.com>\nSubject: =?utf-8?B?S2ls?= =?utf-8?Q?n_ready?=\nDate: Fri, 2 Jan 2026 09:00:00 +0000\n"
                       b"Content-Type: text/plain; charset=x-nothing\n\nabc\n",
            "undated": b"Message-ID: <undated@x>\nFrom: pat@example.com\nSubject: No date\n\nThis mail does not say when.\n",
            "wrong": b"Message-ID: <wrong@x>\nFrom: pat@example.com\nSubject: A clock that ran wrong\nDate: Fri, 99 Foo 2026 09:00:00 +0000\n\nText of some length here.\n",
            "nameless": b"From: pat@example.com\nSubject: No number\nDate: Fri, 2 Jan 2026 09:00:00 +0000\n\nThis mail has no Message-ID.\n",
            "broken": b"Message-ID: <broken@x>\nFrom: Kim, of the (guild <kim@example.com\nSubject: Broken\nContent-Type: multipart/mixed; boundary=\"q\"\nDate: Fri, 2 Jan 2026 09:00:00 +0000\n"
                      b"\n--q\nContent-Type: text/plain\nContent-Transfer-Encoding: base64\n\n%%%%\n",
            "bare": b"Subject: Only this\n"}
        path = self.dir / "odd.mbox"
        path.write_bytes(b"".join(b"From x@example.com Sat Jan  3 09:00:00 2026\n" + v + b"\n" for v in raw.values()))
        r = {x["title"]: x for x in self.all(mbox=str(path)).values()}
        self.assertEqual(set(r), {"Grüße", "Kiln ready", "No date", "A clock that ran wrong", "No number", "Broken", "Only this"})
        self.assertEqual(r["Grüße"]["text"], "From: Jörg <joerg@example.com>\nTo: me@example.org\nDate: Friday 2026-01-02, 9:00 AM\n\nSchöne Grüße")
        self.assertTrue(r["Kiln ready"]["text"].endswith("\n\nabc"))               # an encoding that nobody knows, and a very short mail
        self.assertEqual({r[t]["when"] for t in ("No date", "A clock that ran wrong", "Only this")}, {"2026-01-03"})       # when it came in
        self.assertEqual(self.all(mbox=str(path)), {x["id"]: x for x in r.values()})
        self.assertNotIn("Broken", {x["title"] for x in self.all(mbox=str(path), skip=["kim@example.com"]).values()})
        path.write_bytes(b"From \n" + raw["undated"] + b"\nFrom \n" + raw["nameless"])                      # an opening line with nothing in it
        r = {x["title"]: x for x in self.all(mbox=str(path)).values()}
        self.assertEqual(set(r), {"No date", "No number"})
        self.assertNotIn("when", r["No date"])
        self.assertEqual(len(self.all(mbox=str(path), start="2020-01-01")), 1)

    def test_only_real_opening_lines_open_a_mail(self):
        body = "One\n\nFrom Pat with love\nNote: not a header\n\nFrom \nTwo\n\n>From a quote\nThree"
        m = mail.mail("z", mail.PAT, mail.ME, "Lines", "2026-01-02 09:00", body)
        path = self.dir / "unmarked.mbox"                         # by a program that does not mark such lines
        path.write_bytes(b"From x Fri Jan  2 09:00:00 2026\r\n" + m["raw"].replace(b"\n", b"\r\n") + b"\r\nFrom x Fri Jan  2 09:00:00 2026\r\n" + self.some()[0]["raw"])
        r = self.all(mbox=str(path))
        self.assertEqual(set(r), {of("z"), of("a")})
        self.assertIn("From Pat with love\nNote: not a header\n\nFrom\nTwo", r[of("z")]["text"])

    def test_where_the_file_is_cut_for_reading_makes_no_difference(self):
        mails = [mail.mail("m%d" % i, mail.PAT, mail.ME, "Number %d" % i, "2026-01-02 09:00", "x" * (i * 37 % 900) + "\n\nFrom me to you\n") for i in range(120)]
        path = self.box(mails)
        whole = self.all(mbox=path)
        self.assertEqual(len(whole), 120)
        for size in (256, 300, 1111):
            with mock.patch.object(mail_connector, "MEGA", size), open(path, "rb") as f:
                self.assertEqual(len(list(mail_connector.places(f))), 120, size)

    def test_a_long_file_is_read_in_pieces(self):
        """5,000 mails and 60 MB of files that came with them: what is kept is the texts, not the file."""
        big = mail.mail("big", mail.ROBIN, mail.ME, "Pictures", "2026-01-02 09:00", "Here are the pictures.", files=["kiln.zip"])
        filler = (b"A" * 76 + b"\n") * 13_000
        big["raw"] = big["raw"].replace(b"\n\nJVBER", b"\n\n" + filler + b"JVBER")

        def mails():
            for i in range(5000):
                if i % 85 == 0:
                    yield {**big, "raw": big["raw"].replace(b"<big@", b"<big%d@" % i)}
                else:
                    yield {"when": "2026-01-02 09:00", "raw": b"Message-ID: <%d@x>\nFrom: pat@example.com\nTo: me@example.org\nSubject: Number %d\nDate: Fri, 2 Jan 2026 09:00:00 +0000\n\nThis is mail number %d.\n" % (i, i, i)}
        path = self.box(mails())
        self.assertGreater(os.path.getsize(path), 55 << 20)
        c, seen, since = self.make(mbox=path), 0, None
        tracemalloc.start()
        self.addCleanup(tracemalloc.stop)
        while True:
            page = c.changes(since, 500)
            seen, since = seen + len(page["records"]), page.get("next")
            if not page["more"]:
                break
        most = tracemalloc.get_traced_memory()[1]
        del page
        gc.collect()                                         # what is left to collect is not kept: when it goes differs from run to run
        now = tracemalloc.get_traced_memory()[0]
        self.assertEqual(seen, 5000)
        self.assertLess(most, 40 << 20)
        self.assertLess(now, 12 << 20)

    def test_nothing_is_read_twice(self):
        path = self.box()
        c = self.make(mbox=path)
        first = listed(c)
        with mock.patch.object(mail_connector, "letter", side_effect=AssertionError("read again")), \
                mock.patch.object(mail_connector, "places", side_effect=AssertionError("looked through again")):
            self.assertEqual(listed(c), first)
        with mock.patch.object(mail_connector, "letter", wraps=mail_connector.letter) as read:
            self.box([*self.some(), mail.mail("new", mail.PAT, mail.ME, "New", "2026-01-07 09:00", "A new one at the end.")])
            self.assertEqual({r["id"] for r in listed(c)} - {r["id"] for r in first}, {of("new")})
            self.assertEqual(read.call_count, 1)

    def test_a_file_that_changes_between_two_pages_makes_the_list_partial(self):
        c = self.make(mbox=self.box())
        page = c.changes(None, 2)
        self.box(self.some()[3:])
        r = c.changes(page["next"], 50)
        self.assertTrue(r["partial"])
        self.assertEqual({x["id"] for x in c.changes(None, 50)["records"]}, {of("d"), of("e")})

    def test_what_is_not_there(self):
        self.assertIn("is not there", self.make(mbox=str(self.dir / "no")).health()["detail"])
        (self.dir / "zipped").mkdir()
        (self.dir / "zipped" / "takeout.zip").write_bytes(b"PK")
        self.assertIn("has to be unpacked", self.make(mbox=str(self.dir / "zipped")).health()["detail"])
        for bad in ({"folder": False}, {"folder": True}, {"mbox": 5}, {"mbox": [""]}, {"maildir": {"a": 1}}, {"mboxes": "x"}):
            with self.assertRaises(ValueError):
                mail_connector.connector(bad)
        with mock.patch.dict(os.environ, {"HOME": str(self.dir / "home")}):          # a computer without the Mail app
            self.assertFalse(mail_connector.connector({}).health()["ok"])
            self.assertTrue(mail_connector.connector({"mbox": self.box()}).health()["ok"])
            mail.app(self.dir / "home/Library/Mail/V9", self.some()[:1])
            mail.app(self.dir / "home/Library/Mail/V10", self.some()[:2])
            self.assertEqual(len(listed(mail_connector.connector(UTC))), 2)              # the newest version
            self.assertEqual(len(listed(mail_connector.connector({**UTC, "mbox": self.box()}))), 5)       # beside the Mail app

    def test_search_and_health(self):
        c = self.make(mbox=self.box())
        self.assertEqual({r["id"] for r in c.search("bowls")}, {of("a"), of("b")})
        self.assertEqual([r["id"] for r in c.search("Robin bill")][0], of("d"))
        self.assertEqual((len(c.search("example", 2)), c.search("bowls", 5, "note"), c.get("9001"), c.get("m" + "0" * 16)), (2, [], None, None))
        self.assertEqual({k: c.health()[k] for k in ("ok", "as_of", "coverage")}, {"ok": True, "as_of": "2026-01-05", "coverage": {"from": "2026-01-02"}})


class TestMaildir(Files):
    def test_the_mails_of_a_server(self):
        top = mail.maildir(self.dir / "Maildir", self.some())
        r = self.all(maildir=top)
        self.assertEqual(set(r), {of(n) for n in "abcde"})
        self.assertEqual(set(self.all(maildir=top, skip_folders=["Private"])), {of(n) for n in "abcd"})
        os.rename(self.dir / "Maildir/cur/a.host:2,S", self.dir / "Maildir/cur/a.host:2,ST")             # marked as deleted
        mail.maildir(self.dir / "Maildir", [{**self.some()[3], "folder": "Entw&APw-rfe"}, mail.mail("draft", mail.ME, mail.PAT, "x", "2026-01-02 09:00", folder="Entw&APw-rfe")])
        self.assertEqual(set(self.all(maildir=top)), {of(n) for n in "bcde"})

    def test_only_new_files_are_read(self):
        c = self.make(maildir=mail.maildir(self.dir / "Maildir", self.some()))
        first = listed(c)
        with mock.patch.object(mail_connector, "letter", wraps=mail_connector.letter) as read:
            self.assertEqual(listed(c), first)
            self.assertEqual(read.call_count, 0)
            mail.maildir(self.dir / "Maildir", [mail.mail("new", mail.PAT, mail.ME, "New", "2026-01-07 09:00", "A new one.")])
            self.assertEqual(len(listed(c)), len(first) + 1)
            self.assertEqual(read.call_count, 1)


class TestBoth(Files):
    """The same mail in the Mail app and in a file."""

    def both(self, header=True, without=("c", "d"), **o):
        mails = [m for m in self.some() if m["n"] in "abcde"]
        shutil.rmtree(self.dir / "V10", ignore_errors=True)
        return {"folder": mail.app(self.dir / "V10", mails, without, header), **o}

    def test_one_record_with_the_number_that_the_mail_app_gave_it(self):
        alone = {k: v for k, v in self.all(**self.both()).items()}
        self.assertEqual(set(alone), {str(5000 + i) for i in range(1, 6)})
        extra = mail.mail("h", mail.PAT, mail.ME, "Re: Bowls", "2026-01-08 09:00", "One more bowl.", answers=["a", "b"])
        old = mail.mail("i", mail.PAT, mail.ME, "Old times", "2011-01-08 09:00", "From years ago.")
        for header in (True, False):                              # an older Mac's index has no Message-IDs
            r = self.all(**self.both(header, () if not header else ("c", "d")), mbox=self.box([*self.some(), extra, old]))
            self.assertEqual(set(r), {*alone, of("h"), of("i")})
            self.assertEqual(r["5001"], alone["5001"])
            self.assertIn("Here is the bill for the clay.", r["5004"]["text"])               # not downloaded in the Mail app: the file has it
            self.assertIn("attached: bill.pdf", r["5004"]["text"])
            self.assertEqual(r[of("h")]["group"], r["5001"]["group"])
        self.assertTrue(alone["5004"]["text"].endswith("\nattached: bill.pdf, Größe.xlsx"))         # Mail knows their names before it has them
        c = self.make(**self.both(), mbox=self.box([*self.some(), extra, old]))
        self.assertEqual(c.health()["coverage"], {"from": "2011-01-08"})
        self.assertEqual((c.get("5004"), c.get(of("i")), c.get(of("d"))), (self.all(**self.both(), mbox=self.box([*self.some(), extra, old]))["5004"], c.search("old times")[0], None))
        self.assertEqual({x["id"] for x in c.search("bowls")}, {"5001", "5002", of("h")})

    def test_what_is_private_in_one_place_stays_out_of_both(self):
        mails = self.some()
        nothing = [{**m, "raw": m["raw"].replace(b"X-Gmail-Labels", b"X-Nothing")} for m in mails[:5]]
        r = self.all(**self.both(), mbox=self.box(nothing), skip_folders=["Private"])         # private in the Mail app only
        self.assertEqual(set(r), {"5001", "5002", "5003", "5004"})
        labelled = [mail.mail("a", mail.PAT, mail.ME, "Bowls", "2026-01-02 09:00", "x", labels=["Secret"])]
        r = self.all(**self.both(), mbox=self.box(labelled), skip_folders=["Secret"])         # private in the download only
        self.assertEqual(set(r), {"5002", "5003", "5004", "5005"})
        self.assertIsNone(self.make(**self.both(), mbox=self.box(labelled), skip_folders=["Secret"]).get("5001"))

    @unittest.skipUnless(chronicle.CHRONICLE, "CHRONICLE does not name a checkout of Chronicle")
    def test_it_conforms_in_every_form(self):
        from engine.conformance import check
        box, folder = self.box(), mail.maildir(self.dir / "Maildir", self.some())
        for o in ({"folder": False, "mbox": box}, {"folder": False, "maildir": folder}, {**self.both(), "mbox": box, "maildir": folder}):
            for more in ({}, {"start": "2026-01-03"}, {"skip": ["Pat Testley"]}):
                self.assertEqual(check(lambda x: chronicle.load("mail", x), {**UTC, **o, **more}), [], (o, more))


class TestOneMail(unittest.TestCase):
    def test_names_of_what_came_with_it(self):
        m = mail.EmailMessage()
        m.set_content("x")
        m.add_attachment(b"1", maintype="image", subtype="png", filename="logo.png", disposition="inline", cid="<1@x>")
        m.add_attachment(b"1", maintype="image", subtype="jpeg", filename="kiln.jpg", cid="<2@x>")
        m.add_attachment(b"1", maintype="application", subtype="pkcs7-signature", filename="smime.p7s")
        m.add_attachment(b"1", maintype="text", subtype="csv", filename="a\tlist.csv")
        self.assertEqual(mail_connector.attached(mail_connector.email.message_from_bytes(m.as_bytes(), policy=mail_connector.email.policy.default)), ["kiln.jpg", "a list.csv"])

    def test_a_document_makes_it_no_newsletter(self):
        for files, want in (((), True), (("offer.png",), True), (("invoice.pdf",), False)):
            m = mail.mail("x", mail.STUDIO, mail.ME, "x", "2026-01-02 09:00", "x", files=files, **mail.LISTED)
            self.assertEqual(mail_connector.opened(mail_connector.letter(m["raw"], 100))[2], want, files)

    def test_light_leaves_the_text(self):
        for m in (mail.mail("x", mail.PAT, mail.ME, "x", "2026-01-02 09:00", "Größe " * 400, "<p>Größe</p>" * 300, files=["a.bin", "b.bin"]),
                  mail.mail("x", mail.PAT, mail.ME, "x", "2026-01-02 09:00", "short", files=["a.bin"])):
            raw = m["raw"].replace(b"Content-Transfer-Encoding: quoted-printable", b"Content-Transfer-Encoding: Quoted-Printable")
            small = mail_connector.light(raw)
            self.assertLess(len(small), len(raw))
            parse = mail_connector.email.message_from_bytes
            a, b = (parse(x, policy=mail_connector.email.policy.default) for x in (raw, small))
            self.assertEqual((mail_connector.text_of(a), mail_connector.attached(a)), (mail_connector.text_of(b), mail_connector.attached(b)))

    def test_the_name_of_a_folder_on_disk(self):
        self.assertEqual([mail_connector.named(x) for x in ("Entw&APw-rfe", "Tom &- Kim", "a&b", "caf\udce9")], ["Entwürfe", "Tom & Kim", "a&b", "caf?"])

    def test_people_in_a_header(self):
        p = mail_connector.persons
        self.assertEqual(p('"Testley, Pat" <pat@example.com>, robin@example.com'), [("pat@example.com", "Testley, Pat"), ("robin@example.com", "")])
        self.assertEqual(p("=?utf-8?B?SsO2cmcsIEtpbQ==?= <kim@example.com>"), [("kim@example.com", "Jörg, Kim")])
        self.assertIn("kim@example.com", [a for a, _n in p("Kim, of the (guild <kim@example.com")])


if __name__ == "__main__":
    unittest.main()
