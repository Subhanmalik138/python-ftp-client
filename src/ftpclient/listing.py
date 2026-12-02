"""Parsing of FTP directory listings: Unix ``LIST`` and ``MLSD`` (RFC 3659).

Unix ``LIST`` output is not standardised, but the de-facto format produced
by virtually every server is::

    -rw-r--r-- 1 owner group  1234 Jan 02 15:04 report.txt
    drwxr-xr-x 2 owner group  4096 Jan 02  2024 archive
    lrwxrwxrwx 1 owner group     9 Jan 02 15:04 link -> target

The date field is ``HH:MM`` for recent files and a year for older ones.
``MLSD`` is machine-readable: ``type=file;size=123;modify=...; name``.
``parse_listing`` auto-detects the format line by line and skips lines it
cannot understand (e.g. the ``total 12`` header some servers emit).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime

_MONTHS = {
    name: number
    for number, name in enumerate(
        ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
         "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"],
        start=1,
    )
}

_UNIX = re.compile(
    r"^([bcdlps-][rwxst-]{9})\s+(\d+)\s+(\S+)\s+(\S+)\s+(\d+)\s+"
    r"([A-Z][a-z]{2})\s+(\d{1,2})\s+(\d{2}:\d{2}|\d{4})\s+(.*)$"
)


@dataclass
class Entry:
    """One file, directory or link from a directory listing."""

    name: str
    kind: str  # "file" | "dir" | "link" | "other"
    size: int | None = None
    modified: datetime | None = None
    modified_raw: str | None = None
    permissions: str | None = None
    owner: str | None = None
    group: str | None = None
    target: str | None = None  # symlink target, for kind == "link"

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "kind": self.kind,
            "size": self.size,
            "modified": self.modified.isoformat() if self.modified else None,
            "permissions": self.permissions,
            "owner": self.owner,
            "group": self.group,
            "target": self.target,
        }


def _unix_date(month: str, day: str, time_or_year: str) -> datetime | None:
    month_number = _MONTHS.get(month)
    if month_number is None:
        return None
    try:
        day_number = int(day)
        if ":" in time_or_year:
            hour, minute = (int(part) for part in time_or_year.split(":"))
            # Recent files show a time instead of a year: assume this year.
            return datetime(datetime.now().year, month_number,
                            day_number, hour, minute)
        return datetime(int(time_or_year), month_number, day_number)
    except ValueError:
        return None


def parse_unix_line(line: str) -> Entry | None:
    """Parse one Unix-style ``LIST`` line; ``None`` if it does not match."""
    match = _UNIX.match(line)
    if not match:
        return None
    perms, _links, owner, group, size, month, day, time_or_year, name = (
        match.groups()
    )
    first = perms[0]
    kind = {"-": "file", "d": "dir", "l": "link"}.get(first, "other")
    target = None
    if kind == "link" and " -> " in name:
        name, target = name.split(" -> ", 1)
    return Entry(
        name=name,
        kind=kind,
        size=int(size),
        modified=_unix_date(month, day, time_or_year),
        modified_raw=f"{month} {day} {time_or_year}",
        permissions=perms,
        owner=owner,
        group=group,
        target=target,
    )


def parse_mlsd_line(line: str) -> Entry | None:
    """Parse one ``MLSD`` line (``fact;fact; name``); ``None`` on failure."""
    if ";" not in line or " " not in line:
        return None
    facts_part, _, name = line.partition(" ")
    if not name:
        return None
    facts: dict[str, str] = {}
    for fact in facts_part.split(";"):
        if "=" in fact:
            key, _, value = fact.partition("=")
            facts[key.strip().lower()] = value.strip()
    if "type" not in facts:
        return None
    raw_type = facts["type"]
    # Real servers report symlinks as "OS.unix=slink:<target>"; some use
    # plain "link". Normalise both, keeping the target when present.
    lowered = raw_type.lower()
    target = None
    if lowered == "file":
        kind = "file"
    elif lowered == "dir":
        kind = "dir"
    elif lowered == "link" or lowered.startswith("os.unix=slink"):
        kind = "link"
        if ":" in raw_type:
            target = raw_type.split(":", 1)[1]
    else:
        kind = "other"
    size = None
    if facts.get("size", "").isdigit():
        size = int(facts["size"])
    modified = None
    raw_modify = facts.get("modify", "")
    try:
        modified = datetime.strptime(raw_modify[:14], "%Y%m%d%H%M%S")
    except (ValueError, TypeError):
        modified = None
    return Entry(
        name=name,
        kind=kind,
        size=size,
        modified=modified,
        modified_raw=raw_modify or None,
        target=target,
    )


def parse_listing(text: str) -> list[Entry]:
    """Parse a whole listing, auto-detecting Unix vs MLSD per line."""
    entries: list[Entry] = []
    for line in text.splitlines():
        if not line.strip():
            continue
        entry = parse_mlsd_line(line) or parse_unix_line(line)
        if entry is not None:
            entries.append(entry)
    return entries
