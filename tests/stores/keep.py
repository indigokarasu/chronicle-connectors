"""A made-up Takeout download of Keep, and a local copy."""
import json
from pathlib import Path

from stores import at, make, run_sql

THEMES = (("wifi", "network", "router"), ("packing", "tent", "camping"), ("heron", "wading", "bird"))
MORE = {"links": "TEXT", "pictures": "INTEGER", "picture_text": "TEXT", "edited_at": "TEXT"}         # columns a copy may have


def takeout(folder):
    folder = Path(folder) / "Takeout" / "Keep"
    folder.mkdir(parents=True, exist_ok=True)
    usec = lambda t: int(at(t) * 1e6)  # noqa: E731
    notes = {
        "Glaze": {"title": "Glaze", "textContent": "Ash glaze needs cone 10\r\n\r\n\r\n\r\nAsk Pat", "labels": [{"name": "Pottery"}],
                  "createdTimestampUsec": usec("2025-05-01 09:00"), "userEditedTimestampUsec": usec("2026-01-02 09:00"), "isTrashed": False, "isArchived": False},
        "List": {"title": "", "listContent": [{"text": "clay", "isChecked": True}, {"text": "sponge", "isChecked": False}],
                 "createdTimestampUsec": usec("2025-06-01 09:00"), "userEditedTimestampUsec": usec("2025-06-02 09:00"), "isTrashed": False, "isArchived": True},
        "Diary": {"title": "Diary", "textContent": "nobody may read this", "labels": [{"name": "Private"}], "createdTimestampUsec": usec("2025-07-01 09:00"),
                  "userEditedTimestampUsec": usec("2026-01-09 09:00"), "isTrashed": False, "isArchived": False},
        "Old": {"title": "Old", "textContent": "thrown away", "createdTimestampUsec": usec("2025-08-01 09:00"),
                "userEditedTimestampUsec": usec("2025-08-01 09:00"), "isTrashed": True, "isArchived": False},
        "Photo": {"title": "", "textContent": "", "attachments": [{"filePath": "a.jpg", "mimetype": "image/jpeg"}], "createdTimestampUsec": usec("2025-09-01 09:00"),
                  "userEditedTimestampUsec": usec("2025-09-01 09:00"), "isTrashed": False, "isArchived": False}}
    for name, n in notes.items():
        (folder / (name + ".json")).write_text(json.dumps(n), encoding="utf-8")
    (folder / "Labels.txt").write_text("Pottery\nPrivate\n")
    return str(folder.parent)


def copy(path):
    return make(path, "CREATE TABLE notes(note_id TEXT, title TEXT, content TEXT, labels TEXT, created_at TEXT, updated_at TEXT, web_link TEXT, archived INTEGER);",
                [("INSERT INTO notes VALUES(?,?,?,?,?,?,?,?)", [
                    ("n1", "Glaze", "Ash glaze needs cone 10", "Pottery", "2025-05-01T09:00:00Z", "2026-01-02T09:00:00Z", "https://keep.example.com/n1", 0),
                    ("n2", "Diary", "nobody may read this", "Private, Home", "2025-07-01T09:00:00Z", "2026-01-09T09:00:00Z", None, 0)])])


def options(folder, book):
    return {"folder": takeout(folder)}


def full_copy(path, notes=()):
    """The same copy with the columns that a sync tool may add, and more notes: dicts with the names of the columns."""
    copy(path)
    for name, kind in MORE.items():
        run_sql(path, "ALTER TABLE notes ADD COLUMN %s %s" % (name, kind))
    for n in notes:
        n = {"title": "", "content": "", "labels": "", "created_at": "2025-03-04T09:00:00Z", "updated_at": "2025-03-04T09:00:00Z", "archived": 0, **n}
        n["links"] = json.dumps(n["links"]) if "links" in n else None
        run_sql(path, "INSERT INTO notes(%s) VALUES(%s)" % (", ".join(n), ", ".join("?" * len(n))), list(n.values()))
    return path


def questions(folder, book):
    """Notes whose words are in a picture, on the page behind a link, or in a list, among others about the same things."""
    Path(folder).mkdir(parents=True, exist_ok=True)
    return {"db": full_copy(str(Path(folder) / "keep.db"), [
        {"note_id": "wifi-card", "pictures": 1, "picture_text": "Fernlodge Cabins\nGuest wifi network: Fernlodge-Guest"},
        {"note_id": "wifi-idea", "title": "Router", "content": "Move the wifi router off the floor"},
        {"note_id": "shelf", "title": "Kiln shelf", "pictures": 1, "picture_text": ""},
        {"note_id": "packing", "title": "Packing list", "content": "[x] sleeping bags\n[ ] tent pegs\n[x] stove\n[ ] rain jacket"},
        {"note_id": "packing-old", "title": "Packing list", "content": "[x] tent pegs\n[x] rain jacket\n[x] lantern",
         "created_at": "2024-03-04T09:00:00Z", "updated_at": "2024-03-04T09:00:00Z"},
        {"note_id": "herons", "content": "https://example.com/a/8841",
         "links": [{"url": "https://example.com/a/8841", "title": "Where herons nest in spring", "description": "Marsh walks for early risers."}]},
        {"note_id": "other-link", "content": "https://example.com/a/8842",
         "links": [{"url": "https://example.com/a/8842", "title": "Sourdough for beginners", "description": "Flour, water, salt."}]},
        # changed by a person in 2026, relabelled later: the day in edited_at counts
        {"note_id": "soup-new", "title": "Leek soup", "content": "More nutmeg next time", "edited_at": "2026-02-10T18:00:00Z", "updated_at": "2026-03-01T09:00:00Z"},
        {"note_id": "soup-old", "title": "Leek soup", "content": "Less salt next time", "edited_at": "2024-02-10T18:00:00Z", "updated_at": "2026-03-02T09:00:00Z",
         "created_at": "2024-02-10T18:00:00Z"}])}
