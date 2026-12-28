"""The ai_chats connector: what it returns and what it leaves out."""
import json
import os
import re
import unittest
import zipfile
from pathlib import Path

from base import UTC, Base, common, listed
from stores import ai_chats

import ai_chats_connector


def words(r):
    """The text of a record without the lines that say what day it is."""
    return "\n".join(x for x in r["text"].split("\n") if not re.fullmatch(r"\(\w+day [\d-]+, from [\d:]+ [AP]M\)", x))


class TestAIChats(Base):
    def make(self, **o):
        return ai_chats_connector.connector({**UTC, **o})

    def test_claude_and_chatgpt_downloads(self):
        ai_chats.claude_export(self.dir / "ai" / "one" / "conversations.json")
        ai_chats.chatgpt_export(self.dir / "ai" / "two" / "conversations-000.json")
        got = {r["id"]: r for r in listed(self.make(exports=str(self.dir / "ai")))}
        self.assertEqual(set(got), {"claude:aaaa-1", "chatgpt:bbbb-1"})
        self.assertEqual(words(got["claude:aaaa-1"]), "me: How hot for an ash glaze?\nClaude: Cone 10, in reduction.")
        self.assertEqual(words(got["chatgpt:bbbb-1"]), "me: Do bees sleep in winter?\nChatGPT: They cluster for warmth. Heather honey helps.")
        self.assertEqual((got["claude:aaaa-1"]["when"], got["claude:aaaa-1"]["link"]), ("2026-01-02", "https://claude.ai/chat/aaaa-1"))

    def test_the_newest_copy_wins(self):
        ai_chats.claude_export(self.dir / "ai" / "a" / "conversations.json", "2026-02-02T10:00:00Z", "Newer answer")
        plain = ai_chats.claude_export(self.dir / "x" / "conversations.json")
        with zipfile.ZipFile(self.dir / "ai" / "old.zip", "w") as z:
            z.write(plain, "data/conversations.json")
        self.assertIn("Newer answer", self.text(self.make(exports=[str(self.dir / "ai")])))

    def test_claude_code(self):
        c = self.make(claude_code=ai_chats.claude_code(self.dir / "projects"))
        (r,) = listed(c)
        self.assertEqual((r["id"], r["title"]), ("claude_code:cccc-1", "Kiln timer"))
        self.assertEqual(words(r), "me: Write a kiln timer\nClaude: The timer counts down from cone 10.")
        self.assertEqual(listed(self.make(claude_code=str(self.dir / "projects"), skip=["kiln timer"])), [])
        self.assertEqual(listed(self.make(claude_code=str(self.dir / "projects"), skip=["/TMP/kiln"])), [])

    def test_a_session_that_expires(self):
        folder = ai_chats.claude_code(self.dir / "projects")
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
        p = Path(ai_chats.claude_export(self.dir / "ai" / "conversations.json"))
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
        self.assertEqual(words(r).split("\n")[0], "me: turn 0 (and %d more characters)" % (len("turn 0 " + "kiln " * 60) - 1 - 6))

    def test_a_broken_download(self):
        ai_chats.claude_export(self.dir / "ai" / "conversations.json")
        (self.dir / "ai" / "half.zip").write_bytes(b"PK half a file")
        r = self.make(exports=[str(self.dir / "ai")]).changes()
        self.assertEqual((len(r["records"]), r["partial"]), (1, True))


NINE = "2026-01-07T09:%02d:00.000Z"


