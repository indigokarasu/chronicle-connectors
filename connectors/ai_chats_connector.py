#!/usr/bin/env python3
"""Conversations with AI assistants as a connector: Claude, ChatGPT and Claude Code.

One record per conversation, or several for a long one. It holds what the person typed and what the assistant
answered. Hidden reasoning, tool calls and their results, system text and file contents are left out.

Programs use Claude Code too: a script, a scheduled task or another agent sends the prompt, and nobody typed a word. Such
a session is in here as well, but its title begins with "Started by a program", what was sent is not written down as the
person's words, and Chronicle ranks it a little lower. One prompt typed by a person makes the session that person's.

Claude and ChatGPT have no way to read old chats from outside. Both offer a download under Settings, which arrives by
mail after you ask for it. It is a snapshot: put each new one in the same folder, and the newest copy of a chat wins.
Claude Code writes its conversations on this computer as it goes and deletes them after 30 days unless you change
`cleanupPeriodDays`. It keeps those from the Claude desktop app until you set `desktopSessionCleanupPeriodDays`.

Options, at least one of the first two:
    exports       a folder with the downloads (zip files or unpacked), or a list of files and folders
    claude_code   true to read ~/.claude/projects, or the path of another such folder
    skip          leave out conversations with one of these words in the title, or in the project folder's name
    skip_automatic  true to leave out the Claude Code sessions in which no person typed anything
    turn_chars    how much of one message to keep (8000): people paste whole files into a chat
    keep_expired  true to keep conversations in memory after their file is gone. One that you delete yourself then
                  stays in memory too. Changing another option later makes the source start over, without what is gone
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

from connector_common import DAYS, PART, Files, OptionError, Source, cut, part_id, run, tidy, tidy_lines, whole  # noqa: E402

NAMES = {"claude": "Claude", "chatgpt": "ChatGPT", "claude_code": "Claude Code"}
PROGRAM, AUTOMATIC = "a program", "Started by a program"
# Where Claude Code says a prompt came from. Any other word, such as "sdk", "peer" or "task-notification", is a program.
PERSON = ("", "human", "channel", "unclassified")
# The lines of a session file worth taking apart. Most of a file is something else, and it can have hundreds of megabytes.
USEFUL = re.compile(r'"type":\s*"(?:user|assistant|custom-title|ai-title|queued_command)"')
CUT, WAS_CUT = " (and %d more characters)", re.compile(r"(?m) \(and \d+ more characters\)$")
EDITION = "2"                    # of the titles and texts. After a new one, every conversation still there is listed once more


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


def whence(o, m):
    """Where a prompt came from, "" when Claude Code does not say. Older versions never do, and then it counts as typed.

    `promptSource` does not tell: the desktop app writes "sdk" there for what a person types too."""
    origin = m.get("origin")
    return str((origin.get("kind") if isinstance(origin, dict) else "") or o.get("turnOrigin") or "")


def typed(text):
    """A prompt without what the program itself put around or in place of the words."""
    if re.match(r"\s*<command-(name|message)>", text):       # /name, and what was typed after it
        asked = {k: v.strip() for k, v in re.findall(r"(?s)<command-(name|args)>(.*?)</command-\1>", text)}
        return "%s %s" % (asked.get("name", ""), asked["args"]) if asked.get("args") else ""
    text = re.sub(r"(?s)^\s*(<([a-z][\w-]*)\b[^>]*>.*?</\2>\s*)+", "", text)
    return "" if re.match(r"\s*(<[a-z][\w-]*[ >]|\[Request interrupted)", text) else text


def from_claude_code(path):
    """One session file. Its format is Claude Code's own and may change: a line that does not fit is passed over."""
    title, named, turns, folder, person, program, waited = "", "", [], "", False, False, set()
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            if not USEFUL.search(line):
                continue
            try:
                o = json.loads(line)
            except ValueError:
                continue
            if not isinstance(o, dict):
                continue
            title, named = tidy(o.get("customTitle")) or title, tidy(o.get("aiTitle")) or named
            kind, m = o.get("type"), o.get("message")
            late = kind == "attachment"                      # typed while Claude was busy: it is only here, not among the prompts
            if late:
                m = o.get("attachment")
            if kind not in ("user", "assistant", "attachment") or not isinstance(m, dict) or m.get("isMeta") or any(
                    o.get(k) for k in ("isMeta", "isSidechain", "isCompactSummary", "isVisibleInTranscriptOnly")):
                continue
            if late and (m.get("type") != "queued_command" or m.get("commandMode") not in (None, "prompt")):
                continue
            folder = folder or tidy(o.get("cwd"))
            text, who = said(m.get("prompt" if late else "content")), "Claude"
            if kind != "assistant":
                if not tidy(text):                           # the result of a tool
                    continue
                origin, text = whence(o, m if late else o), typed(text)
                who = "me" if origin in PERSON else PROGRAM
                program = program or who == PROGRAM
                person = person or who == "me" and bool(origin or tidy(text))
            if late:
                waited.add(len(turns))
            turns.append((who, text, seconds(o.get("timestamp"))))
    prompts = {tidy(text) for i, (who, text, _at) in enumerate(turns) if who != "Claude" and i not in waited}
    turns = [t for i, t in enumerate(turns) if i not in waited or tidy(t[1]) not in prompts]       # some are among the prompts too
    times = [t[2] for t in turns if t[2]]
    return {"app": "claude_code", "id": path.stem, "title": title or named, "made": min(times, default=0), "changed": max(times, default=0),
            "turns": turns, "folder": folder, "automatic": program and not person}


