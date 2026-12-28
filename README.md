# Chronicle connectors

[Chronicle](https://github.com/indigokarasu/chronicle-agent-context-and-memory) is a memory that several AI agents can share. These connectors let it read the messages, mail, notes, calls and chats that are already on your computer, so an agent can find them by what they mean.

| Connector | What it reads | One record is | Tested with |
|---|---|---|---|
| `messages` | Apple Messages: iMessage, SMS, RCS | one chat on one day | macOS 27.2 |
| `mail` | Apple Mail, every account in it, and mail in files: a Google Takeout download, Thunderbird, a mail server (mbox or Maildir) | one mail | macOS 27.2; made-up mail files |
| `calls` | Phone and FaceTime call history | one call | macOS 27.2 |
| `voicemails` | Voicemails in the Phone app, with Apple's transcripts | one voicemail | macOS 27.2 (needs 26 or newer) |
| `whatsapp` | WhatsApp for Mac, and chats exported on a phone | one chat on one day | WhatsApp 26.49 on macOS 27.2; made-up exports |
| `keep` | Google Keep, from a Takeout download or a local copy | one note | made-up files and a real local copy; no real download yet |
| `ai_chats` | Claude Code on this computer; Claude and ChatGPT downloads | one conversation | real Claude Code files; made-up downloads |

They only read. Every database is opened read-only, nothing is sent anywhere, and no connector signs in to anything. They need Python 3.9 or newer and no other package.

## Set up

1. Install Chronicle 5.18.0 or newer and set up its [memory server](https://github.com/indigokarasu/chronicle-agent-context-and-memory/blob/main/docs/server.md).
2. Download this repository to a folder that stays where it is:

   ```
   git clone https://github.com/indigokarasu/chronicle-connectors ~/chronicle-connectors
   ```

3. Look before you connect. Run this in Chronicle's folder. It says whether the store can be opened and how many records it has, prints three of them, and writes nothing:

   ```
   python3 -m chronicle_server source try messages --connector ~/chronicle-connectors/connectors/messages_connector.py --options '{"skip": ["Pat Testley", "Book club"], "skip_unknown": true}'
   ```

4. If that is what an agent may read, run the same line with `add` in place of `try`. With more than one agent, name those that may read it: `--client claude`. Then start the memory server again.

Do the same for each connector you want. After that, Chronicle reads each source again on its own schedule.

<details>
<summary>With Chronicle 5.14.1 to 5.17.0</summary>

These versions have no `source` command. Look with the connector itself:

```
python3 ~/chronicle-connectors/connectors/messages_connector.py health
python3 ~/chronicle-connectors/connectors/messages_connector.py changes '{"limit": 1}'
```

Then add a source to the memory server's `config.json`, and refresh it:

```json
"sources": [
  {"name": "messages", "connector": "~/chronicle-connectors/connectors/messages_connector.py",
   "options": {"skip": ["Pat Testley", "Book club"], "skip_unknown": true}},
  {"name": "mail", "connector": "~/chronicle-connectors/connectors/mail_connector.py",
   "options": {"skip_folders": ["Private"], "start": "2024-01-01"}}
]
```

Everything else works there. Questions for the last or the next of something don't go by date, and unknown numbers, newsletters and chats that a program started don't rank lower.

</details>

### Permission on a Mac

macOS protects Messages, Mail, calls, voicemails and contacts. The program that runs the memory server needs Full Disk Access: System Settings > Privacy & Security > Full Disk Access. For a server that starts by itself, that program is the Python it runs with. For Chronicle's Claude plugin, it is the app that Claude Code runs in, such as Terminal. Full Disk Access lets a program read nearly every file you have, so give it only to a program you trust.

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
| `skip_automatic` | ai_chats | Claude Code sessions that a program started and in which nobody typed anything |
| `start` | all | everything before this day |

A misspelt option is an error. A name that matches nobody is not, but `health` says how many there are.

After you leave out more, refresh again. When a source shrinks by more than a tenth, Chronicle stops and changes nothing, in case the store is broken. Run the refresh once with `--accept-shrink` to say that it is right.

Each file begins with all of its options. Spam, junk and trash are always left out.

## Reading more than the Mac has

A Mac often holds only the last years. These options add the rest, and they work on any computer.

| Option | Where | What it does |
|---|---|---|
| `mbox`, `maildir` | mail | a file or folder with mail in it, such as an unpacked Google Takeout download. A mail that the Mail app has too counts once. `"folder": false` leaves the Mail app out |
| `exports` | whatsapp | chats that a phone exported (in the chat: its name, then Export chat), as the .zip or .txt it made. `"db": ""` leaves WhatsApp for Mac out |
| `me` | whatsapp | your name in those files, if your own messages don't come out as "me" |
| `date_order` | whatsapp | `"dmy"` or `"mdy"`, for a file that doesn't show whether 3/4 is in March or April. `health` says when one was left out for that |
| `exports` | ai_chats | the downloads of Claude and ChatGPT |

For Keep, a local copy that you make with a tool of your own can have four columns that make notes easier to find: `links`, `pictures`, `picture_text` and `edited_at`. The top of `keep_connector.py` says what goes in them.

## What stays and what goes

Delete a message, a mail or a note, and it goes from Chronicle at the next refresh.

Some stores throw old things away by themselves. A Mac keeps only weeks or months of calls, a phone clears old voicemails, and Claude Code can delete old chats. With `"keep_expired": true` on `calls`, `voicemails` or `ai_chats`, Chronicle keeps what has left the store. `"keep_deleted": true` on `messages` does the same for chats that were deleted in Messages, spam included.

Then a call or chat that you delete yourself stays too. What you leave out with an option still goes. Changing any option of such a source makes it read the whole store once more, and what has expired by then goes. When you switch keeping off, what the store no longer has goes at the next refresh.

## Codes and passwords

Chronicle hides passwords, one-time codes, card numbers and similar secrets when they are written in a usual way, such as "your code is 482913". It misses some, such as a password in a chat with no word that says so. Use Chronicle 5.14.1 or newer: older versions also miss codes that a voicemail transcript spells out. Leave out the senders and folders that hold your secrets.

## What has no connector

- **Claude and ChatGPT chats, live.** Neither lets another program read old chats. Ask for a download under Settings, put the file in a folder, and name that folder in `exports`. Every new download goes in the same folder.
- **Google Keep, live.** Google has no Keep API for personal accounts. Takeout can send a new download every two months.
- **Muse.** It offers a download, but nothing published says what is in it. Muse can save things to Chronicle itself through the memory server.
- **iPhone and Android.** Calls, voicemails and messages are read from a Mac that the phone shares them with. WhatsApp chats can also come from the phone's own export.

## Your own source

Read [the guide to writing one](https://github.com/indigokarasu/chronicle-agent-context-and-memory/blob/main/docs/connectors.md). `connectors/connector_common.py` holds what these seven share: paging, search, options and names.

## Tests

```
python3 -m unittest discover tests
CHRONICLE=/path/to/chronicle python3 -m unittest discover tests
```

The second line also runs Chronicle's own check of every connector, and its memory server from a refresh to a search. All test data is made up. Never put real messages in a test, an issue or a pull request.

MIT license.
