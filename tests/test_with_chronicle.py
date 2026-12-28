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

import stores
from base import listed

CHRONICLE = os.environ.get("CHRONICLE", "")
if CHRONICLE:
    sys.path.insert(0, CHRONICLE)

FILES = {n: str(stores.CONNECTORS / (n + "_connector.py")) for n in stores.names()}


class Meaning:
    """A stand-in for an embedding model: words belong to a few themes, so "crockery" is close to "bowls". A connector's
    own store can add themes (THEMES in tests/stores/<name>.py). Only the themes of the connectors that are in the
    memory count: two stores can use one word for different things."""
    THEMES = (("glaze", "bowl", "kiln", "clay", "crockery", "ceramics", "oven"), ("bees", "honey", "insect"), ("book", "library", "reading"), ("yacht",))

    def __init__(self, names):
        self.themes = [*self.THEMES, *(theme for n in names for theme in getattr(stores.of(n), "THEMES", ()))]

    def model_tag(self):
        return "made-up"

    def embed(self, text):
        words = re.findall(r"\w+", text.lower())
        v = [float(sum(any(t in w for t in theme) for w in words)) for theme in self.themes] + [0.3]
        n = sum(x * x for x in v) ** 0.5
        return [x / n for x in v]

    embed_query = embed_document = embed

    def embed_batch(self, texts, chunk=16):
        return [self.embed(t) for t in texts]


def remember(test, home, options):
    """A memory server with these connectors in it, {name: options}, not refreshed yet."""
    from chronicle_server.memory import Memory
    from chronicle_server.settings import Settings
    home.mkdir(parents=True, exist_ok=True)
    (home / "config.json").write_text(json.dumps({"engine": {"embeddings": {"model": "hashing"}}, "sources": [
        {"name": n, "connector": FILES[n], "options": o} for n, o in options.items()]}), encoding="utf-8")
    m = Memory(Settings.load(home))
    test.addCleanup(m.close)
    m.core.embedder = m.core.reducer.embedder = m.recall.embedder = Meaning(sorted(options))
    return m


def load(name, options):
    from engine.connectors import load
    return load(FILES[name], options)


@unittest.skipUnless(CHRONICLE, "CHRONICLE does not name a checkout of Chronicle")
class TestWithChronicle(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.options = {n: {**o, "timezone": "UTC"} for n, o in stores.everything(self.dir / "stores").items()}

    def test_each_connector_conforms(self):
        from engine.conformance import check
        for name, options in self.options.items():
            c = load(name, options)
            for more in ({}, {"start": "2026-01-03"}, *([{c.KEEP: True}] if c.KEEP in c.o else [])):
                self.assertEqual(check(lambda o, n=name: load(n, o), {**options, **more}), [], (name, more))

    def memory(self, **changed):
        """The memory server with every connector in it."""
        return remember(self, self.dir / "home", {n: {**o, **changed.get(n, {})} for n, o in self.options.items()})

    def test_a_source_that_keeps_can_stop_keeping(self):
        keeps = {n: load(n, o).KEEP for n, o in self.options.items() if load(n, o).KEEP in load(n, o).o}
        for turn, keep in enumerate((True, True, False, False)):
            m = self.memory(**{n: {option: keep} for n, option in keeps.items()})
            rep = m.refresh()
            self.assertEqual(rep["problems"], [], (turn, keep))
            for n in keeps:
                self.assertEqual((rep["sources"][n]["records"], rep["sources"][n]["new"]), (self.count(n), 0 if turn else self.count(n)), (n, turn))
            m.close()

    def count(self, name, **more):
        return len(listed(load(name, {**self.options[name], **more})))

    def found(self, m, query, n=20):
        return m.recall.search(query, n, list(self.options), [])["results"]

    def test_from_a_refresh_to_a_search(self):
        m = self.memory()
        rep = m.refresh()
        self.assertEqual(rep["problems"], [])
        self.assertEqual({n: s["records"] for n, s in rep["sources"].items()},
                         {n: self.count(n) for n in self.options})
        self.assertTrue(all(s["records"] for s in rep["sources"].values()))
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
            stores.run_sql(Path(self.options["mail"]["folder"]) / "MailData" / "Envelope Index", "DELETE FROM %s WHERE %s" % (table, where))
        stores.run_sql(self.options["calls"]["db"], "DELETE FROM ZCALLRECORD WHERE Z_PK = 2")
        rep = m.refresh()["sources"]
        self.assertEqual((rep["mail"]["gone"], rep["calls"]["gone"]), (1, 0))        # the old call stays
        self.assertNotIn("kiln on Sunday", json.dumps(self.found(m, "Shall we fire the kiln on Sunday", 50)))

        skip = {"skip": ["Pat Testley"]}
        rep = self.memory(calls={"keep_expired": True, **skip}, messages=skip).refresh()
        self.assertEqual(rep["problems"], [])
        for name in ("messages", "calls"):
            self.assertEqual(rep["sources"][name]["records"], self.count(name, **skip), name)
            self.assertLess(self.count(name, **skip), self.count(name))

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
