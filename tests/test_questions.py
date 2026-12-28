"""Questions with a known answer, asked of Chronicle's memory server: the right record has to come first.

Each connector brings its own in tests/questions/<name>.json, a list of

    {"ask": "what time did Pat say to meet", "first": "2026-01-02:0123456789abcdef"}

    first   the id of the record that must be the first result
    shows   optional: words that must stand in the passage shown for it
    needs   optional: "suggest" for a question that comes out right only with a Chronicle that reads what a connector
            suggests. With an older one it is passed over

They are asked of the store that `questions(folder, book)` in tests/stores/<name>.py builds, or else `options`, with days
counted in UTC. People and things in them are made up, like everything here. The model is a stand-in too: words count as
written, and a word of the same theme counts as near (THEMES in tests/stores/<name>.py). So these tests show what the text,
the title and the group of a record do for a search, not how good a real model is.

Needs CHRONICLE, like test_with_chronicle.py.
"""
import json
import tempfile
import unittest
from pathlib import Path

import stores
import test_with_chronicle as chronicle
from base import listed

QUESTIONS = Path(__file__).resolve().parent / "questions"


def knows(word):
    """Whether this Chronicle reads such a key from a connector."""
    return '"%s"' % word in Path(chronicle.CHRONICLE, "engine", "connectors.py").read_text(encoding="utf-8")


def ask(test, name, questions, folder):
    """What is wrong with the answers, as sentences."""
    module, book = stores.of(name), stores.contacts(folder / "contacts")
    options = {**getattr(module, "questions", module.options)(folder / name, book), "timezone": "UTC"}
    ids, bad = {r["id"] for r in listed(chronicle.load(name, options), 50)}, []
    m = chronicle.remember(test, folder / "home", {name: options})
    problems = m.refresh()["problems"]
    if problems:
        return problems
    for q in questions:
        extra = set(q) - {"ask", "first", "shows", "needs"}
        if extra or q["first"] not in ids:
            bad.append("%r: %s" % (q["ask"], "unknown key " + ", ".join(sorted(extra)) if extra else "no record has the id %s" % q["first"]))
            continue
        if q.get("needs") and not knows(q["needs"]):
            continue
        got = m.recall.search(q["ask"], 5, [name], [])["results"]
        if not got or got[0]["id"] != q["first"]:
            bad.append("%r: first came %s" % (q["ask"], "%s (%s)" % (got[0]["id"], got[0].get("title")) if got else "nothing"))
        elif q.get("shows", "") not in got[0]["text"]:
            bad.append("%r: the passage does not show %r: %s" % (q["ask"], q["shows"], got[0]["text"]))
    return bad


@unittest.skipUnless(chronicle.CHRONICLE, "CHRONICLE does not name a checkout of Chronicle")
class TestQuestions(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def test_the_right_record_comes_first(self):
        files = sorted(QUESTIONS.glob("*.json"))
        self.assertLessEqual({f.stem for f in files}, set(stores.names()))
        for f in files:
            with self.subTest(connector=f.stem):
                questions = json.loads(f.read_text(encoding="utf-8"))
                self.assertTrue(questions)
                self.assertEqual(ask(self, f.stem, questions, self.dir / f.stem), [])

    def test_a_wrong_answer_is_noticed(self):
        good = {"ask": "was there a message about heather honey", "shows": "heather honey"}
        name, folder = "voicemails", self.dir / "x"
        options = stores.of(name).options(self.dir / "y" / name, stores.contacts(self.dir / "y" / "contacts"))
        by_text = {("honey" in r["text"]): r["id"] for r in listed(chronicle.load(name, options))}
        right, wrong = by_text[True], by_text[False]
        bad = ask(self, name, [{**good, "first": right}, {**good, "first": wrong}, {**good, "first": right, "shows": "a yacht"},
                               {**good, "first": "no-such-id"}, {**good, "first": right, "need": "x"},
                               {**good, "first": wrong, "needs": "a key that no Chronicle knows"}], folder)
        self.assertEqual([b.split(": ")[1].split(" ")[0:2] for b in bad], [["first", "came"], ["the", "passage"], ["no", "record"], ["unknown", "key"]], bad)


if __name__ == "__main__":
    unittest.main()
