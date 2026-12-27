#!/usr/bin/env python3
"""Conversations with AI assistants as a connector: Claude, ChatGPT and Claude Code.

One record per conversation, or several for a long one. It holds what the person typed and what the assistant
answered. Hidden reasoning, tool calls and their results, system text and file contents are left out.

Claude and ChatGPT have no way to read old chats from outside. Both offer a download under Settings, which arrives by
mail after you ask for it. It is a snapshot: put each new one in the same folder, and the newest copy of a chat wins.
Claude Code writes its conversations on this computer as it goes and deletes them after 30 days unless you change
`cleanupPeriodDays`.

Options, at least one of the first two:
    exports       a folder with the downloads (zip files or unpacked), or a list of files and folders
    claude_code   true to read ~/.claude/projects, or the path of another such folder
    skip          leave out conversations with one of these words in the title, or in the project folder's name
    turn_chars    how much of one message to keep (8000): people paste whole files into a chat
    keep_expired  true to keep conversations in memory after their file is gone. One that you delete yourself then
                  stays in memory too
    start         leave out conversations that ended before this day, such as "2024-01-31"
    timezone      the zone that days are counted in, such as "Europe/Berlin"; default the computer's
"""
import json
import re
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path

if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.append(str(Path(__file__).resolve().parent))

from connector_common import PART, OptionError, Source, cut, part_id, run, tidy, tidy_lines, whole  # noqa: E402

NAMES = {"claude": "Claude", "chatgpt": "ChatGPT", "claude_code": "Claude Code"}