class AIChats(Source):
    NAME, TITLE, TYPES = "ai-chats", "AI chats", ["conversation"]
    ABOUT = "What the person asked AI assistants and what they answered: Claude, ChatGPT and Claude Code."
    OPTIONS = {"exports": [], "claude_code": False, "skip": [], "skip_automatic": False, "turn_chars": 8000, "keep_expired": False}
    LATER = ("skip_automatic",)
    SUGGEST = {"by_date": True, "demote": "^%s\\b" % AUTOMATIC}

    def setup(self):
        e = self.o["exports"]
        self.exports = [Path(p).expanduser() for p in ([e] if isinstance(e, str) and e else e or [])]
        if not self.exports and not self.o["claude_code"]:
            raise OptionError("give exports, claude_code, or both")
        if not isinstance(self.o["skip"], list) or not all(isinstance(w, str) and w.strip() for w in self.o["skip"]):
            raise OptionError("skip must be a list of words")
        if not isinstance(self.o["skip_automatic"], bool):
            raise OptionError("skip_automatic is true or false")
        whole(self.o["turn_chars"], "turn_chars", 1, PART)
        self.words, self.files = [tidy(w).casefold() for w in self.o["skip"]], Files()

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
        """(time the file was written, conversation) for every one. An unchanged file is not read twice."""
        best, there = {}, []
        for f, inside in [*self._downloads(trouble), *((p, "session") for p in self._sessions())]:
            there.append(f)
            try:
                at = f.stat().st_mtime_ns
                got = self.files.read(f, lambda p, n=inside: [c for c in map(
                    self._conversation, [from_claude_code(p)] if n == "session" else self._read(p, n)) if c], inside or "")
            except (OSError, ValueError, zipfile.BadZipFile):
                trouble.append(f)
                continue
            for c in got:
                if c["id"] not in best or c["changed"] > best[c["id"]][1]["changed"]:
                    best[c["id"]] = (at, c)
        self.files.only(there)
        return list(best.values())

    # -- the records

    def _conversation(self, c):
        """{"id", "changed", "automatic", "records", "without"}, or None when nothing was said. What an option leaves out
        has no records, and `without` names those it would have."""
        most = self.o["turn_chars"]
        turns = [(who, tidy_lines(text), at) for who, text, at in c["turns"] if tidy(text)]
        if not c["id"] or not turns:
            return None
        turns = [(who, text if len(text) <= most else text[:most] + CUT % (len(text) - most), at) for who, text, at in turns]
        first = next((t for who, t, _a in turns if who in ("me", PROGRAM)), turns[0][1])
        title, automatic, rid = tidy(c["title"]) or tidy(first)[:80], bool(c.get("automatic")), "%s:%s" % (c["app"], c["id"])
        out, place = [], ("%s %s" % (title, c.get("folder") or "")).casefold()
        without = any(w in place for w in self.words) or (automatic and self.o["skip_automatic"]) or (c["changed"] and self.early(c["changed"]))
        if automatic:                                        # hundreds can begin with the same words: the time tells them apart
            title = "%s: %s%s" % (AUTOMATIC, title, ", " + self.clock(c["made"]) if c["made"] and not c["title"] else "")
        lines, starts, day = [], [], ""
        for who, text, at in turns:
            if at and self.day(at) != day:                   # as people ask for it. "from": Chronicle shows the first line above later words
                day = self.day(at)
                lines.append("(%s %s, from %s)" % (DAYS[self.at(at).weekday()], day, self.clock(at)))
                starts.append(at)
            for i, line in enumerate(text.split("\n")):
                lines.append("%s: %s" % (who, line) if not i else line)
                starts.append(at)
        pieces = cut(lines)
        for i, (n, text) in enumerate(pieces):               # a part is dated by its own first message
            r = {"id": part_id(rid, i), "type": "conversation", "title": title, "text": text,
                 "when": self.day(starts[n] or c["made"]) if starts[n] or c["made"] else None,
                 "updated": self.stamp(c["changed"]) if c["changed"] else None, "source_ref": NAMES[c["app"]],
                 "link": "https://claude.ai/chat/%s" % c["id"] if c["app"] == "claude" else
                         "https://chatgpt.com/c/%s" % c["id"] if c["app"] == "chatgpt" else None,
                 "group": rid if len(pieces) > 1 else None}
            out.append({k: v for k, v in r.items() if v})
        return {"id": rid, "changed": c["changed"], "automatic": automatic, "records": [] if without else out,
                "without": [r["id"] for r in out] if without else []}

    def walk(self, after, trouble):
        rows = []
        for at, c in self._all(trouble):
            for r in c["records"]:                           # by when the file came: an old chat can arrive in a new download
                rows.append(("%020d %s /%s" % (at, r["id"], EDITION) if self.o["keep_expired"] else r["id"], r))
        for row in sorted(rows, key=lambda x: x[0]):
            if not after or row[0] > after:
                yield row

    def changes(self, since=None, limit=100):
        """With keep_expired, a cursor from before this edition goes back to the first file: what is still there gets its new
        title and text, and nothing is taken away. Until 1.0.0 cursors named no edition."""
        start = self.mark() + ":" if self.o["keep_expired"] and since else None
        return super().changes(start if start and since.startswith(start) and not since.endswith(" /" + EDITION) else since, limit)

    def without(self):
        """The chats that `skip`, `skip_automatic` or `start` leaves out."""
        return [rid for _at, c in self._all([]) for rid in c["without"]]

    # -- how complete it is

    def newest(self):
        chats = [c for _at, c in self._all([]) if c["records"]]
        programs = sum(c["automatic"] for c in chats)
        days = [(r.get("updated") or r.get("when") or "")[:10] for c in chats for r in c["records"]]
        return max(days, default=""), "%d of %d conversations were started by a program" % (programs, len(chats)) if programs else ""

    def coverage(self):
        chats = [c for _at, c in self._all([])]
        records = [r for c in chats for r in c["records"]]
        return {"from": min((r["when"] for r in records if r.get("when")), default=None),
                "cut": sum(bool(WAS_CUT.search(r["text"])) for r in records), "left_out": sum(not c["records"] for c in chats)}


def connector(options):
    return AIChats(options)


if __name__ == "__main__":
    sys.exit(run(connector, __doc__.splitlines()[0]))
