"""What each connector returns, what it leaves out, and that it only reads. Every store is made up (stores.py).

`python3 -m unittest discover tests` runs them. The tests against Chronicle itself are in test_with_chronicle.py.
"""
import importlib
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "connectors")]

import ai_chats_connector  # noqa: E402
import calls_connector  # noqa: E402
import connector_common as common  # noqa: E402
import keep_connector  # noqa: E402
import mail_connector  # noqa: E402
import messages_connector  # noqa: E402
import stores  # noqa: E402
import voicemails_connector  # noqa: E402
import whatsapp_connector  # noqa: E402

UTC = {"timezone": "UTC"}


def listed(c, page=2):
    """Every record, by paging as Chronicle does."""
    out, since = [], None
    while True:
        r = c.changes(since, page)
        out += r["records"]
        if not r["more"]:
            return out
        since = r["next"]


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.book = stores.contacts(self.dir / "contacts")

    def titles(self, c):
        return sorted(r["title"] for r in listed(c))

    def text(self, c):
        return "\n".join("%s\n%s" % (r["title"], r.get("text", "")) for r in listed(c))


class TestMessages(Base):
    def make(self, **o):
        db = self.dir / "chat.db"
        if not db.exists():
            stores.messages(db)
        return messages_connector.connector({"db": str(db), "contacts": self.book, **UTC, **o})

    def test_a_day_of_a_chat_is_one_record(self):
        r = next(r for r in listed(self.make()) if r["title"] == "Pat Testley" and r["when"] == "2026-01-02")
        self.assertEqual(r["text"].split("\n"), ["Pat Testley: Is the pottery fair on Saturday?", "me: Yes, in Exampleton. Door code: 4821",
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
        self.assertEqual({r["group"] for r in day}, {day[0]["id"]})
        self.assertEqual(sum(r["text"].count("message number") for r in day), 1200)
        self.assertTrue(all(len(r["text"]) <= common.PART for r in day))

    def test_a_deleted_message_is_gone_from_the_list(self):
        c = self.make()
        stores.run_sql(c.o["db"], "DELETE FROM chat_message_join WHERE message_id = 7")
        self.assertNotIn("bowls", self.text(c))
        self.assertTrue(c.changes()["full"])


class TestWhatsApp(Base):
    def make(self, **o):
        db = self.dir / "wa" / "ChatStorage.sqlite"
        if not db.exists():
            stores.whatsapp(self.dir / "wa")
        return whatsapp_connector.connector({"db": str(db), "contacts": self.book, **UTC, **o})

    def test_chats_groups_and_captions(self):
        got = {r["title"]: r["text"] for r in listed(self.make())}
        self.assertEqual(got["Pat Testley"], "Pat Testley: The kiln is hot\nme: On my way\nPat Testley: [photo] the blue bowl")
        self.assertEqual(got["Clay buyers"], "Lee Mockford: Who brings clay?")
        self.assertEqual(set(got), {"Pat Testley", "Clay buyers", "Robin Samplewood", "Kim M"})      # no status updates

    def test_skip_by_number_finds_an_address_without_one(self):
        self.assertNotIn("Robin Samplewood", self.titles(self.make(skip=["(202) 555-0102"])))
        self.assertNotIn("Clay buyers", self.titles(self.make(skip=["Pat Testley"])))
        self.assertNotIn("Clay buyers", self.titles(self.make(skip=["clay buyers"])))


class TestCalls(Base):
    def make(self, **o):
        db = self.dir / "calls.storedata"
        if not db.exists():
            stores.calls(db)
        return calls_connector.connector({"db": str(db), "contacts": self.book, **UTC, **o})

    def test_what_a_call_says(self):
        r = {r["id"]: r for r in listed(self.make())}
        self.assertEqual(r["C1"]["title"], "Call from Pat Testley")
        self.assertEqual(r["C1"]["text"], "incoming phone call on Friday 2026-01-02 at 09:00\nlasted 12 min 34 s\nnumber: +12025550101")
        self.assertEqual(r["C2"]["title"], "Missed call from K MOCKFORD")
        self.assertIn("no answer", r["C3"]["text"])
        self.assertEqual(r["C1"]["group"], r["C3"]["group"])
        self.assertEqual((r["C4"]["title"], r["C4"]["text"].split("\n")[1]), ("Called Pat Testley, Robin Samplewood", "lasted 1 h 2 min"))
        self.assertEqual(r["call-5"]["title"], "Call from an unknown number")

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


class TestVoicemails(Base):
    def make(self, **o):
        db = self.dir / "vm.sqlitedb"
        if not db.exists():
            stores.voicemails(db)
        return voicemails_connector.connector({"db": str(db), "contacts": self.book, **UTC, **o})

    def test_transcripts_of_both_kinds(self):
        got = listed(self.make())
        self.assertEqual([r["title"] for r in got], ["Voicemail from Pat Testley", "Voicemail from " + stores.KIM, "Voicemail from Pat Testley"])
        self.assertEqual(got[0]["text"], "voicemail left on Friday 2026-01-02 at 09:00, 21 s long\nnumber: +12025550101\nHi, the glaze has arrived.")
        self.assertIn("heather honey", got[1]["text"])
        self.assertIn("FaceTime message", got[2]["text"])
        self.assertIn("(no transcript)", got[2]["text"])

    def test_left_out(self):
        text = self.text(self.make())
        self.assertNotIn("yacht", text)                      # blocked
        self.assertNotIn("deleted on the phone", text)
        self.assertEqual(self.titles(self.make(skip=["Pat Testley"])), ["Voicemail from " + stores.KIM])

    def test_a_transcript_of_an_unknown_kind(self):
        for blob in (b"", b"junk", stores.pieces(), None):
            self.assertEqual(voicemails_connector.transcript(blob), "")

    def test_an_older_mac(self):
        h = voicemails_connector.connector({"db": str(self.dir / "none")}).health()
        self.assertEqual((h["ok"], h["detail"]), (False, "the voicemail store (macOS 26 or newer) is not there"))


class TestMail(Base):
    def make(self, **o):
        root = self.dir / "V10"
        if not root.exists():
            stores.mail(root)
        return mail_connector.connector({"folder": str(root), **UTC, **o})

    def test_a_mail(self):
        r = {r["id"]: r for r in listed(self.make())}
        self.assertEqual(r["9001"]["text"], "From: Pat Testley <pat@example.com>\nTo: Me <me@example.org>\n\nShall we fire the kiln on Sunday?\nPat")
        self.assertEqual((r["9002"]["title"], r["9002"]["source_ref"]), ("Re: Firing the kiln", "[Gmail]/Sent Mail"))
        self.assertTrue(r["9002"]["text"].endswith("see you at the kiln."))                       # no quoted reply
        self.assertEqual(r["9001"]["group"], r["9002"]["group"])
        self.assertTrue(r["9003"]["text"].endswith("The guild meets on Tuesday.\nBring clay."))  # HTML, no styles, no quote
        self.assertEqual(r["9006"]["text"], "From: Fakeville Shop <news@shop.example.net>\nTo: me@example.net")      # not downloaded yet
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


class TestKeep(Base):
    def make(self, **o):
        if not (self.dir / "takeout").exists():
            stores.keep(self.dir / "takeout")
        return keep_connector.connector({"folder": str(self.dir / "takeout"), **UTC, **o})

    def test_notes_and_lists(self):
        got = {r.get("title"): r for r in listed(self.make())}
        self.assertEqual(got["Glaze"]["text"], "labels: Pottery\nAsh glaze needs cone 10\n\nAsk Pat")
        self.assertEqual((got["Glaze"]["when"], got["Glaze"]["updated"]), ("2026-01-02", "2026-01-02T09:00:00Z"))
        self.assertEqual(got[None]["text"], "[x] clay\n[ ] sponge")
        self.assertIn("(a picture without words)", got)
        self.assertNotIn("Old", got)

    def test_left_out(self):
        self.assertNotIn("Diary", {r.get("title") for r in listed(self.make(skip_labels=["private"]))})
        self.assertNotIn(None, {r.get("title") for r in listed(self.make(skip_archived=True))})
        self.assertEqual(self.make(skip_labels=["Privat"]).health()["detail"], "1 of the names under skip_labels match no label")

    def test_a_zip_and_a_copy(self):
        folder = stores.keep(self.dir / "takeout")
        with zipfile.ZipFile(self.dir / "t.zip", "w") as z:
            for p in Path(folder).rglob("*"):
                z.write(p, p.relative_to(folder))
        self.assertEqual(listed(self.make(folder=str(self.dir / "t.zip"))), listed(self.make()))
        c = keep_connector.connector({"db": stores.keep_copy(self.dir / "keep.db"), "skip_labels": ["Private"], **UTC})
        self.assertEqual(listed(c), [{"id": "n1", "type": "note", "title": "Glaze", "text": "labels: Pottery\nAsh glaze needs cone 10", "when": "2026-01-02",
                                      "updated": "2026-01-02T09:00:00Z", "link": "https://keep.example.com/n1"}])
        for bad in ({}, {"db": "a", "folder": "b"}):
            with self.assertRaises(ValueError):
                keep_connector.connector(bad)

    def test_many_notes_changed_on_one_day_keep_the_day_they_were_made(self):
        db = stores.keep_copy(self.dir / "keep.db")
        for i in range(120):
            stores.run_sql(db, "INSERT INTO notes VALUES(?,?,?,'','2024-03-04T09:00:00Z','2026-02-02T09:00:00Z',NULL,0)", ("b%d" % i, "Note %d" % i, "text"))
        self.assertEqual(keep_connector.connector({"db": db, **UTC}).get("b7")["when"], "2024-03-04")


class TestAIChats(Base):
    def make(self, **o):
        return ai_chats_connector.connector({**UTC, **o})

    def test_claude_and_chatgpt_downloads(self):
        stores.claude_export(self.dir / "ai" / "one" / "conversations.json")
        stores.chatgpt_export(self.dir / "ai" / "two" / "conversations-000.json")
        got = {r["id"]: r for r in listed(self.make(exports=str(self.dir / "ai")))}
        self.assertEqual(set(got), {"claude:aaaa-1", "chatgpt:bbbb-1"})
        self.assertEqual(got["claude:aaaa-1"]["text"], "me: How hot for an ash glaze?\nClaude: Cone 10, in reduction.")
        self.assertEqual(got["chatgpt:bbbb-1"]["text"], "me: Do bees sleep in winter?\nChatGPT: They cluster for warmth. Heather honey helps.")
        self.assertEqual((got["claude:aaaa-1"]["when"], got["claude:aaaa-1"]["link"]), ("2026-01-02", "https://claude.ai/chat/aaaa-1"))

    def test_the_newest_copy_wins(self):
        stores.claude_export(self.dir / "ai" / "a" / "conversations.json", "2026-02-02T10:00:00Z", "Newer answer")
        plain = stores.claude_export(self.dir / "x" / "conversations.json")
        with zipfile.ZipFile(self.dir / "ai" / "old.zip", "w") as z:
            z.write(plain, "data/conversations.json")
        self.assertIn("Newer answer", self.text(self.make(exports=[str(self.dir / "ai")])))

    def test_claude_code(self):
        c = self.make(claude_code=stores.claude_code(self.dir / "projects"))
        (r,) = listed(c)
        self.assertEqual((r["id"], r["title"]), ("claude_code:cccc-1", "Kiln timer"))
        self.assertEqual(r["text"], "me: Write a kiln timer\nClaude: The timer counts down from cone 10.")
        self.assertEqual(listed(self.make(claude_code=str(self.dir / "projects"), skip=["kiln timer"])), [])
        self.assertEqual(listed(self.make(claude_code=str(self.dir / "projects"), skip=["/TMP/kiln"])), [])

    def test_a_session_that_expires(self):
        folder = stores.claude_code(self.dir / "projects")
        keep, drop = (self.make(claude_code=folder, keep_expired=k) for k in (True, False))
        end = keep.changes()["next"]
        file = self.dir / "projects" / "-tmp-kiln" / "cccc-1.jsonl"
        file.rename(self.dir / "gone")
        self.assertEqual((keep.changes(end)["records"], keep.changes(end).get("full")), ([], None))
        self.assertEqual((drop.changes()["records"], drop.changes()["full"]), ([], True))
        (self.dir / "gone").rename(file)
        os.utime(file, ns=(2 * 10 ** 18, 2 * 10 ** 18))
        self.assertEqual(len(keep.changes(end)["records"]), 1)

    def test_a_long_conversation(self):
        p = Path(stores.claude_export(self.dir / "ai" / "conversations.json"))
        chats = json.loads(p.read_text())
        chats[0]["chat_messages"] = [{"sender": "human" if i % 2 == 0 else "assistant", "created_at": "2026-01-%02dT09:00:00Z" % (1 + i // 20),
                                      "content": [{"type": "text", "text": "turn %d " % i + "kiln " * 60}]} for i in range(400)]
        p.write_text(json.dumps(chats))
        got = listed(self.make(exports=[str(p)]))
        self.assertGreater(len(got), 2)
        self.assertEqual(sum(r["text"].count("turn ") for r in got), 400)
        self.assertLess(got[0]["when"], got[-1]["when"])
        self.assertEqual({r["group"] for r in got}, {"claude:aaaa-1"})
        (r,) = listed(self.make(exports=[str(p)], turn_chars=6))
        self.assertEqual(r["text"].split("\n")[0], "me: turn 0 (and %d more characters)" % (len("turn 0 " + "kiln " * 60) - 1 - 6))

    def test_a_broken_download(self):
        stores.claude_export(self.dir / "ai" / "conversations.json")
        (self.dir / "ai" / "half.zip").write_bytes(b"PK half a file")
        r = self.make(exports=[str(self.dir / "ai")]).changes()
        self.assertEqual((len(r["records"]), r["partial"]), (1, True))


class TestAll(Base):
    def every(self):
        return {name: (importlib.import_module(name + "_connector"), options) for name, options in stores.everything(self.dir / "all").items()}

    def test_a_misspelt_option_is_refused(self):
        for name, (module, options) in self.every().items():
            for bad in ({"skips": ["Pat"]}, {"start": "yesterday"}, {"timezone": "Nowhere/Land"}):
                with self.assertRaises(ValueError, msg=name):
                    module.connector({**options, **bad})
        with self.assertRaises(ValueError):
            messages_connector.connector({"skip": "Pat"})

    def test_a_missing_store_says_so_without_its_path(self):
        for name, (module, options) in self.every().items():
            gone = {k: (str(self.dir / "nowhere") if isinstance(v, str) and k != "contacts" else [str(self.dir / "nowhere")] if k == "exports" else v)
                    for k, v in options.items()}
            h = module.connector(gone).health()
            self.assertFalse(h["ok"], name)
            self.assertNotIn(str(self.dir), h["detail"])

    def test_odd_searches(self):
        for name, (module, options) in self.every().items():
            c = module.connector(options)
            for q in ("", "%", "\"", "a", "zzzz", "\x00"):
                self.assertEqual(c.search(q), [], name)
            self.assertIsInstance(c.search("' OR 1=1 --"), list)
            self.assertEqual(c.search("kiln", type="nonsense"), [])
            self.assertIsNone(c.get("no-such-record"))

    def test_from_a_shell(self):
        module, options = self.every()["messages"]
        out = subprocess.run([sys.executable, module.__file__, "search", '{"query": "pottery"}', "--options", json.dumps(options)],
                             capture_output=True, text=True, cwd="/")
        self.assertEqual(json.loads(out.stdout)[0]["title"], "Pat Testley")
        out = subprocess.run([sys.executable, module.__file__, "health", "--options", '{"skips": []}'], capture_output=True, text=True)
        self.assertEqual((out.returncode, out.stderr.startswith("error: unknown option skips")), (1, True))


if __name__ == "__main__":
    unittest.main()
