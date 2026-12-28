"""What the tests of every connector share."""
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "connectors")]

import connector_common as common  # noqa: E402,F401
import stores  # noqa: E402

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
