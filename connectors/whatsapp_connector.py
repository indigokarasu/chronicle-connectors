#!/usr/bin/env python3
"""WhatsApp as a connector: the chats that WhatsApp for Mac keeps on this computer, and chats exported on a phone.

One record per chat and day, with the times in it. A photo, video or voice message shows as a mark with its caption.
Channels, status updates, broadcast lists and calls are left out. WhatsApp for Mac holds as much history as the phone sent
it, which can be less than the phone has. The phone can write down a whole chat ("Export chat"): give those files as
`exports`. A day that the Mac has is taken from the Mac.

Options:
    db          WhatsApp's ChatStorage.sqlite; default where WhatsApp for Mac keeps it; "" to read only the exports
    exports     files or folders with exported chats, as they came: a .zip, or the .txt in it. Keep them there: what is taken
                away goes from memory too
    me          your name in the exports, or a list of names, if "me" should stand there and the connector doesn't find it out:
                it does from any exported chat with one person
    date_order  "dmy" or "mdy", for an export that doesn't show whether 3/4 is in March or in April. Without it such a file is
                left out, and `health` says so
    contacts    the folder of the Mac's contacts, for names; "" for none
    skip        people (a name or number: every chat they are in) and group names to leave out. An export names only the
                people who wrote something in it
    start       leave out everything before this day, such as "2024-01-31"
    timezone    the zone that days are counted in, such as "Europe/Berlin"; default the computer's. Exports don't say theirs:
                their times are taken as they are written
"""
import heapq
import itertools
import re
import sqlite3
import sys
import time
import zipfile
from collections import Counter
from contextlib import closing
from datetime import date, datetime
from pathlib import Path, PurePosixPath

if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.append(str(Path(__file__).resolve().parent))

from connector_common import APPLE, ChatDays, Files, OptionError, People, columns, key, pick, readonly, run, tidy  # noqa: E402

PRIVATE, GROUP = 0, 1            # ZWACHATSESSION.ZSESSIONTYPE; the others are broadcasts, status and channels
NOTICE = (6, 10, 14)             # ZWAMESSAGE.ZMESSAGETYPE: group events, system notices, deleted messages
MEDIA = {1: "photo", 2: "video", 3: "voice message", 4: "contact", 5: "location", 8: "file", 11: "GIF", 15: "sticker"}
# Ranked below people: a bare number that was only listened to. One that somebody writes back to is most often a person who
# is not in the contacts.
UNANSWERED = r"\A\+?[\d ().-]{7,}\n(?!(?:.*\n)*me: )"
NUMBER = re.compile(r"\+?[\d ().-]{7,}")


def hidden_numbers(folder):
    """WhatsApp now files many people under an address without a number (…@lid). It keeps the numbers beside the chats."""
    out = {}
    for name, table, who, phone in (("LID.sqlite", "ZWAZACCOUNT", "ZIDENTIFIER", "ZPHONENUMBER"),
                                    ("ContactsV2.sqlite", "ZWAADDRESSBOOKCONTACT", "ZLID", "ZPHONENUMBER")):
        try:
            with closing(readonly(folder / name, name)) as c:
                if {who, phone} <= columns(c, table):
                    out.update((str(r[0]).split("@")[0], "+" + re.sub(r"\D", "", str(r[1]))) for r in c.execute(
                        "SELECT %s, %s FROM %s WHERE %s > '' AND %s > ''" % (who, phone, table, who, phone)))
        except (OSError, sqlite3.Error):                     # an older version has no such file
            pass
    return out


# ------------------------------------------------------------------ what a phone exports
#
# A text file, in the language and with the dates of the phone. WhatsApp does not describe it. An iPhone and an Android phone:
#
#     [14/03/2026, 09:41:05] Pat Testley: Good morning              3/14/26, 9:41 AM - Pat Testley: Good morning
#     and a second line of the same message                         and a second line of the same message
#     [14/03/2026, 09:42:10] Pat Testley: image omitted             3/14/26, 9:42 AM - Pat Testley: <Media omitted>

