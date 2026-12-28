"""Made-up downloads from Claude and ChatGPT, and made-up Claude Code sessions: a person's, a program's, and an older one."""
import json
from pathlib import Path

from stores import at

THEMES = (("celadon", "porcelain"), ("raku",))


def claude_export(path, updated="2026-01-02T10:00:00.123456Z", answer="Cone 10, in reduction."):
    text = lambda t: [{"type": "text", "text": t}]  # noqa: E731
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps([
        {"uuid": "aaaa-1", "name": "Firing an ash glaze", "created_at": "2026-01-02T09:00:00Z", "updated_at": updated, "account": {"uuid": "z"}, "chat_messages": [
            {"uuid": "m1", "sender": "human", "created_at": "2026-01-02T09:00:00Z", "text": "", "content": text("How hot for an ash glaze?")},
            {"uuid": "m2", "sender": "assistant", "created_at": "2026-01-02T09:01:00Z", "text": "", "content": [
                {"type": "thinking", "thinking": "a private thought"}, {"type": "tool_use", "name": "web", "input": {"q": "x"}}, *text(answer)]}]},
        {"uuid": "aaaa-2", "name": "", "created_at": "2026-01-03T09:00:00Z", "updated_at": "2026-01-03T09:00:00Z", "chat_messages": []}]), encoding="utf-8")
    return str(path)


def chatgpt_export(path):
    def node(role, text, when, parent, **more):
        return {"parent": parent, "message": {"author": {"role": role}, "create_time": at(when), "content": {"content_type": "text", "parts": [text]}, **more}}
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps([{
        "id": "bbbb-1", "conversation_id": "bbbb-1", "title": "Beekeeping in winter", "create_time": at("2026-01-04 09:00"), "update_time": at("2026-01-04 09:10"),
        "current_node": "n4", "mapping": {
            "n0": {"parent": None, "message": None}, "n1": node("system", "hidden rules", "2026-01-04 09:00", "n0"),
            "n2": node("user", "Do bees sleep in winter?", "2026-01-04 09:01", "n1"),
            "n3": node("assistant", "an answer to the question as it was before", "2026-01-04 09:02", "n2"),
            "n5": node("assistant", "search(bees)", "2026-01-04 09:02", "n2", recipient="web.run"),
            "n4": node("assistant", "They cluster for warmth. \ue200cite\ue202turn0\ue201Heather honey helps.", "2026-01-04 09:03", "n5", recipient="all")}}, None, {}]), encoding="utf-8")
    return str(path)


def claude_code(folder):
    lines = [
        {"type": "custom-title", "customTitle": "Kiln timer", "sessionId": "s"}, {"type": "mode", "mode": "x"},
        {"type": "user", "timestamp": "2026-01-05T09:00:00.000Z", "cwd": "/tmp/kiln", "message": {"role": "user", "content": "<system-reminder>rules</system-reminder>\nWrite a kiln timer"}},
        {"type": "assistant", "timestamp": "2026-01-05T09:01:00.000Z", "message": {"role": "assistant", "content": [{"type": "thinking", "thinking": "hm"}]}},
        {"type": "assistant", "timestamp": "2026-01-05T09:01:01.000Z", "message": {"role": "assistant", "content": [{"type": "tool_use", "name": "Bash", "input": {}}]}},
        {"type": "user", "timestamp": "2026-01-05T09:01:02.000Z", "message": {"role": "user", "content": [{"type": "tool_result", "content": "PASSWORD=secret"}]}},
        {"type": "user", "timestamp": "2026-01-05T09:01:03.000Z", "isMeta": True, "message": {"role": "user", "content": "meta"}},
        {"type": "user", "timestamp": "2026-01-05T09:01:04.000Z", "message": {"role": "user", "content": "<task-notification>done</task-notification>"}},
        {"type": "assistant", "timestamp": "2026-01-05T09:02:00.000Z", "message": {"role": "assistant", "content": [{"type": "text", "text": "The timer counts down from cone 10."}]}}]
    d = Path(folder) / "-tmp-kiln"
    (d / "5" / "subagents").mkdir(parents=True, exist_ok=True)
    (d / "cccc-1.jsonl").write_text("\n".join(map(json.dumps, lines)) + "\nnot json\n", encoding="utf-8")
    (d / "5" / "subagents" / "x.jsonl").write_text(json.dumps(lines[2]), encoding="utf-8")
    return str(folder)


