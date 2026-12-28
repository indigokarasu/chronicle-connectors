"""The keep connector: what it returns and what it leaves out."""
import json
import unittest
import zipfile
from pathlib import Path

import stores
from base import UTC, Base, listed
from stores import keep

import keep_connector


class TestKeep(Base):
    def make(self, **o):
        if not (self.dir / "takeout").exists():
            keep.takeout(self.dir / "takeout")
        return keep_connector.connector({"folder": str(self.dir / "takeout"), **UTC, **o})

    def test_notes_and_lists(self):
        got = {r.get("title"): r for r in listed(self.make())}
        self.assertEqual(got["Glaze"]["text"], "labels: Pottery\nAsh glaze needs cone 10\n\nAsk Pat\n"
                         "(written Thursday 2025-05-01, last changed Friday 2026-01-02)")
        self.assertEqual((got["Glaze"]["when"], got["Glaze"]["updated"]), ("2026-01-02", "2026-01-02T09:00:00Z"))
        self.assertEqual(got[None]["text"], "still open: sponge\ndone: clay\n(written Sunday 2025-06-01, last changed Monday 2025-06-02)")
        self.assertIn("(a picture without words)", got)
        self.assertNotIn("Old", got)

    def test_left_out(self):
        self.assertNotIn("Diary", {r.get("title") for r in listed(self.make(skip_labels=["private"]))})
        self.assertNotIn(None, {r.get("title") for r in listed(self.make(skip_archived=True))})
        self.assertEqual(self.make(skip_labels=["Privat"]).health()["detail"], "1 of the names under skip_labels match no label")

    def test_a_zip_and_a_copy(self):
        folder = keep.takeout(self.dir / "takeout")
        with zipfile.ZipFile(self.dir / "t.zip", "w") as z:
            for p in Path(folder).rglob("*"):
                z.write(p, p.relative_to(folder))
        self.assertEqual(listed(self.make(folder=str(self.dir / "t.zip"))), listed(self.make()))
        c = keep_connector.connector({"db": keep.copy(self.dir / "keep.db"), "skip_labels": ["Private"], **UTC})
        self.assertEqual(listed(c), [{"id": "n1", "type": "note", "title": "Glaze", "text": "labels: Pottery\nAsh glaze needs cone 10\n"
                                      "(written Thursday 2025-05-01, last changed Friday 2026-01-02)", "when": "2026-01-02",
                                      "updated": "2026-01-02T09:00:00Z", "link": "https://keep.example.com/n1"}])
        for bad in ({}, {"db": "a", "folder": "b"}):
            with self.assertRaises(ValueError):
                keep_connector.connector(bad)

    def test_many_notes_changed_on_one_day_keep_the_day_they_were_made(self):
        db = keep.copy(self.dir / "keep.db")
        for i in range(120):
            stores.run_sql(db, "INSERT INTO notes VALUES(?,?,?,'','2024-03-04T09:00:00Z','2026-02-02T09:00:00Z',NULL,0)", ("b%d" % i, "Note %d" % i, "text"))
        got = keep_connector.connector({"db": db, **UTC}).get("b7")
        self.assertEqual((got["when"], got["text"]), ("2024-03-04", "text\n(written Monday 2024-03-04)"))

    def full(self, *notes, **o):
        """{id: record} of a copy with all columns"""
        self.db = self.dir / "full.db"
        self.db.unlink(missing_ok=True)
        return {r["id"]: r for r in listed(keep_connector.connector({"db": keep.full_copy(self.db, notes), **UTC, **o}))}

    def body(self, *notes):
        """title and text of the last note, without the line with its days"""
        r = self.full(*({"note_id": "x", **n} for n in notes))["x"]
        lines = r["text"].split("\n")
        self.assertEqual(lines[-1], "(written Tuesday 2025-03-04)")
        return r.get("title"), "\n".join(lines[:-1])

    def test_words_in_a_picture(self):
        self.assertEqual(self.body({"pictures": 1, "picture_text": "Guest wifi\r\nFernlodge"}), (None, "in the picture: Guest wifi Fernlodge"))
        self.assertEqual(self.body({"content": "Two cards", "picture_text": "one\n\ntwo\nlines"}), (None, "Two cards\nin the picture: one\nin the picture: two lines"))
        self.assertEqual(self.body({"pictures": 1, "picture_text": None}), ("(a picture without words)", ""))
        self.assertEqual(self.body({"title": "Shelf", "pictures": 2, "picture_text": ""}), ("Shelf", "(a picture without words)"))
        self.assertEqual(self.body({"title": "Shelf", "pictures": 0}), ("Shelf", ""))
        self.assertEqual(self.body({"content": "Mine", "pictures": 1}), (None, "Mine"))
        self.assertEqual(set(self.full({"note_id": "x", "pictures": 0, "picture_text": ""})), {"n1", "n2"})     # nothing in it at all

    def test_links(self):
        url, page = "https://example.com/a/1", {"title": "Where herons nest", "description": "Marsh walks."}
        self.assertEqual(self.body({"content": url, "links": [{"url": url + "/", **page}]}), ("Where herons nest", url + "\nlink: Marsh walks."))
        self.assertEqual(self.body({"links": [{"url": url, **page}]}), ("Where herons nest", "link: Marsh walks. " + url))
        self.assertEqual(self.body({"content": "For Kim " + url, "links": [{"url": url, **page}]}), (None, "For Kim %s\nlink: Where herons nest. Marsh walks." % url))
        self.assertEqual(self.body({"title": "Birds", "content": url, "links": [{"url": url, **page}]}), ("Birds", url + "\nlink: Where herons nest. Marsh walks."))
        two = [{"url": url, "title": "One"}, {"url": url + "2", "title": "Two", "description": "Two and more"}]
        self.assertEqual(self.body({"content": url, "links": two}), (None, "%s\nlink: One.\nlink: Two and more. %s2" % (url, url)))
        self.assertEqual(self.body({"content": url, "links": [{"url": url, "title": url, "description": None}]}), (None, url))
        self.assertEqual(len(self.body({"content": url, "links": [{"url": url, "description": "long " * 200}]})[1]), len(url) + 1 + len("link: ") + 300)
        self.assertEqual(self.body({"content": "a"}, {"content": "b", "links": "no list"})[1], "b")

    def test_a_link_in_a_download(self):
        folder = Path(keep.takeout(self.dir / "takeout")) / "Keep"
        (folder / "Link.json").write_text(json.dumps({"title": "", "textContent": "https://example.com/a/1", "createdTimestampUsec": 1, "userEditedTimestampUsec": 1767344400000000,
                                                      "annotations": [{"source": "WEBLINK", "url": "https://example.com/a/1", "title": "Where herons nest", "description": ""}]}))
        self.assertIn("Where herons nest", {r.get("title") for r in listed(self.make())})

    def test_lists_say_what_is_open_and_what_is_done(self):
        self.assertEqual(self.body({"content": "[x] stove\n[ ] tent pegs\n[ ] \n[x] bags\n[ ] jacket"})[1], "still open: tent pegs; jacket\ndone: stove; bags")
        self.assertEqual(self.body({"content": "For May:\n- [ ] pegs\nthe long ones\n- [X] stove\n\nAsk Kim [x] times"})[1],
                         "For May:\nstill open: pegs the long ones\ndone: stove\n\nAsk Kim [x] times")
        many = self.body({"content": "\n".join("[ ] item number %d" % i for i in range(100))})[1].split("\n")
        self.assertTrue(len(many) > 3 and all(x.startswith("still open: item") and len(x) < 330 for x in many), many)
        self.assertEqual(sum(x.count("item number") for x in many), 100)

    def test_the_day_a_person_changed_it(self):
        many = [{"note_id": "b%d" % i, "content": "text", "updated_at": "2026-02-02T09:00:00Z", "edited_at": "2025-0%d-05T09:00:00Z" % (i % 6 + 4)} for i in range(120)]
        got = self.full(*many)["b0"]
        self.assertEqual((got["when"], got["updated"], got["text"]),
                         ("2025-04-05", "2025-04-05T09:00:00Z", "text\n(written Tuesday 2025-03-04, last changed Saturday 2025-04-05)"))
        self.assertNotIn("b0", self.full(*many, start="2025-05-01"))

    def test_the_copy_of_before_gives_the_same_ids(self):
        old = [r["id"] for r in listed(keep_connector.connector({"db": keep.copy(self.dir / "keep.db"), **UTC}))]
        self.assertEqual(sorted(self.full()), old)

    def test_what_it_tells_chronicle(self):
        c = self.make(skip_labels=["Private"])
        self.assertEqual(c.describe()["suggest"], {"by_date": True})
        self.assertEqual(c.health()["coverage"], {"from": "2025-05-01", "without_text": 1, "left_out": 1})
        self.full({"note_id": "x", "pictures": 1}, {"note_id": "y", "links": [{"url": "https://example.com/a"}]}, {"note_id": "z", "picture_text": "words"})
        self.assertEqual(keep_connector.connector({"db": str(self.db), **UTC}).health()["coverage"], {"from": "2025-03-04", "without_text": 1})



if __name__ == "__main__":
    unittest.main()
