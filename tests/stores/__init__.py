"""Made-up stores for the tests, with the tables and columns that the connectors read.

Nobody here is real. Numbers are from the range set aside for fiction (555-0100 to 555-0199), addresses from example.com.

This file holds what they share. Each connector has a module of its own beside it, named like the connector:

    options(folder, book)     builds the store in `folder` and returns the connector's options. `book` is the folder of
                              made-up contacts. Rows can be added at any time; the rows that are here are used by tests of
                              what all connectors do together, so leave them
    questions(folder, book)   optional: the same for the store that tests/questions/<name>.json asks about, when that has
                              to be a larger one
    THEMES                    optional: words that mean about the same, for the stand-in model of the tests with Chronicle,
                              such as (("invoice", "bill"),)
"""
import importlib
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

CONNECTORS = Path(__file__).resolve().parents[2] / "connectors"
APPLE = 978307200
PAT, ROBIN, KIM, SPAMMER = "+12025550101", "+12025550102", "+12025550103", "+12025550199"


def at(text) -> float:
    """Seconds since 1970 of a time in UTC, such as "2026-01-02 09:00"."""
    return datetime.fromisoformat(text).replace(tzinfo=timezone.utc).timestamp()


def make(path, script, rows=()):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(path)
    c.executescript(script)
    for sql, values in rows:
        c.executemany(sql, values)
    c.commit()
    c.close()
    return str(path)


def run_sql(path, sql, values=()):
    c = sqlite3.connect(path)
    c.execute(sql, values)
    c.commit()
    c.close()


def contacts(folder):
    make(Path(folder) / "Sources" / "A" / "AddressBook-v22.abcddb",
         "CREATE TABLE ZABCDRECORD(Z_PK INTEGER PRIMARY KEY, ZFIRSTNAME, ZLASTNAME, ZORGANIZATION, ZNICKNAME);"
         "CREATE TABLE ZABCDPHONENUMBER(Z_PK INTEGER PRIMARY KEY, ZOWNER, ZFULLNUMBER);"
         "CREATE TABLE ZABCDEMAILADDRESS(Z_PK INTEGER PRIMARY KEY, ZOWNER, ZADDRESS);",
         [("INSERT INTO ZABCDRECORD VALUES(?,?,?,?,?)", [(1, "Pat", "Testley", None, None), (2, "Robin", "Samplewood", None, None),
                                                        (3, None, None, "Fakeville Kiln Works", None)]),
          ("INSERT INTO ZABCDPHONENUMBER(ZOWNER, ZFULLNUMBER) VALUES(?,?)", [(1, "(202) 555-0101"), (2, "202-555-0102")]),
          ("INSERT INTO ZABCDEMAILADDRESS(ZOWNER, ZADDRESS) VALUES(?,?)", [(1, "Pat@Example.com")])])
    return str(folder)


def names():
    """Every connector there is: the files in the folder say so, no list has to be kept."""
    return sorted(p.name[:-len("_connector.py")] for p in CONNECTORS.glob("*_connector.py"))


def of(name):
    return importlib.import_module("stores." + name)


def everything(folder):
    """{connector: options}, with each store in a folder of its own."""
    book = contacts(Path(folder) / "contacts")
    return {name: of(name).options(Path(folder) / name, book) for name in names()}