class TestWhoTyped(Base):
    """Claude Code sessions: what a person typed, and what a program sent."""

    def sessions(self, *lines, name="s-1", **o):
        folder = ai_chats.session(self.dir / "p", name, *lines)
        return ai_chats_connector.connector({**UTC, "claude_code": folder, **o})

    def test_a_program(self):
        c = self.sessions(ai_chats.sent("Sort these kiln notes", NINE % 0), ai_chats.answer("Sorted.", NINE % 1))
        (r,) = listed(c)
        self.assertEqual((r["title"], words(r)), ("Started by a program: Sort these kiln notes, 9:00 AM", "a program: Sort these kiln notes\nClaude: Sorted."))
        self.assertRegex(r["title"], c.describe()["suggest"]["demote"])
        self.assertEqual(c.health()["detail"], "1 of 1 conversations were started by a program")

    def test_a_person_who_joins_in(self):
        c = self.sessions(ai_chats.sent("Sort these kiln notes", NINE % 0), ai_chats.answer("Sorted.", NINE % 1),
                          ai_chats.typed("Now by glaze", NINE % 2), ai_chats.answer("Done.", NINE % 3))
        (r,) = listed(c)
        self.assertEqual((r["title"], words(r).split("\n")[::2]), ("Sort these kiln notes", ["a program: Sort these kiln notes", "me: Now by glaze"]))
        self.assertNotRegex(r["title"], c.describe()["suggest"]["demote"])
        self.assertEqual(c.health()["detail"], "read-only")

    def test_an_older_file_that_does_not_say(self):
        (r,) = listed(self.sessions({"type": "user", "timestamp": NINE % 0, "promptSource": "sdk", "message": {"role": "user", "content": "Which kiln?"}}))
        self.assertEqual((r["title"], words(r)), ("Which kiln?", "me: Which kiln?"))

    def test_an_interrupted_program_stays_a_program(self):
        stop = {"type": "user", "timestamp": NINE % 1, "message": {"role": "user", "content": [{"type": "text", "text": "[Request interrupted by user]"}]}}
        (r,) = listed(self.sessions(ai_chats.sent("Sort these kiln notes", NINE % 0), stop))
        self.assertEqual(words(r), "a program: Sort these kiln notes")

    def test_what_is_typed_while_claude_is_busy(self):
        (r,) = listed(self.sessions(
            ai_chats.typed("Mix a glaze", NINE % 0), ai_chats.waited("With less iron", NINE % 1), ai_chats.waited("Twice in the file", NINE % 2),
            ai_chats.waited("<task-notification>done</task-notification>", NINE % 3, "task-notification", "task-notification"),
            ai_chats.typed("Twice in the file", NINE % 4), ai_chats.answer("Mixed.", NINE % 5)))
        self.assertEqual(words(r), "me: Mix a glaze\nme: With less iron\nme: Twice in the file\nClaude: Mixed.")

    def test_a_command_and_what_was_typed_after_it(self):
        command = "<command-message>%s</command-message>\n<command-name>/%s</command-name>\n<command-args>%s</command-args>"
        (r,) = listed(self.sessions(ai_chats.typed(command % ("clear", "clear", ""), NINE % 0), ai_chats.typed(command % ("find", "find", "a kiln shelf"), NINE % 1)))
        self.assertEqual((r["title"], words(r)), ("/find a kiln shelf", "me: /find a kiln shelf"))

    def test_a_session_of_answers_only(self):
        (r,) = listed(self.sessions(ai_chats.typed("<wake>hidden</wake>", NINE % 0), ai_chats.answer("The kiln is cold.", NINE % 1)))
        self.assertEqual((r["title"], words(r)), ("The kiln is cold.", "Claude: The kiln is cold."))

    def test_the_day_stands_in_the_text(self):
        (r,) = listed(self.sessions(ai_chats.typed("Which kiln?", "2026-01-07T09:05:00.000Z"), ai_chats.answer("The small one.", "2026-01-07T23:59:00.000Z"),
                                    ai_chats.typed("Which shelf?", "2026-01-09T14:30:00.000Z")))
        self.assertEqual(r["text"], "(Wednesday 2026-01-07, from 9:05 AM)\nme: Which kiln?\nClaude: The small one.\n(Friday 2026-01-09, from 2:30 PM)\nme: Which shelf?")

    def test_titles(self):
        ask, made, named = ai_chats.sent("Sort", NINE % 0), {"type": "ai-title", "aiTitle": "Sorted notes"}, {"type": "custom-title", "customTitle": "My notes"}
        for lines, title in (((ask, made), "Sorted notes"), ((ask, named, made), "My notes")):
            (r,) = listed(self.sessions(*lines))
            self.assertEqual(r["title"], "Started by a program: " + title)

    def test_leaving_programs_out(self):
        self.sessions(ai_chats.sent("Sort these kiln notes", NINE % 0))
        c = self.sessions(ai_chats.typed("Which kiln?", NINE % 0), name="s-2", skip_automatic=True)
        self.assertEqual(self.titles(c), ["Which kiln?"])
        self.assertEqual((c.search("kiln notes sort", 9)[0]["title"], c.get("claude_code:s-1")), ("Which kiln?", None))
        self.assertEqual(c.health()["coverage"], {"from": "2026-01-07", "cut": 0, "left_out": 1})
        with self.assertRaises(ValueError):
            self.sessions(name="s-2", skip_automatic="yes")

    def test_how_much_is_cut(self):
        c = self.sessions(ai_chats.typed("Which kiln is the best one?", NINE % 0), turn_chars=10)
        self.assertEqual(c.health()["coverage"]["cut"], 1)


