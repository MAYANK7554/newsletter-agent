"""The subscriber list: a CSV file with ``name`` and ``email`` columns."""

import csv
import os
import re
import tempfile
from pathlib import Path

from ..errors import AgentError

EMAIL = re.compile(r"[^@\s,;<>\"]+@[^@\s,;<>\"]+\.[^@\s,;<>\".]+")
FIELDS = ["name", "email"]


def read_subscribers(path: Path) -> list[dict[str, str]]:
    """Return everyone on the list, skipping blanks and duplicates. No file means no one."""
    try:
        with path.open(newline="", encoding="utf-8-sig") as file:
            rows = list(csv.DictReader(file))
    except FileNotFoundError:
        return []
    unique: dict[str, dict[str, str]] = {}
    for row in rows:
        email = (row.get("email") or "").strip()
        if "@" in email:
            name = (row.get("name") or "").strip()
            unique.setdefault(email.lower(), {"name": name, "email": email})
    return list(unique.values())


def require_subscribers(path: Path) -> list[dict[str, str]]:
    """Like ``read_subscribers``, but an empty list is an error."""
    if people := read_subscribers(path):
        return people
    raise AgentError(f"There are no subscribers in {path}. Add at least one first.")


def add_subscriber(path: Path, name: str, email: str) -> None:
    name, email = " ".join(name.split()), email.strip()
    if not EMAIL.fullmatch(email):
        raise AgentError("Enter a full email address, such as asha@example.com.")
    people = read_subscribers(path)
    if any(person["email"].lower() == email.lower() for person in people):
        raise AgentError(f"{email} is already on the list.")
    _write(path, [*people, {"name": name, "email": email}])


def remove_subscriber(path: Path, email: str) -> bool:
    """Remove one person. Returns False if they were not on the list."""
    people = read_subscribers(path)
    kept = [person for person in people if person["email"].lower() != email.strip().lower()]
    if len(kept) == len(people):
        return False
    _write(path, kept)
    return True


def _write(path: Path, people: list[dict[str, str]]) -> None:
    """Replace the file in one step, so a crash can't leave half a list."""
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    with os.fdopen(handle, "w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, FIELDS)
        writer.writeheader()
        writer.writerows(people)
    os.replace(temporary, path)
