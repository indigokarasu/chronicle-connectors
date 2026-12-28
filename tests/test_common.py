"""What the connectors share (connector_common.py), and what holds for every one of them.

The first part goes through all connectors in the folder by itself: a new one needs no change here.
"""
import importlib
import json
import os
import re
import subprocess
import sys
import time
import unittest
from datetime import date
from unittest import mock

import stores
from base import UTC, Base, common, listed

import messages_connector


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

    def test_what_a_connector_suggests_and_covers(self):
        whole = lambda low, high: lambda v: type(v) is int and low <= v <= high  # noqa: E731
        flag, share = lambda v: type(v) is bool, lambda v: type(v) in (int, float) and 0 <= v <= 1
        suggest = {"by_date": flag, "cards": flag, "one_per_title": flag, "demote": lambda v: bool(re.compile(v)), "passages": whole(1, 1000),
                   "min_keep": share, "stale_days": lambda v: type(v) in (int, float) and v >= 0}
        counts = {"from": lambda v: bool(date.fromisoformat(v)), **{k: whole(0, 10 ** 12) for k in ("cut", "without_text", "unnamed", "left_out")}}
        for name, (module, options) in self.every().items():
            c = module.connector(options)
            for said, known in ((c.describe().get("suggest", {}), suggest), (c.health().get("coverage", {}), counts)):
                for k, v in said.items():
                    self.assertIn(k, known, name)
                    self.assertTrue(known[k](v), (name, k, v))

    def test_a_source_that_keeps_can_stop_keeping(self):
        """The cursor from the time of keeping, whole or half way through a list, must not stop the source."""
        tried = set()
        for name, (module, options) in self.every().items():
            c = module.connector(options)
            if c.KEEP not in c.o:
                continue
            tried.add(name)
            every, keeping = [r["id"] for r in listed(c)], module.connector({**options, c.KEEP: True})
            for since in (keeping.changes(None, 1)["next"], news(keeping, None)[1]):
                self.assertRegex(since, "^[0-9a-f]{8}[!:?]", name)
                self.assertEqual(c.changes(since, 1), c.changes(None, 1), name)
                self.assertEqual([r["id"] for r in c.changes(since, 1000)["records"]], every, name)
        self.assertEqual(tried, {"ai_chats", "calls", "messages", "voicemails"})

    def test_an_option_added_later_is_named(self):
        for name, (module, options) in self.every().items():
            c = module.connector(options)
            self.assertLessEqual(set(c.LATER), set(c.OPTIONS), name)

    def test_a_cursor_of_the_first_release_still_counts(self):
        """The expired calls and chats of whoever uses 1.0.0 are only in the index. A new option that is not in LATER,
        or a changed default, would make the source start over and drop them. If this fails, change that and not the test."""
        for name, options, mark in (("calls", {"db": "/made/up/calls", "contacts": "/made/up/book", "keep_expired": True}, "a7ba7cc0"),
                                    ("calls", {"keep_expired": True, "skip": ["Pat Testley"], "timezone": "UTC"}, "4d535967"),
                                    ("ai_chats", {"claude_code": True, "keep_expired": True}, "c3eb6a46")):
            self.assertEqual(importlib.import_module(name + "_connector").connector(options).mark(), mark, (name, options))


class Shelf(common.Source):
    """A small source: rows are (number, id, text, settled)."""
    NAME, TITLE, ABOUT, TYPES = "shelf", "Shelf", "Made-up things.", ["thing"]
    OPTIONS = {"skip": [], "keep_expired": False}

    def setup(self):
        self.rows, self.walks = [], []

    def walk(self, after, trouble):
        self.walks.append(after)
        for n, rid, text, _settled in self.rows:
            if n > int(after or 0) and rid not in self.o["skip"]:
                yield str(n), {"id": rid, "type": "thing", "title": rid, "text": text, "when": "2026-01-02"}

    def settled(self, record):
        return next(r[3] for r in self.rows if r[1] == record["id"])


