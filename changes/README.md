# Changes for the next release

One file per connector, `<name>.md`, or `shared.md` for what they have in common. Two to five lines in plain words: what is better for someone who uses it, and what they have to do, if anything. Say so when texts change, because then everything from that source is embedded once more.

The changelog, the table in the README and the version number are made from these files when a release is put together. Until then nobody edits those three, so that work on several connectors at once does not collide.

## Files that belong to one connector

| File | What is in it |
|---|---|
| `connectors/<name>_connector.py` | the connector |
| `tests/test_<name>.py` | its tests |
| `tests/stores/<name>.py` | its made-up store. Add rows, but leave the ones that are there: tests of all connectors together use them |
| `tests/questions/<name>.json` | questions and the record that must come first ([how](../tests/test_questions.py)) |
| `changes/<name>.md` | its note for the next release |

`tests/test_common.py`, `tests/test_with_chronicle.py` and `tests/test_questions.py` find every connector by themselves.

## A new option on a source that keeps expired records

`calls`, `voicemails`, `ai_chats` (`keep_expired`) and `messages` (`keep_deleted`) can keep what the store has thrown away. Their place in the store is saved together with the options, so a new option makes them start over, and what has expired is lost. Name every new option in `LATER` in the connector's class: then it counts only for people who set it. A test checks this.