def typed(text, when, **more):
    """A prompt as the desktop app writes it down when a person typed it: `promptSource` says "sdk" all the same."""
    return {"type": "user", "timestamp": when, "cwd": "/tmp/kiln", "promptSource": "sdk", "turnOrigin": "human", "origin": {"kind": "human"},
            "message": {"role": "user", "content": text}, **more}


def sent(text, when, **more):
    """A prompt that a script or another agent sent."""
    return {"type": "user", "timestamp": when, "cwd": "/tmp/kiln", "promptSource": "sdk", "turnOrigin": "sdk",
            "message": {"role": "user", "content": text}, **more}


def waited(text, when, kind="human", mode="prompt"):
    """What was typed while Claude was busy."""
    return {"type": "attachment", "timestamp": when, "cwd": "/tmp/kiln",
            "attachment": {"type": "queued_command", "prompt": text, "commandMode": mode, "origin": {"kind": kind}}}


def answer(text, when):
    return {"type": "assistant", "timestamp": when, "message": {"role": "assistant", "content": [{"type": "text", "text": text}]}}


def session(folder, name, *lines):
    path = Path(folder) / "-tmp-kiln" / (name + ".jsonl")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(map(json.dumps, lines)) + "\n", encoding="utf-8")
    return str(folder)


def program(folder, name="dddd-1", text="Sort these kiln notes by date", when="2026-01-06T15:40:00.000Z"):
    return session(folder, name, sent(text, when), answer("Sorted: 12 kiln notes.", when))


def questions(folder, book):
    """One talk about a glaze, and a program that worked on the same subject twenty times, on later days."""
    p = folder / "p"
    session(p, "eeee-1", typed("Which celadon glaze suits my porcelain bowls?", "2026-01-31T09:00:00.000Z"),
            answer("A thin iron celadon, fired in reduction.", "2026-01-31T09:01:00.000Z"),
            waited("And how thick for porcelain?", "2026-01-31T09:02:00.000Z"), answer("Two dips, about one millimetre.", "2026-01-31T09:03:00.000Z"))
    for i in range(20):
        when = "2026-02-%02dT15:%02d:00.000Z" % (2 + i // 4, i)
        session(p, "ffff-%02d" % i, sent("You check celadon glaze notes for porcelain bowls. Answer with a list.\nBatch %d of celadon glaze tests on porcelain bowls" % i, when),
                answer("Celadon glaze on porcelain bowls, batch %d: no fault found." % i, when))
    # two talks about one subject, the older one closer to the words of a question, and a program after both
    session(p, "hhhh-1", typed("Raku pots cracked: when does a raku pot crack?", "2026-01-10T09:00:00.000Z"), answer("Raku pots crack when they cool too fast.", "2026-01-10T09:01:00.000Z"))
    session(p, "hhhh-2", typed("Can I mend the raku pots?", "2026-01-21T09:00:00.000Z"), answer("Mend them with lacquer.", "2026-01-21T09:01:00.000Z"))
    session(p, "hhhh-3", sent("List cracked raku pots", "2026-02-10T09:00:00.000Z"), answer("Four cracked raku pots.", "2026-02-10T09:01:00.000Z"))
    program(p)
    return {**options(folder, book), "claude_code": str(p)}


def options(folder, book):
    program(folder / "p")
    return {"exports": [claude_export(folder / "ai" / "conversations.json"), chatgpt_export(folder / "ai2" / "conversations.json")],
            "claude_code": claude_code(folder / "p")}