def news(c, since, page=50):
    """(ids, cursor) of everything new since a cursor, by paging"""
    ids = []
    while True:
        r = c.changes(since, page)
        ids += [x["id"] for x in r["records"]]
        since = r["next"]
        if not r["more"]:
            return ids, since


class TestKeeping(unittest.TestCase):
    def make(self, *rows, **o):
        c = Shelf({"keep_expired": True, **o})
        c.rows = list(rows)
        return c

    def test_what_an_option_leaves_out_is_named_when_a_list_starts_from_nothing(self):
        c = self.make((1, "a", "one", True), (2, "b", "two", True))
        c.without = lambda: ["gone"]
        first = c.changes(None, 1)
        self.assertEqual((first["deleted"], first["more"]), (["gone"], True))
        self.assertEqual(c.changes(first["next"], 1)["deleted"], [])

    def test_all_settled_is_as_it_was(self):
        c = self.make((1, "a", "x", True), (9, "b", "x", True), (10, "c", "x", True))
        ids, end = news(c, None, 2)
        self.assertEqual((ids, end), (["a", "b", "c"], c.mark() + ":10"))
        self.assertEqual(news(c, end), ([], end))
        self.assertEqual(c.walks[-1], "10")                  # nothing old is read again
        del c.rows[0]
        c.rows.append((11, "d", "x", True))
        self.assertEqual(news(c, end), (["d"], c.mark() + ":11"))

    def test_a_record_that_may_change_is_listed_again_until_it_is_settled(self):
        c = self.make((1, "a", "x", True), (2, "b", "(no words yet)", False), (3, "c", "x", True))
        for page in (1, 2, 50):
            ids, end = news(c, None, page)
            self.assertEqual(ids, ["a", "b", "c"], page)
            self.assertEqual(news(c, end, page), ([], end))  # not again while it stays as it is
        c.rows[1] = (2, "b", "the words came", True)
        self.assertEqual(news(c, end), (["b"], c.mark() + ":3"))
        c.rows[1] = (2, "b", "too late", True)
        self.assertEqual(news(c, c.mark() + ":3")[0], [])

    def test_one_that_is_settled_without_a_change(self):
        c = self.make((1, "a", "(no words yet)", False))
        end = news(c, None)[1]
        c.rows[0] = (1, "a", "(no words yet)", True)
        self.assertEqual(news(c, end), ([], c.mark() + ":1"))

    def test_changes_while_paging(self):
        rows = [(i, "r%d" % i, "x", i < 3) for i in range(1, 9)]
        c = self.make(*rows)
        end = news(c, None, 3)[1]
        c.rows = [(n, i, "y" if n in (4, 5, 8) else t, s) for n, i, t, s in rows if n != 6] + [(9, "r9", "x", True)]
        for page in (1, 2, 50):
            self.assertEqual(news(c, end, page)[0], ["r4", "r5", "r8", "r9"], page)      # and r6, which is gone, stays in memory

    def test_a_late_one_among_the_open_ones(self):
        c = self.make((1, "a", "x", False), (5, "b", "x", False))
        end = news(c, None)[1]
        c.rows.insert(1, (3, "late", "x", False))
        self.assertEqual(news(c, end)[0], ["late"])

    def test_the_cursor_stays_small(self):
        c = self.make(*((i, "r%d" % i, "x", False) for i in range(1, 31)))
        with mock.patch.object(common, "WATCH", 10):
            ids, end = news(c, None, 7)
            self.assertEqual((len(ids), len(json.loads(end[9:])[1]), json.loads(end[9:])[0]), (30, 10, "20"))
            self.assertEqual(news(c, end), ([], end))

    def test_a_new_skip_brings_the_whole_list_once(self):
        rows = (1, "a", "x", True), (2, "b", "(no words yet)", False)
        end = news(self.make(*rows), None)[1]
        r = self.make(*rows, skip=["b"]).changes(end)
        self.assertEqual(([x["id"] for x in r["records"]], r["full"], r.get("next")), (["a"], True, None))

    def test_an_option_added_later_counts_once_it_is_set(self):
        class Newer(Shelf):
            OPTIONS = {**Shelf.OPTIONS, "short": False}
        class Careful(Newer):
            LATER = ("short",)
        old = self.make().mark()
        self.assertNotEqual(Newer({"keep_expired": True}).mark(), old)
        self.assertEqual(Careful({"keep_expired": True}).mark(), old)
        self.assertEqual(Careful({"keep_expired": True, "short": False}).mark(), old)
        self.assertNotEqual(Careful({"keep_expired": True, "short": True}).mark(), old)

    def test_describe_and_health(self):
        c = self.make((1, "a", "x", True))
        self.assertNotIn("suggest", c.describe())
        self.assertEqual(c.health(), {"ok": True, "as_of": "2026-01-02", "detail": "read-only"})

        class More(Shelf):
            SUGGEST = {"by_date": True}

            def coverage(self):
                return {"from": "2026-01-02", "cut": 0, "unnamed": None}
        self.assertEqual(More({}).describe()["suggest"], {"by_date": True})
        self.assertEqual(More({}).health()["coverage"], {"from": "2026-01-02", "cut": 0})


