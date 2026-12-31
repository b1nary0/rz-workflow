"""The line for an exclusive command that waits (commands.py): first come, first served, on this machine.

A place is a row in a small SQLite file, numbered in the order they asked, and a lock that its process holds for as long
as it waits. However that process ends, its lock ends with it, and whoever looks next removes the row. So nobody has to
leave the line properly, and nobody waits behind one that's gone. It works the same on Windows and Linux.
"""
from __future__ import annotations

import contextlib
import sqlite3
from pathlib import Path

from . import Problem


def locked(file: Path) -> sqlite3.Connection | None:
    """The file's lock, held until the connection is closed. None if somebody else has it."""
    connection = sqlite3.connect(file, timeout=0, isolation_level=None)
    try:
        connection.execute("BEGIN IMMEDIATE")
        return connection
    except sqlite3.OperationalError as error:
        connection.close()
        if "locked" not in str(error):
            raise Problem(f"can't use the lock {file}: {error}")
        return None


class Place:
    """This process's place in the line, from entering to leaving."""

    def __init__(self, folder: Path, owner: str):
        self.folder, self.owner = folder, owner
        self.number, self.lock = 0, None

    @contextlib.contextmanager
    def line(self):
        """The line itself, for one change or look at a time. Nothing slow happens inside."""
        self.folder.mkdir(parents=True, exist_ok=True)
        with contextlib.closing(sqlite3.connect(self.folder / "line.db", timeout=20, isolation_level=None)) as db:
            try:
                db.execute("BEGIN IMMEDIATE")
                # AUTOINCREMENT: a number is never given out twice, so a later one always asked later
                db.execute("CREATE TABLE IF NOT EXISTS places (number INTEGER PRIMARY KEY AUTOINCREMENT, "
                           "owner TEXT NOT NULL, waits_for TEXT NOT NULL DEFAULT '')")
                yield db
                db.execute("COMMIT")
            except sqlite3.Error as error:
                raise Problem(f"can't use the line in {self.folder}: {error}")

    def file(self, number: int) -> Path:
        return self.folder / f"{number}.lock"

    def remove(self, db, number: int) -> None:
        db.execute("DELETE FROM places WHERE number = ?", (number,))
        for file in (self.file(number), self.folder / f"{number}.lock-journal"):
            file.unlink(missing_ok=True)

    def others(self, db) -> list[tuple]:
        """(number, owner, what it waits for) of everybody else still waiting, in order."""
        found = []
        for number, owner, waits_for in db.execute("SELECT number, owner, waits_for FROM places ORDER BY number").fetchall():
            if number == self.number:
                continue
            lock = locked(self.file(number))
            if lock is None:
                found.append((number, owner, waits_for))
            else:       # its process has ended
                lock.close()
                self.remove(db, number)
        return found

    def __enter__(self) -> Place:
        with self.line() as db:
            if any(owner == self.owner for _, owner, _ in self.others(db)):
                raise Problem(f"{self.owner} is already waiting in line. Let that command finish, or stop it first.")
            self.number = db.execute("INSERT INTO places (owner) VALUES (?)", (self.owner,)).lastrowid
            self.lock = locked(self.file(self.number))
        return self

    def __exit__(self, *_) -> None:
        self.leave()

    def leave(self) -> None:
        if self.lock is None:
            return
        with self.line() as db:
            self.lock.close()
            self.lock = None
            self.remove(db, self.number)

    def ahead(self) -> tuple[list[str], str]:
        """The owners in front, first one first, and what that first one is waiting for."""
        with self.line() as db:
            found = [(owner, waits_for) for number, owner, waits_for in self.others(db) if number < self.number]
        return [owner for owner, _ in found], found[0][1] if found else ""

    def say(self, waits_for: str) -> None:
        """What the first in line waits for, so that the ones behind it can say it too."""
        with self.line() as db:
            db.execute("UPDATE places SET waits_for = ? WHERE number = ?", (waits_for, self.number))