MARK = "\u200e"                  # an iPhone puts this invisible sign before the words that are WhatsApp's own
HEAD = re.compile(r"(\[)?(\d{1,4})([./-])\s?(\d{1,2})\3\s?(\d{1,4})([^\d\[\]]{1,20})(\d{1,2})[:.](\d{2})(?:[:.](\d{2}))?"
                  r"([^\d\[\]]{0,16}?)(?(1)\]|(\s[-–]|:))\s(.*)", re.S)
UNSEEN = re.compile("[\u200f\u202a-\u202e\u2066-\u2069\ufeff]")
AM = set("am vorm vormittags morgens nachts matin nuit madrugada damadrugada delamadrugada mañana delamañana manhã damanhã "
         "ص πμ de dop ap fm дп 上午 午前 오전".split())
PM = set("pm nachm nachmittags mittags abends aprèsmidi soir tarde datarde delatarde noche delanoche noite danoite "
         "م μμ du odp ip em пп 下午 午後 오후".split())
FILLER = set("à às um klo kl uhr г ч".split())                # words around a time that say nothing about it
CHAT_WITH = re.compile(r"(?i)(?:\w+ )?(?:de |do |di )?whatsapp[ -]?(?:chat)?\s?(?:-|with|mit|con|com|avec|met)\s+")
FIRST_YEAR = 2009                # WhatsApp began
OMITTED = {phrase.casefold(): kind for kind, phrases in {
    "photo": "image omitted|Bild weggelassen|imagen omitida|image absente|immagine omessa|imagem ocultada|imagem não revelada|afbeelding weggelaten",
    "video": "video omitted|video note omitted|video message omitted|Video weggelassen|Videonotiz weggelassen|Videonachricht weggelassen|video omitido|"
             "se omitió la nota de video|vidéo absente|note vidéo omise|video omesso|nota video omessa|vídeo omitido|vídeo não revelado|"
             "recado de vídeo omitido|nota de vídeo omitida|video weggelaten|videonotitie weggelaten",
    "voice message": "audio omitted|View once voice message omitted|Audio weggelassen|audio omitido|audio omis|audio omesso|messaggio vocale omesso|"
                     "áudio ocultado|ficheiro de áudio não revelado|audio weggelaten",
    "GIF": "GIF omitted|GIF weggelassen|GIF omitido|GIF retiré|GIF esclusa|GIF omessa|GIF weggelaten",
    "sticker": "sticker omitted|Sticker weggelassen|sticker omitido|sticker omis|autocollant omis|sticker non incluso|sticker omesso|figurinha omitida|"
               "sticker não revelado|sticker weggelaten",
    "contact": "Contact card omitted|Kontaktkarte ausgelassen|Tarjeta de contacto omitida|Fiche contact manquante|Scheda contatto omessa|"
               "Cartão do contato omitido|Cartão de contacto omitido|Visitekaartje weggelaten",
    "file": "document omitted|Dokument weggelassen|documento omitido|document manquant|document omis|documento omesso|documento não revelado|"
            "document weggelaten",
    "media": "Media omitted|Medien ausgeschlossen|Multimedia omitido|Médias omis|Media omessi|Mídia oculta|Arquivo de mídia oculto|"
             "Ficheiro não revelado|Media weggelaten"}.items() for phrase in phrases.split("|")}
GONE = {s.casefold() for s in (
    "This message was deleted|You deleted this message|Message deleted|Diese Nachricht wurde gelöscht|Du hast diese Nachricht gelöscht|Se eliminó este mensaje|"
    "Eliminaste este mensaje|Ce message a été supprimé|Vous avez supprimé ce message|Questo messaggio è stato eliminato|Hai eliminato questo messaggio|"
    "Mensagem apagada|Esta mensagem foi apagada|Você apagou esta mensagem|Esta mensagem foi eliminada|Eliminou esta mensagem|Dit bericht is verwijderd|"
    "Je hebt dit bericht verwijderd").split("|")}
EDITED = re.compile(MARK + r"?<(?:This message was edited|Diese Nachricht wurde bearbeitet|Se editó este mensaje|Ce message a été modifié|"
                    r"Questo messaggio è stato modificato|Mensagem editada|Esta mensagem foi editada|Dit bericht is bewerkt)\.?>\s*$", re.I)