class TestAnUpdate(Base):
    """From a memory that release 1.0.0 filled, with chats in it that have left the store since."""

    def setUp(self):
        super().setUp()
        for i in range(5):
            ai_chats.program(self.dir / "p", "s-%d" % i, "Sort batch %d" % i)
            os.utime(self.dir / "p" / "-tmp-kiln" / ("s-%d.jsonl" % i), ns=(10 ** 18 + i, 10 ** 18 + i))
        self.o = {**UTC, "claude_code": str(self.dir / "p"), "keep_expired": True}
        # what 1.0.0 left behind: eight letters for its options, the time of the newest file and that file's record
        first = {"start": "", "timezone": "UTC", "exports": [], "claude_code": self.o["claude_code"], "skip": [], "turn_chars": 8000, "keep_expired": True}
        self.end = "%s:%020d claude_code:s-4" % (common.short_hash(json.dumps(first, sort_keys=True))[:8], 10 ** 18 + 4)

    def test_everything_still_there_is_listed_once_more_and_nothing_goes(self):
        (self.dir / "p" / "-tmp-kiln" / "s-0.jsonl").unlink()
        c, since, got = ai_chats_connector.connector(self.o), self.end, []
        while True:
            r = c.changes(since, 3)
            self.assertEqual((r["deleted"], r.get("full")), ([], None))
            got, since = got + [x["id"][-3:] for x in r["records"]], r["next"]
            if not r["more"]:
                break
        self.assertEqual(got, ["s-1", "s-2", "s-3", "s-4"])
        self.assertEqual((c.changes(since)["records"], c.changes(since)["next"]), ([], since))
        ai_chats.program(self.dir / "p", "s-9")
        self.assertEqual([x["id"] for x in c.changes(since)["records"]], ["claude_code:s-9"])

    def test_what_is_left_out_goes_also_when_the_list_starts_from_nothing(self):
        for more in ({"skip": ["batch 2"]}, {"skip_automatic": True}, {"start": "2030-01-01"}):
            first = ai_chats_connector.connector({**self.o, **more}).changes(None, 2)
            left = {r["id"] for r in listed(ai_chats_connector.connector({**self.o, **more}))}
            self.assertEqual(set(first["deleted"]) | left, {"claude_code:s-%d" % i for i in range(5)}, more)
            self.assertFalse(set(first["deleted"]) & left)

    def test_the_new_option_starts_over_only_when_it_is_used(self):
        self.assertIsNone(ai_chats_connector.connector({**self.o, "skip_automatic": False}).changes(self.end).get("full"))
        self.assertTrue(ai_chats_connector.connector({**self.o, "skip_automatic": True}).changes(self.end)["full"])


if __name__ == "__main__":
    unittest.main()
