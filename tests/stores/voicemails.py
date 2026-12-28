"""A made-up voicemail store."""
import plistlib
import uuid

from stores import APPLE, KIM, PAT, ROBIN, SPAMMER, at, make, run_sql

STUDIO, DENTIST, STRANGER = "+12025550170", "+12025550171", "+12025550172"      # in no address book
THEMES = (("pottery",),)
PHONE = "com.apple.coretelephony"


def whole(text):
    """A transcript as one object, as Apple archives it."""
    U = plistlib.UID
    return plistlib.dumps({"$version": 100000, "$archiver": "NSKeyedArchiver", "$top": {"root": U(1)}, "$objects": [
        "$null", {"transcriptionString": U(2), "confidence": 0.9, "$class": U(3)}, text, {"$classname": "VMVoicemailTranscript"}]}, fmt=plistlib.FMT_BINARY)


def pieces(*texts):
    """A transcript as a list of pieces."""
    U, n = plistlib.UID, len(texts)
    return plistlib.dumps({"$version": 100000, "$archiver": "NSKeyedArchiver", "$top": {"root": U(1)}, "$objects": [
        "$null", {"NS.objects": [U(2 + i) for i in range(n)], "$class": U(2 + 2 * n)}, *({"text": U(2 + n + i), "confidence": 0.8} for i in range(n)),
        *texts, {"$classname": "NSArray"}]}, fmt=plistlib.FMT_BINARY)


def build(path):
    rows = [  # number, time, deleted, length, from, box, newer box, provider, transcript
        (1, "2026-01-02 09:00", None, 21.4, PAT, 2, 0, "com.apple.coretelephony", pieces("Hi, the glaze", "has arrived.")),
        (2, "2026-01-03 09:00", None, 9.0, KIM, 2, 0, "com.apple.coretelephony", whole("Your book on heather honey is ready")),
        (3, "2026-01-03 10:00", None, 3.0, SPAMMER, 1, -1, "com.apple.coretelephony", whole("You have won a yacht")),
        (4, "2026-01-03 11:00", "2026-01-04 09:00", 5.0, "", 2, -1, "com.apple.coretelephony", None),
        (5, "2026-01-05 09:00", None, 2.0, PAT, 0, None, "com.apple.telephonyutilities.callservicesd.FaceTimeProvider", None),
        (6, "2026-01-05 10:00", None, 2.0, PAT, 2, -1, "com.apple.coretelephony", whole("deleted on the phone"))]
    return make(path, "CREATE TABLE ZSTOREDMESSAGE(Z_PK INTEGER PRIMARY KEY, ZDATECREATED, ZDATEDELETED, ZDATEMODIFIED, ZDURATION, ZFROM, ZMAILBOXTYPE,"
                " ZMAILBOXTYPEV2, ZPROVIDER, ZTRANSCRIPT BLOB, ZRECORDUUID BLOB);",
                [("INSERT INTO ZSTOREDMESSAGE VALUES(?,?,?,?,?,?,?,?,?,?,?)", [
                    (r[0], at(r[1]) - APPLE, at(r[2]) - APPLE if r[2] else None, None, *r[3:], uuid.uuid5(uuid.NAMESPACE_DNS, str(r[0])).bytes) for r in rows])])


def options(folder, book):
    return {"db": build(folder / "vm.sqlitedb"), "contacts": book}


def uid(number):
    """The id that the connector gives the voicemail with this number."""
    return uuid.uuid5(uuid.NAMESPACE_DNS, str(number)).hex


def leave(db, number, when, who, words, seconds=20.0, box=0, provider=PHONE):
    """One more voicemail. Without words, Apple has not written the transcript yet."""
    run_sql(db, "INSERT INTO ZSTOREDMESSAGE VALUES(?,?,?,?,?,?,?,?,?,?,?)", (
        number, at(when) - APPLE, None, None, seconds, who, 2, box, provider, whole(words) if words else None, bytes.fromhex(uid(number))))


def clear(db, *numbers):
    """What the Mac leaves of a voicemail that was deleted: a row without the number and the words."""
    for n in numbers:
        run_sql(db, "UPDATE ZSTOREDMESSAGE SET ZDATEDELETED = 800000000, ZFROM = NULL, ZTRANSCRIPT = NULL, ZMAILBOXTYPE = 2, ZMAILBOXTYPEV2 = -1 WHERE Z_PK = ?", (n,))


def questions(folder, book):
    """The same store with more voicemails in it, most of them from numbers without a name."""
    o = options(folder, book)
    for row in [
            (20, "2026-01-12 08:15", STUDIO, "Hello, this is the pottery studio about your order. The two blue bowls came out of the kiln and you can pick them up any day before six."),
            (21, "2026-01-14 17:00", DENTIST, "Hi, this is Dr. Mockford's office, calling to move your cleaning from Thursday to Friday at 9:30. Please call us back."),
            (22, "2026-01-20 18:30", PAT, "Hey, it's me. I found the ladder in the shed, so you don't need to bring yours on Saturday."),
            (23, "2026-01-23 09:10", STRANGER, "We have been trying to reach you about the warranty of your car. Press one now to renew it."),
            (24, "2026-01-27 12:40", ROBIN, "It's Robin. The train is late, start without me."),
            (25, "2026-02-03 16:45", PAT, "Call me when you get this, it is about the roof."),
            (26, "2026-02-05 11:00", STRANGER, None),
            (27, "2026-02-06 10:20", STUDIO, "The pottery studio again. We close early on Friday, and your third cup has a crack, so we are making a new one."),
            (28, "2026-02-09 07:55", STRANGER, "Good morning, the gate code for the delivery is 4 8 2 1, thank you.")]:
        leave(o["db"], *row)
    return o