# WhatsApp's own sentences on an iPhone, where they stand under somebody's name: the notice that opens a chat, calls, and "You ..."
NOTES = re.compile(r"(?i)You\b|(?:missed )?(?:voice|video) call\b|messages (?:and calls|to this|you send)|your security code|this message was deleted|"
                   r"(?:Nachrichten und Anrufe|Los mensajes y las llamadas|Les messages et les appels|I messaggi e le chiamate|"
                   r"As mensagens e (?:as )?(?:ligações|chamadas)|Berichten en (?:gesprekken|oproepen))\b")
NAMED = r"(?:IMG|VID|AUD|PTT|STK|DOC)-(\d{4})(\d\d)(\d\d)-WA\d+\.\w+"            # a file sent, as Android names it
SENT = re.compile(NAMED + r"|-(\d{4})-(\d\d)-(\d\d)-\d\d-\d\d-\d\d\.\w+>?")
ATTACHED = re.compile(r"<\s?[^<>:]{2,20}?\s?:\s([^<>]+\.\w{2,5})\s?>")            # iPhone, with a label in its language
ENCLOSED = re.compile(r"(%s(?= \()|[^\n]+?\.\w{2,5}(?= \((?:file attached|Datei angehängt|archivo adjunto|fichier joint|file allegato|arquivo anexado|"
                      r"ficheiro anexado|bestand bijgevoegd)\))) \([^()\n]+\)" % re.sub(r"\((?!\?)", "(?:", NAMED))
KINDS = ((r"-PHOTO-|\.(?:jpe?g|png|heic)$", "photo"), (r"-GIF-|\.gif$", "GIF"), (r"-VIDEO-|\.(?:mp4|mov|3gp)$", "video"),
         (r"-AUDIO-|\.(?:opus|m4a|aac|mp3|ogg|amr)$", "voice message"), (r"-STICKER-|\.webp$", "sticker"), (r"\.vcf$", "contact"))


class Unreadable(ValueError):
    pass


def same(v):
    """What makes two ways of writing a name the same, also in a file's name, where some signs are not allowed."""
    k = key(v)
    return k if k.isdigit() or "@" in k else " ".join(re.findall(r"\w+", k)) or k


def file_mark(name):
    """[photo] for a file that was exported with the chat; other files keep their name."""
    kind = next((kind for pattern, kind in KINDS if re.search(pattern, name, re.I)), "")
    return "[%s]" % kind if kind else "[file] " + re.sub(r"^\d{8}-", "", name)


def said(raw):
    """(text, own): what somebody wrote, "" if nothing is left of it. own: WhatsApp's mark is before it, so it may be a notice."""
    raw = EDITED.sub("", raw)
    own = raw.startswith(MARK)
    if tidy(raw).rstrip(".").casefold() in GONE:
        return "", False
    first, _, more = raw.partition("\n")
    kind = OMITTED.get(tidy(first).strip("<>").casefold())
    if kind:                                                 # Android writes a caption on the next line
        return tidy("[%s] %s" % (kind, more)), False
    before, mark, after = raw.rpartition(MARK)
    kind = OMITTED.get(tidy(after).strip("<>").casefold()) if mark else None
    if kind:                                                 # a document's name stands before its mark
        return tidy("[%s] %s" % (kind, before)), False
    m = ENCLOSED.match(raw.lstrip(MARK))
    if m:
        return tidy("%s %s" % (file_mark(m.group(1)), raw.lstrip(MARK)[m.end():])), False
    files = ATTACHED.findall(raw)
    if files:
        words = tidy(ATTACHED.sub(" ", raw))
        marks = [file_mark(tidy(f)) for f in files]
        return tidy("%s %s" % (" ".join(m.split("]")[0] + "]" if words else m for m in marks), words)), False
    return tidy(raw), own


def as_day(numbers, order):
    """The date that three numbers mean in this order, or None if there is no such day in WhatsApp's time."""
    n = dict(zip(order, numbers))
    try:
        d = date(n["y"] + 2000 if n["y"] < 100 else n["y"], n["m"], n["d"])
    except ValueError:
        return None
    return d if d.year >= FIRST_YEAR and d.toordinal() <= date.fromtimestamp(time.time()).toordinal() + 1 else None


