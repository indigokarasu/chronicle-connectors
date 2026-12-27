# Chronicle connectors

[Chronicle](https://github.com/indigokarasu/chronicle-agent-context-and-memory) is a memory that several AI agents can share. These connectors let it read the messages, mail, notes, calls and chats that are already on your computer, so an agent can find them by what they mean.

| Connector | What it reads | One record is | Tested with |
|---|---|---|---|
| `messages` | Apple Messages: iMessage, SMS, RCS | one chat on one day | macOS 27.2 |
| `mail` | Apple Mail, every account in it | one mail | macOS 27.2 |
| `calls` | Phone and FaceTime call history | one call | macOS 27.2 |
| `voicemails` | Voicemails in the Phone app, with Apple's transcripts | one voicemail | macOS 27.2 (needs 26 or newer) |
| `whatsapp` | WhatsApp for Mac | one chat on one day | WhatsApp 26.49 on macOS 27.2 |
| `keep` | Google Keep, from a Takeout download or a local copy | one note | made-up files and a real local copy; no real download yet |
| `ai_chats` | Claude Code on this computer; Claude and ChatGPT downloads | one conversation | real Claude Code files; made-up downloads |

They only read. Every database is opened read-only, nothing is sent anywhere, and no connector signs in to anything. They need Python 3.9 or newer and no other package.

## Set up

1. Install Chronicle 5.14.1 or newer and set up its [memory server](https://github.com/indigokarasu/chronicle-agent-context-and-memory/blob/main/docs/server.md).
2. Download this repository to a folder that stays where it is:

   ```
   git clone https://github.com/indigokarasu/chronicle-connectors ~/chronicle-connectors
   ```

3. In the memory server's `config.json`, add a source for each connector you want:

   ```json
   "sources": [
     {"name": "messages", "connector": "~/chronicle-connectors/connectors/messages_connector.py",
      "options": {"skip": ["Pat Testley", "Book club"], "skip_unknown": true}},
     {"name": "mail", "connector": "~/chronicle-connectors/connectors/mail_connector.py",
      "options": {"skip_folders": ["Private"], "start": "2024-01-01"}}
   ]
   ```

4. Look before you index. This prints whether the store can be opened, and one record:

   ```
   python3 ~/chronicle-connectors/connectors/messages_connector.py health
   python3 ~/chronicle-connectors/connectors/messages_connector.py changes '{"limit": 1}'
   ```

5. Refresh the memory server. It reads each source again on its own schedule after that.

### Permission on a Mac

macOS protects Messages, Mail, calls, voicemails and contacts. The program that runs the memory server needs Full Disk Access: System Settings > Privacy & Security > Full Disk Access. For a server that starts by itself, that program is the Python it runs with. Full Disk Access lets a program read nearly every file you have, so give it only to a program you trust.

`health` says when a store could not be opened. A store that cannot be read leaves what Chronicle has of it as it was.

## Leaving things out

What you leave out never reaches Chronicle.

| Option | Where | What it does |
|---|---|---|
| `skip` | messages, whatsapp, calls, voicemails | a person by name, number or address, or a group by name. Skipping a person also leaves out every group they are in |
| `skip` | mail | a person, or `"@example.com"` for everyone there, whether they sent the mail or got it |
| `skip` | ai_chats | conversations with this word in the title or project folder |
| `skip_unknown` | messages | chats that Messages files under Unknown Senders |
| `known_only` | calls | callers who are not in your contacts |
| `skip_folders`, `accounts` | mail | folders and labels to leave out, or the only accounts to read |
| `skip_labels`, `skip_archived` | keep | labels to leave out, and archived notes |
| `start` | all | everything before this day |

A misspelt option is an error. A name that matches nobody is not, but `health` says how many there are.

After you leave out more, refresh again. When a source shrinks by more than a tenth, Chronicle stops and changes nothing, in case the store is broken. Run the refresh once with `--accept-shrink` to say that it is right.

Each file begins with all of its options. Spam, junk and trash are always left out.

## What stays and what goes

Delete a message, a mail or a note, and it goes from Chronicle at the next refresh.

Two stores throw old things away by themselves. A Mac keeps only weeks or months of calls, and Claude Code deletes chats after 30 days unless you change that. With `"keep_expired": true` on `calls` or `ai_chats`, Chronicle keeps what has left the store. Then a call or chat that you delete yourself stays too. Changing any option of such a source makes it read the whole store once more, and what has expired by then goes.

## Codes and passwords

Chronicle hides passwords, one-time codes, card numbers and similar secrets when they are written in a usual way, such as "your code is 482913". It misses some, such as a password in a chat with no word that says so. Use Chronicle 5.14.1 or newer: older versions also miss codes that a voicemail transcript spells out. Leave out the senders and folders that hold your secrets.

## What has no connector

- **Claude and ChatGPT chats, live.** Neither lets another program read old chats. Ask for a download under Settings, put the file in a folder, and name that folder in `exports`. Every new download goes in the same folder.
- **Google Keep, live.** Google has no Keep API for personal accounts. Takeout can send a new download every two months.
- **Muse.** It offers a download, but nothing published says what is in it. Muse can save things to Chronicle itself through the memory server.
- **iPhone and Android.** Calls, voicemails and messages are read from a Mac that the phone shares them with.

## Your own source

Read [the guide to writing one](https://github.com/indigokarasu/chronicle-agent-context-and-memory/blob/main/docs/connectors.md). `connectors/connector_common.py` holds what these seven share: paging, search, options and names.

## Tests

```
python3 -m unittest discover tests
CHRONICLE=/path/to/chronicle python3 -m unittest discover tests
```

The second line also runs Chronicle's own check of every connector, and its memory server from a refresh to a search. All test data is made up. Never put real messages in a test, an issue or a pull request.

MIT license.