class TestTimes(unittest.TestCase):
    def test_in_words(self):
        c = Shelf(UTC)
        at = lambda t: stores.at("2027-01-05 " + t)  # noqa: E731
        self.assertEqual(c.moment(at("09:00")), "Tuesday 2027-01-05, 9:00 AM")
        self.assertEqual([c.clock(at(t)) for t in ("00:05", "11:59", "12:00", "15:40")], ["12:05 AM", "11:59 AM", "12:00 PM", "3:40 PM"])
        self.assertEqual(c.span(at("09:00"), at("10:30")), "Tuesday 2027-01-05, 9:00 AM to 10:30 AM")
        self.assertEqual(c.span(at("23:00"), at("23:00") + 7200), "Tuesday 2027-01-05, 11:00 PM to Wednesday 2027-01-06, 1:00 AM")
        self.assertEqual(c.span(at("09:00")), c.moment(at("09:00")))
        self.assertEqual(c.span(at("09:00"), at("09:00")), c.moment(at("09:00")))

    def test_in_the_zone_of_the_options(self):
        c = Shelf({"timezone": "Asia/Tokyo"})
        self.assertEqual(c.moment(stores.at("2027-01-05 20:00")), "Wednesday 2027-01-06, 5:00 AM")
        c = Shelf({"timezone": "Europe/Berlin"})             # the night the clocks go back: 2:30 comes twice
        self.assertEqual([c.clock(stores.at("2026-10-25 " + t)) for t in ("00:30", "01:30", "02:30")], ["2:30 AM", "2:30 AM", "3:30 AM"])


class TestFiles(Base):
    def test_read_once_until_it_changes(self):
        f, files, read = self.dir / "a.txt", common.Files(), []

        def how(p):
            read.append(p)
            return p.read_text()
        f.write_text("one")
        self.assertEqual([files.read(f, how), files.read(f, how), files.read(f, how, "part")], ["one"] * 3)
        self.assertEqual(len(read), 2)                       # each part by itself
        f.write_text("longer")
        self.assertEqual(files.read(f, how), "longer")
        f.write_text("LONGER")                               # the same size, another time
        os.utime(f, ns=(1, 1))
        self.assertEqual(files.read(f, how), "LONGER")
        files.only([f])
        files.read(f, how)
        self.assertEqual(len(read), 4)
        files.only([])
        self.assertEqual(files.known, {})
        f.unlink()
        with self.assertRaises(FileNotFoundError):
            files.read(f, how)

    def test_a_failure_is_not_kept(self):
        f, files = self.dir / "a.txt", common.Files()
        f.write_text("x")
        with self.assertRaises(ValueError):
            files.read(f, int_of)
        self.assertEqual(files.read(f, lambda p: "fine"), "fine")


def int_of(path):
    return int(path.read_text())