def order_of(days, sign, sent):
    """"dmy", "mdy" or "ymd", or "" when the file does not show it.

    Nothing in it says so, but in the wrong order there soon is a 14th month, or a day before the one above it. Files that
    were sent carry their date in the name: `sent` pairs that with the date of the message."""
    days = [d for d, _ in itertools.groupby(days)]
    if days[0][0] > 999:
        orders = ["ymd"]
    else:
        orders = ["dmy"] + (["mdy"] if sign == "/" else [])                       # nobody writes 3.14.26 or 3-14-26
        changes = [sum(a[i] != b[i] for a, b in zip(days, days[1:])) for i in (0, 2)]
        orders += ["ymd"] if days[0][2] < 100 and changes[0] < changes[1] else []
    wrong = {}
    for o in orders:
        real = [as_day(d, o) for d in days]
        there = [d for d in real if d]                       # a phone can list messages that came late a little out of order
        wrong[o] = real.count(None) + sum((a - b).days > 1 for a, b in zip(there, there[1:]))
    least = min(wrong.values())
    best = [o for o in orders if wrong[o] == least]
    if least > len(days) // 20:                              # some lines of a long chat may be pasted from another one
        return ""
    if len({tuple(as_day(d, o) for d in days) for o in best}) > 1:
        hits = {o: sum(as_day(d, o) == there for d, there in sent) for o in best}
        best = [o for o in best if hits[o]]
    return best[0] if best and (len(best) == 1 or len({tuple(as_day(d, o) for d in days) for o in best}) == 1) else ""


def clock_of(rows):
    """A function (hour, words around the time) -> hour of the day."""
    words = {r["word"] for r in rows}
    if words <= AM | PM:
        return lambda hour, word: hour % 12 + 12 * (word in PM)
    if words == {""} or any(r["hour"] > 12 or not r["hour"] for r in rows):
        return lambda hour, word: hour
    raise Unreadable("clock")


def is_export(line):
    return HEAD.match(UNSEEN.sub("", line).lstrip(MARK))


def read_export(text, order):
    """[(year, month, day, hour, minute, second), who, text, own] of an exported chat, None if it is something else.

    A line that does not begin with a time belongs to the message above it."""
    rows, shape = [], None
    for line in re.split(r"\r\n|\r|\n", text):
        m = is_export(line)
        its = m and (m.group(1), m.group(3), bool(m.group(9)), tidy(m.group(11)))
        if not rows and not m:
            if tidy(line):
                return None
        elif m and its == (shape or its) and int(m.group(7)) < 24 and int(m.group(8)) < 60:      # the whole file is written one way
            shape = its
            rows.append({"day": tuple(int(m.group(i)) for i in (2, 4, 5)), "hour": int(m.group(7)), "minute": int(m.group(8)), "second": min(int(m.group(9) or 0), 59),
                         "word": "".join(w for w in re.findall(r"[^\W\d_]+", (m.group(6) + " " + m.group(10)).casefold()) if w not in FILLER),
                         "text": m.group(12), "line": line})
        elif rows:
            for part in ("text", "line"):
                rows[-1][part] += "\n" + line
    if not rows:
        return None
    sent = []
    for r in rows:
        m = SENT.search(r["text"])
        if m:
            try:
                sent.append((r["day"], date(*(int(g) for g in m.groups() if g))))
            except ValueError:
                pass
    if not any(as_day(r["day"], o) for r in rows[:100] for o in ("dmy", "mdy", "ymd")):
        raise Unreadable("clock")                            # another calendar
    order, clock, out = order_of([r["day"] for r in rows], shape[1], sent) or order, clock_of(rows), []
    if not order:
        raise Unreadable("order")
    known = {day: as_day(day, order) for day in {r["day"] for r in rows}}
    for r in rows:
        d = known[r["day"]]
        if not d:                                            # part of what somebody pasted
            if out:
                out[-1][2] += "\n" + r["line"]
            continue
        m = re.match(r"([^\n]{1,120}?):(?:\s(.*))?$", UNSEEN.sub("", r["text"]), re.S)
        who = re.sub(r"^~\s*", "", tidy(m.group(1))) if m else ""                    # "~": somebody without a contact chose this name
        if who.count('"') % 2 or who.count("“") != who.count("”"):
            who = ""                                         # a notice: Pat changed the subject to "Kiln: news"
        out.append([(d.year, d.month, d.day, clock(r["hour"], r["word"]), r["minute"], r["second"]), who, m and m.group(2) or "", False])
    for m in out:
        m[2], m[3] = said(m[2])
        if m[3] and (m[2].startswith(m[1]) or NOTES.match(m[2])):
            m[2] = ""
    return [tuple(m) for m in out if m[1] and m[2]]


