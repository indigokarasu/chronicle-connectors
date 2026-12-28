# Changelog

## 1.1.0

You can now ask when something was said and when you last talked to someone. Mail and WhatsApp can also go further back than your Mac does.

**When you update:** replace the whole folder, because the connectors share one file. You don't have to set anything, and no record gets a new id. Nearly every text changed, so messages, mail, calls, voicemails, WhatsApp, Keep notes and AI chats are embedded once more. That happens by itself, and you can search while it runs.

The connectors still work with Chronicle 5.14.1. Three things need 5.18.0: "last" and "next" by date, the lower rank of newsletters, unknown numbers and programs, and connecting a source with one command.

**All connectors**

- Times are in the text the way you would ask for them, with the weekday, the date and the time.
- `health` says from which day on there is something. Where that applies, it also says how many records have no name or no text, or were left out by your options.
- What `skip` names always goes, even from a source that keeps what has expired. A call or a chat could stay before when Chronicle's own rules changed at the same time.
- Switching `keep_expired` off again no longer stops the source. Until now nothing new came in afterwards.

**Messages**

- A day says when it began, and gives the time again after an hour or a longer stretch of talk, so "What time did she say?" can be answered.
- One person's number and mail address give one search result a day instead of two.
- Short codes, and numbers without a name that you never wrote back to, rank below people.
- There is a new option, `keep_deleted`, which is off. With it, the days of a chat stay in memory after the chat was deleted in Messages.

**Mail**

- The connector also reads mail files: `mbox` (a Google Takeout download of Gmail, Thunderbird, mail servers) and `maildir`. It can do that beside the Mail app or without it, so it works on any computer. Unpack a download first. What you delete after the download is still in it.
- It shows the names of attached files, and "sent by you". Newsletters are marked and rank a little lower, except those that bring a document.
- Very short mails and mails that name a wrong encoding keep their text.
- A server that stays up reads only new mail at each refresh, which takes seconds instead of a minute.
- Drafts, junk and trash with German, French, Spanish, Italian, Portuguese and Dutch names stay out as well.

**Calls**

- "When did I last talk to Pat?" finds the last call in which you talked, even if you missed one after it. A call says whether anybody talked and for how long. A call that the phone itself took, for a message, no longer looks like one you answered.
- One person's calls on different days are separate results. A search used to show only one of them.
- A missed call from a number without a name ranks a little lower. Calls you made to such a number, or answered, don't.

**Voicemails**

- The title holds the first words of what was said, because voicemails from numbers without a name used to look all alike. A long number is never in a title that is cut, since it may be a code.
- There is a new option, `keep_expired`, which is off. With it, voicemails stay in memory after the phone clears them.

**WhatsApp**

- Times are in the text, as in Messages.
- A new option, `exports`, reads chats that a phone wrote down with "Export chat". They bring back what WhatsApp for Mac never got from the phone, and they work without a Mac. `me` and `date_order` help where such a file leaves something open. I built this from descriptions of the format and made-up files, and have not tried it on an actual export yet.

**Google Keep**

- A note that is only a link is found by the title and description of its page.
- A list says what is still open and what is done.
- Each note says when it was written and last changed. A day on which 30 notes or more changed counts as a move by Google, not as an edit. It was 100.
- A local copy can have four more columns, for links, pictures, the words in them and the day a person last changed the note.

**AI chats**

- Claude Code sessions that a program started, and in which nobody typed a word, are called "Started by a program" and rank a little lower. What was sent there no longer reads as if you had said it. `skip_automatic` leaves them out.
- What you type while Claude is still busy is in the chat now. So are the words after a command, and chats that hold only answers.

## 1.0.0

First version: Messages, Mail, calls, voicemails, WhatsApp, Google Keep, and AI chats (Claude, ChatGPT, Claude Code), for Chronicle's connector interface 1.