class TestChatDays(Base):
    """The parts of a messenger that are off until a connector turns them on, tried on the made-up Messages."""

    def make(self, **attributes):
        db = self.dir / "chat.db"
        if not db.exists():
            stores.of("messages").build(db)
        return type("Changed", (messages_connector.Messages,), attributes)({"db": str(db), "contacts": self.book, **UTC})

    def say(self, n, when, text, chat=1):
        db = str(self.dir / "chat.db")
        stores.run_sql(db, "INSERT INTO message(ROWID, text, date, is_from_me, handle_id, associated_message_type, item_type) VALUES(?,?,?,1,0,0,0)",
                       (n, text, int((stores.at(when) - stores.APPLE) * 1e9)))
        stores.run_sql(db, "INSERT INTO chat_message_join VALUES(?,?,0)", (chat, n))

    def test_the_time_after_a_pause(self):
        c = self.make(PAUSE=3600)
        for n, when in enumerate(("23:10", "23:50"), 50):
            self.say(n, "2026-02-01 " + when, "late words")
        self.say(52, "2026-02-02 00:10", "past midnight")
        self.say(53, "2026-02-02 01:10", "an hour on")
        got = {r["when"]: r["text"].split("\n") for r in listed(c)}
        self.assertEqual(got["2026-02-01"], ["(Sunday 2026-02-01, from 11:10 PM)", "me: late words", "me: late words"])
        self.assertEqual(got["2026-02-02"], ["(Monday 2026-02-02, from 12:10 AM)", "me: past midnight", "(1:10 AM)", "me: an hour on"])
        self.assertEqual([r["id"] for r in listed(c)], [r["id"] for r in listed(self.make(PAUSE=0))])

    def test_the_time_during_a_talk(self):
        c = self.make(PAUSE=3600)
        for n in range(8):                                   # every twenty minutes, so never a silence of an hour
            self.say(80 + n, "2026-02-03 %02d:%02d" % (9 + n // 3, n % 3 * 20), "word %d" % n)
        for n in range(6):                                   # much in a short time, two in a minute
            self.say(90 + n, "2026-02-04 10:%02d" % (n // 2), "x" * 250)
        got = {r["when"]: r["text"].split("\n") for r in listed(c)}
        self.assertEqual([x for x in got["2026-02-03"] if x[0] == "("], ["(Tuesday 2026-02-03, from 9:00 AM)", "(10:00 AM)", "(11:00 AM)"])
        self.assertEqual([x[:11] for x in got["2026-02-04"]], ["(Wednesday ", *["me: xxxxxxx"] * 2, "(10:01 AM)", *["me: xxxxxxx"] * 2, "(10:02 AM)", *["me: xxxxxxx"] * 2])

    def test_two_threads_with_one_person_count_as_one_result(self):
        c = self.make(joined=lambda self, chat: "Pat Testley" if chat[1] == "Pat Testley" else "")
        self.say(60, "2026-01-05 09:00", "and from my number")
        day = [r for r in listed(c) if r["when"] == "2026-01-05"]
        self.assertEqual((len(day), len({r["group"] for r in day}), len({r["id"] for r in day})), (2, 1, 2))
        self.assertTrue(all("group" not in r for r in listed(c) if r["title"] == "Kiln club"))

    def test_days_that_stay_after_their_chat_is_gone(self):
        kept = {"OPTIONS": {**messages_connector.Messages.OPTIONS, "stay": True}, "KEEP": "stay", "PAUSE": 0}
        c = self.make(**kept)
        with mock.patch.object(time, "time", lambda: stores.at("2026-01-10 12:00")):
            ids, end = news(c, None, 2)
            self.assertEqual(ids, [r["id"] for r in listed(self.make())])
            self.assertEqual(news(c, end), ([], end))
            stores.run_sql(str(self.dir / "chat.db"), "DELETE FROM chat_message_join WHERE chat_id = 3")
            self.assertNotIn("full", c.changes(end))
            self.say(70, "2026-01-05 08:30", "a word that came late", 2)
            self.say(71, "2026-01-04 08:30", "a day that was empty")
            got = c.changes(end)["records"]
            self.assertEqual([(r["when"], r["text"].count("\n")) for r in got], [("2026-01-04", 0), ("2026-01-05", 1)])


if __name__ == "__main__":
    unittest.main()
