"""The connectors inside Chronicle: its own check of a connector, and its memory server from a refresh to a search.

Needs a checkout of https://github.com/indigokarasu/chronicle-agent-context-and-memory, 5.13 or newer, in the folder that
CHRONICLE names. Without it these tests are skipped.
"""
import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
CHRONICLE = os.environ.get("CHRONICLE", "")
if CHRONICLE:
    sys.path.insert(0, CHRONICLE)

import stores  # noqa: E402

KEEPS = ("calls", "ai_chats")                  # the stores that throw old things away by themselves
FILES = {n: str(HERE.parent / "connectors" / (n + "_connector.py")) for n in ("messages", "whatsapp", "calls", "voicemails", "mail", "keep", "ai_chats")}


class Meaning:
    """A stand-in for an embedding model: words belong to a few themes, so "crockery" is close to "bowls"."""
    THEMES = (("glaze", "bowl", "kiln", "clay", "crockery", "ceramics", "oven"), ("bees", "honey", "insect"), ("book", "library", "reading"), ("yacht",))

    def model_tag(self):
        return "made-up"

    def embed(self, text):
        words = re.findall(r"\w+", text.lower())
        v = [float(sum(any(t in w for t in theme) for w in words)) for theme in self.THEMES] + [0.3]
        n = sum(x * x for x in v) ** 0.5
        return [x / n for x in v]

    embed_query = embed_document = embed

    def embed_batch(self, texts, chunk=16):
        return [self.embed(t) for t in texts]


@unittest.skipUnless(CHRONICLE, "CHRONICLE does not name a checkout of Chronicle")
class TestWithChronicle(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.options = {n: {**o, "timezone": "UTC"} for n, o in stores.everything(self.dir / "stores").items()}

    def test_each_connector_conforms(self):
        from engine.conformance import check
        from engine.connectors import load
        for name, options in self.options.items():
            for more in ({}, {"start": "2026-01-03"}, *([{"keep_expired": True}] if name in KEEPS else [])):
                self.assertEqual(check(lambda o, f=FILES[name]: load(f, o), {**options, **more}), [], (name, more))

    def memory(self, **changed):
        """The memory server with every connector in it, refreshed."""
        from chronicle_server.memory import Memory
        from chronicle_server.settings import Settings
        home = self.dir / "home"
        home.mkdir(exist_ok=True)
        (home / "config.json").write_text(json.dumps({"engine": {"embeddings": {"model": "hashing"}}, "sources": [
            {"name": n, "connector": FILES[n], "options": {**o, **changed.get(n, {})}} for n, o in self.options.items()]}), encoding="utf-8")
        m = Memory(Settings.load(home))
        self.addCleanup(m.close)
        m.core.embedder = m.core.reducer.embedder = m.recall.embedder = Meaning()
        return m

    def found(self, m, query, n=20):
        return m.recall.search(query, n, list(self.options), [])["results"]

    def test_from_a_refresh_to_a_search(self):
        m = self.memory()
        rep = m.refresh()
        self.assertEqual(rep["problems"], [])
        self.assertEqual({n: s["records"] for n, s in rep["sources"].items()},
                         {"messages": 5, "whatsapp": 4, "calls": 5, "voicemails": 3, "mail": 5, "keep": 4, "ai_chats": 3})
        self.assertEqual(rep["vectors"]["waiting"], 0)

        # by meaning: none of these words is in any record
        for query, about in (("crockery ceramics", "glaze|kiln|clay|bowl"), ("insect", "bees|honey")):
            best = self.found(m, query, 3)
            self.assertEqual([bool(re.search(about, (r["title"] + r["text"]).lower())) for r in best[:2]], [True, True], query)

        # a code in a chat does not come out, and what the connectors leave out is nowhere
        everything = json.dumps([self.found(m, q, 50) for q in ("Door code Exampleton", "yacht", "private diary", "glaze", "pottery fair")])
        self.assertIn("Exampleton", everything)
        for secret in ("4821", "won a yacht", "PASSWORD", "a private thought"):
            self.assertNotIn(secret, everything)

        # nothing changed: nothing is written and nothing embedded
        again = m.refresh()
        self.assertEqual(again["vectors"]["embedded"], 0)
        self.assertEqual({(s["new"], s["changed"], s["gone"]) for s in again["sources"].values()}, {(0, 0, 0)})

    def test_what_is_deleted_or_left_out_later_goes_from_the_index(self):
        m = self.memory(calls={"keep_expired": True})
        m.refresh()
        self.assertIn("kiln on Sunday", json.dumps(self.found(m, "Shall we fire the kiln on Sunday", 50)))
        for table, where in (("messages", "ROWID = 11"),):
            stores.run_sql(self.dir / "stores/mail/MailData/Envelope Index", "DELETE FROM %s WHERE %s" % (table, where))
        stores.run_sql(self.options["calls"]["db"], "DELETE FROM ZCALLRECORD WHERE Z_PK = 2")
        rep = m.refresh()["sources"]
        self.assertEqual((rep["mail"]["gone"], rep["calls"]["gone"]), (1, 0))        # the old call stays
        self.assertNotIn("kiln on Sunday", json.dumps(self.found(m, "Shall we fire the kiln on Sunday", 50)))

        rep = self.memory(calls={"keep_expired": True, "skip": ["Pat Testley"]}, messages={"skip": ["Pat Testley"]}).refresh()
        self.assertEqual(rep["problems"], [])
        self.assertEqual((rep["sources"]["messages"]["records"], rep["sources"]["calls"]["records"]), (1, 1))

    def test_a_store_that_is_gone_leaves_its_records_alone(self):
        m = self.memory()
        m.refresh()
        db = Path(self.options["voicemails"]["db"])
        db.rename(self.dir / "elsewhere")
        rep = m.refresh()
        self.assertEqual(len(rep["problems"]), 1)
        self.assertIn("voicemails was left as it was", rep["problems"][0])
        self.assertTrue(any(r["source"] == "voicemails" for r in self.found(m, "heather honey")))


if __name__ == "__main__":
    unittest.main()