def seconds(v):
    """A time as these files write it: ISO text, or seconds or milliseconds since 1970."""
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return v / 1000 if v > 1e11 else float(v)
    try:
        d = datetime.fromisoformat(re.sub(r"(\.\d{1,6})\d*", r"\1", str(v).replace("Z", "+00:00")))
        return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).timestamp()
    except ValueError:
        try:                                                 # Python 3.9 wants three or six digits after the point
            return datetime.strptime(str(v)[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc).timestamp()
        except ValueError:
            return 0


def said(blocks):
    """The words among a message's blocks."""
    if isinstance(blocks, str):
        return blocks
    return "\n".join(b.get("text") or "" for b in blocks or [] if isinstance(b, dict) and b.get("type") == "text")


def from_claude(c):
    turns = []
    for m in c.get("chat_messages") or []:
        if m.get("sender") in ("human", "assistant"):
            turns.append(("me" if m["sender"] == "human" else "Claude", said(m.get("content")) or m.get("text") or "", seconds(m.get("created_at"))))
    return {"app": "claude", "id": c.get("uuid"), "title": c.get("name"), "made": seconds(c.get("created_at")),
            "changed": seconds(c.get("updated_at")), "turns": turns}


def from_chatgpt(c):
    """The branch of the conversation that was open last: an edited question leaves the old branch in the file."""
    nodes = {k: v for k, v in (c.get("mapping") or {}).items() if isinstance(v, dict)}
    at = c.get("current_node")
    if at not in nodes:
        parents = {n.get("parent") for n in nodes.values()}
        leaves = [k for k in nodes if k not in parents]
        at = max(leaves, key=lambda k: seconds((nodes[k].get("message") or {}).get("create_time") or 0), default=None)
    turns, seen = [], set()
    while at in nodes and at not in seen:
        seen.add(at)
        m = nodes[at].get("message") or {}
        role, body = (m.get("author") or {}).get("role"), m.get("content") or {}
        if (role in ("user", "assistant") and body.get("content_type") in ("text", "multimodal_text") and m.get("recipient") in (None, "all")
                and not (m.get("metadata") or {}).get("is_visually_hidden_from_conversation")):
            text = "\n".join(p if isinstance(p, str) else p.get("text") or "" for p in body.get("parts") or [] if isinstance(p, (str, dict)))
            text = re.sub("\ue200.*?\ue201", "", text, flags=re.S)       # marks that the app turns into links to sources
            turns.append(("me" if role == "user" else "ChatGPT", text, seconds(m.get("create_time") or 0)))
        at = nodes[at].get("parent")
    return {"app": "chatgpt", "id": c.get("conversation_id") or c.get("id"), "title": c.get("title"), "made": seconds(c.get("create_time")),
            "changed": seconds(c.get("update_time")), "turns": turns[::-1]}


def from_claude_code(path):
    """One session file. Its format is Claude Code's own and may change: a line that does not fit is passed over."""
    title, turns, folder = "", [], ""
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            try:
                o = json.loads(line)
            except ValueError:
                continue
            if not isinstance(o, dict):
                continue
            title = tidy(o.get("customTitle")) or title
            m = o.get("message")
            if o.get("type") not in ("user", "assistant") or not isinstance(m, dict) or any(
                    o.get(k) for k in ("isMeta", "isSidechain", "isCompactSummary", "isVisibleInTranscriptOnly")):
                continue
            folder = folder or tidy(o.get("cwd"))
            text = said(m.get("content"))
            if o["type"] == "user":                          # what the program itself put around or in place of the words
                text = re.sub(r"(?s)^\s*(<([a-z][\w-]*)\b[^>]*>.*?</\2>\s*)+", "", text)
                if re.match(r"\s*(<[a-z][\w-]*[ >]|\[Request interrupted)", text):
                    continue
            turns.append(("me" if o["type"] == "user" else "Claude", text, seconds(o.get("timestamp"))))
    times = [t[2] for t in turns if t[2]]
    return {"app": "claude_code", "id": path.stem, "title": title, "made": min(times, default=0), "changed": max(times, default=0),
            "turns": turns, "folder": folder}


class AIChats(Source):
    NAME, TITLE, TYPES = "ai-chats", "AI chats", ["conversation"]
    ABOUT = "What the person asked AI assistants and what they answered: Claude, ChatGPT and Claude Code."
    OPTIONS = {"exports": [], "claude_code": False, "skip": [], "turn_chars": 8000, "keep_expired": False}

    def setup(self):
        e = self.o["exports"]
        self.exports = [Path(p).expanduser() for p in ([e] if isinstance(e, str) and e else e or [])]
        if not self.exports and not self.o["claude_code"]:
            raise OptionError("give exports, claude_code, or both")
        if not isinstance(self.o["skip"], list) or not all(isinstance(w, str) and w.strip() for w in self.o["skip"]):
            raise OptionError("skip must be a list of words")
        whole(self.o["turn_chars"], "turn_chars", 1, PART)
        self.words, self.cache = [tidy(w).casefold() for w in self.o["skip"]], {}

    # -- reading

    def _downloads(self, trouble):
        """(file, name inside it) for every file of conversations in the downloads"""
        for p in self.exports:
            if not p.exists():
                raise FileNotFoundError("one of the exports is not there")
            for f in sorted(p.rglob("*")) if p.is_dir() else [p]:
                if re.fullmatch(r"conversations(-\d+)?\.json", f.name):
                    yield f, None
                elif f.suffix == ".zip" and f.is_file():
                    try:
                        with zipfile.ZipFile(f) as z:
                            inside = [n for n in z.namelist() if re.fullmatch(r"(.*/)?conversations(-\d+)?\.json", n)]
                    except (zipfile.BadZipFile, OSError):
                        trouble.append(f)
                        continue
                    for n in inside:
                        yield f, n

    def _read(self, f, inside):
        if inside:
            with zipfile.ZipFile(f) as z:
                got = json.loads(z.read(inside))
        else:
            got = json.loads(f.read_bytes())
        got = got.get("conversations", [got]) if isinstance(got, dict) else got
        return [from_chatgpt(c) if "mapping" in c else from_claude(c) for c in got if isinstance(c, dict) and ("mapping" in c or "chat_messages" in c)]

    def _sessions(self):
        if not self.o["claude_code"]:
            return []
        root = Path("~/.claude/projects" if self.o["claude_code"] is True else self.o["claude_code"]).expanduser()
        if not root.is_dir():
            raise FileNotFoundError("the Claude Code folder is not there")
        return sorted(p for p in root.glob("*/*.jsonl") if ".orphaned-" not in p.name)

    def _all(self, trouble):
        """(time the file was written, records) for every conversation. An unchanged file is not read twice."""
        cache, best = {}, {}
        for f, inside in [*self._downloads(trouble), *((p, "session") for p in self._sessions())]:
            try:
                st = f.stat()
                k = (str(f), inside, st.st_mtime_ns, st.st_size)
                if k in self.cache:
                    cache[k] = self.cache[k]
                else:
                    cache[k] = [r for r in map(self._records, [from_claude_code(f)] if inside == "session" else self._read(f, inside)) if r]
            except (OSError, ValueError, zipfile.BadZipFile):
                trouble.append(f)
                continue
            for changed, records in cache[k]:
                rid = records[0]["id"]
                if rid not in best or changed > best[rid][0]:
                    best[rid] = (changed, st.st_mtime_ns, records)
        self.cache = cache
        return [(at, records) for _changed, at, records in best.values()]

    # -- the records

    def _records(self, c):
        most = self.o["turn_chars"]
        turns = [(who, tidy_lines(text), at) for who, text, at in c["turns"] if tidy(text)]
        turns = [(who, text if len(text) <= most else text[:most] + " (and %d more characters)" % (len(text) - most), at) for who, text, at in turns]
        if not c["id"] or not any(who == "me" for who, _t, _a in turns):
            return None
        first = next(t for who, t, _a in turns if who == "me")
        title = tidy(c["title"]) or tidy(first)[:80]
        place = "%s %s" % (title, c.get("folder") or "")
        if any(w in place.casefold() for w in self.words) or (c["changed"] and self.early(c["changed"])):
            return None
        lines, starts = [], []
        for who, text, at in turns:
            for i, line in enumerate(text.split("\n")):
                lines.append("%s: %s" % (who, line) if not i else line)
                starts.append(at)
        rid, out, pieces = "%s:%s" % (c["app"], c["id"]), [], cut(lines)
        for i, (n, text) in enumerate(pieces):               # a part is dated by its own first message
            r = {"id": part_id(rid, i), "type": "conversation", "title": title, "text": text,
                 "when": self.day(starts[n] or c["made"]) if starts[n] or c["made"] else None,
                 "updated": self.stamp(c["changed"]) if c["changed"] else None, "source_ref": NAMES[c["app"]],
                 "link": "https://claude.ai/chat/%s" % c["id"] if c["app"] == "claude" else
                         "https://chatgpt.com/c/%s" % c["id"] if c["app"] == "chatgpt" else None,
                 "group": rid if len(pieces) > 1 else None}
            out.append({k: v for k, v in r.items() if v})
        return c["changed"], out

    def walk(self, after, trouble):
        rows = []
        for at, records in self._all(trouble):
            for r in records:                                # by when the file came: an old chat can arrive in a new download
                rows.append(("%020d %s" % (at, r["id"]) if self.o["keep_expired"] else r["id"], r))
        for row in sorted(rows, key=lambda x: x[0]):
            if not after or row[0] > after:
                yield row


def connector(options):
    return AIChats(options)


if __name__ == "__main__":
    sys.exit(run(connector, __doc__.splitlines()[0]))