class Exported:
    """One file: day -> [(seconds, number, who, text, own)], everybody in it, and who surely wrote something."""

    def __init__(self, rows, day):
        self.days = {d: list(g) for d, g in itertools.groupby(rows, key=lambda r: day(r[0]))}
        self.people, self.wrote = list(dict.fromkeys(r[2] for r in rows)), {r[2] for r in rows if not r[4]}


class Chats(dict):
    """The chats, and what exports hold of them: day -> {chat: (messages, sender -> name to show, sender of notices or None)}"""

    def __init__(self):
        super().__init__()
        self.phone = {}

    def told(self, day):
        """(seconds, chat, message number, who, text) of one day, by time"""
        return sorted(((at, chat, ("export", n), shown[who], text) for chat, (rows, shown, notices) in self.phone.get(day, {}).items()
                       for at, n, who, text, own in rows if not (own and who == notices)), key=lambda m: m[0])


class WhatsApp(ChatDays):
    NAME, TITLE, TYPES = "whatsapp", "WhatsApp", ["conversation"]
    ABOUT = "WhatsApp chats on this Mac or exported on a phone: one record per chat and day."
    OPTIONS = {"db": "~/Library/Group Containers/group.net.whatsapp.WhatsApp.shared/ChatStorage.sqlite",
               "contacts": "~/Library/Application Support/AddressBook", "exports": [], "me": [], "date_order": ""}
    PAUSE = 3600
    SUGGEST = {"by_date": True, "demote": UNANSWERED}

    def setup(self):
        super().setup()
        for o in ("exports", "me"):
            v = [self.o[o]] if isinstance(self.o[o], str) and self.o[o] else self.o[o] or []
            if not isinstance(v, (list, tuple)) or not all(isinstance(x, str) and x.strip() for x in v):
                raise OptionError("%s must be a list of %s" % (o, "files or folders" if o == "exports" else "names"))
            setattr(self, o, list(v))
        if self.o["date_order"] not in ("", "dmy", "mdy"):
            raise OptionError('date_order is "dmy" (day first) or "mdy" (month first)')
        if not self.o["db"] and not self.exports:
            raise OptionError("give db, exports, or both")
        self.people = People(self.o["contacts"]) if self.o["contacts"] else None
        self.files = Files()

    def open(self):
        if not self.o["db"]:
            return sqlite3.connect(":memory:")
        try:
            return readonly(self.o["db"], "the WhatsApp database")
        except FileNotFoundError as e:
            raise FileNotFoundError('%s (without WhatsApp for Mac, set db to "" and give exports)' % e) from None

    # -- the Mac

    def _names(self, c):
        """(address -> name, address -> phone number, phone number -> name)"""
        lids = hidden_numbers(Path(self.o["db"]).expanduser().parent) if self.o["db"] else {}

        def number(jid):
            user, _, host = str(jid or "").partition("@")
            user = user.split(":")[0]
            return "+" + user if host == "s.whatsapp.net" and user.isdigit() else lids.get(user) if host == "lid" else None
        # an export names people as the phone's contacts do: to leave out a number, its name has to be known
        book = self.people.lookup(strict=bool(self.skip if self.exports else self.skip.by_name())) if self.people else lambda _h: None
        chosen = {}              # what people call themselves
        if columns(c, "ZWAPROFILEPUSHNAME"):
            chosen = {r[0]: tidy(r[1]) for r in c.execute("SELECT ZJID, ZPUSHNAME FROM ZWAPROFILEPUSHNAME WHERE ZPUSHNAME > ''")}
        return (lambda jid: book(number(jid)) or chosen.get(jid)), number, book

    def _members(self, c):
        """member number -> (chat, address, name in the group)"""
        have = columns(c, "ZWAGROUPMEMBER")
        return {r["Z_PK"]: (r["ZCHATSESSION"], r["ZMEMBERJID"], tidy(r["ZCONTACTNAME"]) or tidy(r["ZFIRSTNAME"])) for r in c.execute(
            "SELECT g.Z_PK, %s FROM ZWAGROUPMEMBER g" % pick(have, "g", "ZCHATSESSION", "ZMEMBERJID", "ZCONTACTNAME", "ZFIRSTNAME"))} if have else {}

    def chats(self, c):
        (name, number, book), inside, out, names, on_mac, known = self._names(c), {}, Chats(), set(), [], {}
        for chat, jid, own in self._members(c).values():
            inside.setdefault(chat, []).extend([own, name(jid), number(jid)])
            self._acquaint(known, own, name(jid), number(jid))
        for r in c.execute("SELECT s.Z_PK, %s FROM ZWACHATSESSION s" % pick(
                columns(c, "ZWACHATSESSION"), "s", "ZSESSIONTYPE", "ZCONTACTJID", "ZPARTNERNAME", "ZREMOVED")) if self.o["db"] else ():
            jid = r["ZCONTACTJID"]
            every = [tidy(r["ZPARTNERNAME"]), name(jid), number(jid), *(inside.get(r["Z_PK"], []) if r["ZSESSIONTYPE"] == GROUP else [])]
            names.update(every)
            if r["ZSESSIONTYPE"] in (PRIVATE, GROUP):
                on_mac.append((r["Z_PK"], r["ZSESSIONTYPE"], every))
                if r["ZSESSIONTYPE"] == PRIVATE:
                    self._acquaint(known, *every)
            if r["ZSESSIONTYPE"] not in (PRIVATE, GROUP) or r["ZREMOVED"] or not jid or self.skip.hit(*every):
                continue
            title = every[0] if r["ZSESSIONTYPE"] == GROUP else every[1] or every[0]
            out[r["Z_PK"]] = (every[2] or jid, title or every[2] or "(no name)", every)
        if self.exports:
            self._add_exports(out, names, on_mac, known, book)
        return out, names

    @staticmethod
    def _acquaint(known, *values):
        """known: a name -> all names and numbers of whoever has it"""
        for v in values:
            if v:
                known.setdefault(same(v), set()).update(x for x in values if x)

    def _mac(self, c, chats, begin):
        if not self.o["db"]:
            return
        (name, number, _book), members = self._names(c), self._members(c)
        for r in c.execute(
                "SELECT m.Z_PK AS n, m.ZMESSAGEDATE AS at, m.ZCHATSESSION AS chat, m.ZISFROMME AS mine, m.ZMESSAGETYPE AS kind, m.ZTEXT AS text, "
                "m.ZGROUPMEMBER AS member, i.ZTITLE AS caption, s.ZSESSIONTYPE AS sort FROM ZWAMESSAGE m "
                "JOIN ZWACHATSESSION s ON s.Z_PK = m.ZCHATSESSION LEFT JOIN ZWAMEDIAITEM i ON i.Z_PK = m.ZMEDIAITEM "
                "WHERE m.ZMESSAGEDATE >= ? ORDER BY m.ZMESSAGEDATE, m.Z_PK", (begin - APPLE if begin else 0,)):
            if r["chat"] not in chats or r["kind"] in NOTICE:
                continue
            text = tidy(r["text"])
            if r["kind"] in MEDIA:
                text = tidy("[%s] %s" % (MEDIA[r["kind"]], text or tidy(r["caption"])))
            if not text:
                continue
            if r["mine"]:
                who = "me"
            elif r["sort"] == GROUP:
                _chat, jid, own = members.get(r["member"], (None, None, None))
                who = name(jid) or own or number(jid) or "someone"
            else:
                who = chats[r["chat"]][1]
            yield r["at"] + APPLE, r["chat"], r["n"], who, text

    # -- the exports

    def _found(self, trouble):
        """(file, name inside it or None, the name that tells whose chat it is) for every text file that may be one"""
        for p in (Path(p).expanduser() for p in self.exports):
            if not p.exists():
                raise FileNotFoundError("one of the exports is not there")
            for f in sorted(p.rglob("*")) if p.is_dir() else [p]:
                if f.name.startswith("._") or "__MACOSX" in f.parts or not f.is_file():
                    continue
                if f.suffix.lower() == ".txt":
                    yield f, None, f.stem if f.stem != "_chat" else f.parent.name if "whatsapp" in f.parent.name.casefold() else ""
                elif f.suffix.lower() == ".zip":
                    try:
                        with zipfile.ZipFile(f) as z:
                            inside = [PurePosixPath(n) for n in z.namelist() if re.search(r"(?i)(?:^|/)(?:_chat|[^/]*whatsapp[^/]*)\.txt$", n) and "__MACOSX" not in n]
                    except (zipfile.BadZipFile, OSError):    # perhaps still on its way here
                        trouble.append(f)
                        continue
                    for n in inside:
                        around = n.parent.name if "whatsapp" in n.parent.name.casefold() else f.stem
                        yield f, str(n), n.stem if n.stem != "_chat" else around
                    if not inside and self._meant(f):        # it is counted among those that can't be read
                        yield f, None, f.stem

    def _meant(self, f):
        """Whether this file was given as an export, and is not just another one in a folder."""
        return "whatsapp" in f.name.casefold() or f.name == "_chat.txt" or f in [Path(p).expanduser() for p in self.exports]

    def _read(self, f, inside):
        """What one file holds, None for another kind of file, or a word that says why it can't be read."""
        try:
            if inside:
                with zipfile.ZipFile(f) as z:
                    raw = z.read(inside)
            else:
                with open(f, "rb") as h:
                    raw = h.read(4096)                       # a folder can hold large files that are something else
                    lines = raw.decode("utf-8-sig", "replace").split("\n")
                    if not is_export(next((x for x in lines if tidy(x)), "")):
                        return None
                    raw += h.read()
            got = read_export(raw.decode("utf-8-sig", "replace"), self.o["date_order"])
        except Unreadable as e:
            return str(e)
        except (RuntimeError, NotImplementedError):          # a zip with a password
            return "file"
        rows, last = [], 0
        for n, (t, who, text, own) in enumerate(got or ()):
            at = datetime(*t, tzinfo=self.zone).timestamp()
            if at < last:                                    # in the night when an hour comes twice, the second one
                late = datetime(*t, tzinfo=self.zone, fold=1).timestamp()
                at = late if late >= last else at
            last = at
            rows.append((at, n, who, text, own))
        return None if got is None else Exported(sorted(rows), self.day)

    def _exported(self, trouble):
        """[(name of the chat or "", what the file holds)], and how many files could not be read, by reason"""
        out, bad, there = [], Counter(), []
        for f, inside, label in self._found(trouble):
            there.append(f)
            try:
                got = self.files.read(f, lambda p, n=inside: self._read(p, n), inside or "")
            except (OSError, zipfile.BadZipFile):
                trouble.append(f)
                continue
            if isinstance(got, str) or got is None and (inside or self._meant(f)):
                bad[got or "file"] += 1
            elif got and got.days:
                out.append((self._chat_name(label, got.people), got))
        self.files.only(there)
        return out, bad

    @staticmethod
    def _chat_name(label, people):
        """The chat's name out of the file's: "WhatsApp Chat with Pat Testley (1)", in the phone's language."""
        label = re.sub(r"\s?\(\d+\)$", "", label if " " in label else label.replace("_", " "))
        m = CHAT_WITH.match(label)
        if m or "whatsapp" not in label.casefold():
            return tidy(label[m.end():] if m else label)
        inside = " %s " % same(label)
        return max((p for p in people if " %s " % same(p) in inside), key=len, default="")

    def _add_exports(self, out, names, on_mac, known, book):
        """Each exported chat goes to the same chat on the Mac, or becomes one of its own."""
        got, me = [], {same(n) for n in self.me}
        for name, file in self._exported([])[0]:
            if NUMBER.fullmatch(name):
                name = book(name) or name
            who = {p: (book(p) if NUMBER.fullmatch(p) else None) or p for p in file.people}
            wrote = {same(who[p]) for p in file.wrote}
            got.append((name, file, who, wrote))
            if same(name) in wrote and len(wrote) == 2:      # a chat with one person: the other one is me
                me |= wrote - {same(name)}
        if self.skip and self.people:
            for handle, name in self.people.book().items():
                self._acquaint(known, name, handle)
        for name, file, who, wrote in got:
            others = [n for n in dict.fromkeys(who.values()) if same(n) not in me]
            name = name or ", ".join(sorted(others)[:6]) or "(no name)"
            rest = wrote - {same(name)}
            one = same(name) in wrote and (len(rest) < 2 or rest <= me)
            group = not one and len(wrote - me) > 1          # neither: too few people wrote to tell
            like = [x for x in on_mac if same(name) in {same(v) for v in x[2][:3] if v} and (x[1] == GROUP if group else x[1] == PRIVATE if one else True)]
            every = [name, *others, *(v for x in like for v in x[2])]
            every += [v for n in (name, *others) for v in known.get(same(n), ())]
            names.update(every)
            if self.skip.hit(*every):
                continue
            if len(like) == 1 and like[0][0] in out:
                chat = like[0][0]
            else:
                chat = "export:" + same(name)
                out.setdefault(chat, (chat, name, every))
            shown = {p: "me" if same(n) in me else out[chat][1] if one and same(n) == same(name) else n for p, n in who.items()}
            notices = None if one else next((p for p, n in who.items() if same(n) == same(name)), None)      # an iPhone: under the group's name
            for day, rows in file.days.items():              # the same chat, exported twice: the fuller day
                if len(rows) >= len(out.phone.setdefault(day, {}).get(chat, ((),))[0]):
                    out.phone[day][chat] = (rows, shown, notices)

    # -- both

    def walk(self, after, trouble):
        if self.exports:
            self._exported(trouble)                          # what can't be read just now makes the list a partial one
        yield from super().walk(after, trouble)

    def messages(self, c, chats, begin):
        """The Mac's messages, and those from exports on days that the Mac doesn't have. On the first day that it has of a
        chat, what was said before its first message comes from the export."""
        mac = self._mac(c, chats, begin)
        if not chats.phone:
            yield from mac
            return
        first = {r[0]: (r[1] + APPLE) // 60 * 60 for r in c.execute(
            "SELECT ZCHATSESSION, min(ZMESSAGEDATE) FROM ZWAMESSAGE WHERE ZMESSAGEDATE > 0 AND (ZTEXT > '' AND ZMESSAGETYPE NOT IN (%s) OR ZMESSAGETYPE IN (%s)) "
            "GROUP BY 1" % (",".join(map(str, NOTICE)), ",".join(map(str, MEDIA))))} if self.o["db"] else {}
        early = self.day(begin) if begin else ""
        days = heapq.merge(((day, list(rows)) for day, rows in itertools.groupby(mac, key=lambda m: self.day(m[0]))),
                           ((day, []) for day in sorted(chats.phone) if day >= early), key=lambda d: d[0])
        for day, both in itertools.groupby(days, key=lambda d: d[0]):
            rows = [m for _day, part in both for m in part]
            have = {m[1] for m in rows}
            yield from heapq.merge(rows, (m for m in chats.told(day) if m[1] not in have or m[0] < first[m[1]]), key=lambda m: m[0])

    def last(self, c, chats):
        got = [r[1] + APPLE for r in c.execute("SELECT ZCHATSESSION, max(ZMESSAGEDATE) FROM ZWAMESSAGE GROUP BY 1")
               if r[0] in chats and r[1]] if self.o["db"] else []
        return max(got + [m[0] for m in chats.told(max(chats.phone, default=""))[-1:]], default=None)

    def newest(self):
        day, note = super().newest()
        bad = self._exported([])[1] if self.exports else {}
        notes = [note, *("%d of the exports left out: %s" % (bad[k], why) for k, why in (
            ("order", "whether the day or the month comes first can't be told, say it with date_order"),
            ("clock", "the way the times are written is not known"), ("file", "not an exported chat, or one that can't be opened")) if bad.get(k))]
        return day, "; ".join(n for n in notes if n)

    def coverage(self):
        """From which day on, and how many messages are from somebody without a name."""
        first, unnamed = None, 0
        with closing(self.open()) as c:
            for at, _chat, _n, who, _text in self.messages(c, self.chats(c)[0], self.begins(self.o["start"]) if self.o["start"] else 0):
                first, unnamed = first or at, unnamed + (who in ("someone", "(no name)") or bool(NUMBER.fullmatch(who)))
        return {"from": self.day(first) if first else None, "unnamed": unnamed}


def connector(options):
    return WhatsApp(options)


if __name__ == "__main__":
    sys.exit(run(connector, __doc__.splitlines()[0]))
