"""FTP reply parsing (RFC 959).

A reply is one line ``<code><sep><text>`` where ``sep`` is a space for the
final line of a reply and a dash for a continuation line.  Multiline replies
(``211-...`` / ``211 End``) have arbitrary middle lines that do not carry a
code at all, so only the first line is strictly parsed; the reply ends at
the first line starting with the same code followed by a space.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field


class FTPError(Exception):
    """An error reply from the server, or a protocol violation."""

    def __init__(self, message: str, code: int | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass
class Reply:
    code: int
    text: str
    lines: list[str] = field(default_factory=list)

    @property
    def is_positive_preliminary(self) -> bool:
        return 100 <= self.code < 200

    @property
    def is_positive_completion(self) -> bool:
        return 200 <= self.code < 300

    @property
    def is_positive_intermediate(self) -> bool:
        return 300 <= self.code < 400

    @property
    def is_transient_negative(self) -> bool:
        return 400 <= self.code < 500

    @property
    def is_permanent_negative(self) -> bool:
        return 500 <= self.code < 600


_REPLY_LINE = re.compile(r"^(\d{3})([ -])(.*)$")
_FINAL_LINE = re.compile(r"^(\d{3}) (.*)$")
_PASV = re.compile(r"\((\d+),(\d+),(\d+),(\d+),(\d+),(\d+)\)")
_EPSV = re.compile(r"\(\|\|\|(\d+)\|\)")


def parse_reply_line(line: str) -> tuple[int, bool, str]:
    """Parse one reply line into ``(code, is_continuation, text)``.

    Raises :class:`FTPError` on a malformed line.
    """
    match = _REPLY_LINE.match(line)
    if not match:
        raise FTPError(f"Malformed FTP reply line: {line!r}")
    return int(match.group(1)), match.group(2) == "-", match.group(3)


def read_reply(reader) -> Reply:
    """Read one (possibly multiline) reply from a binary line reader.

    ``reader`` must offer ``readline()`` returning ``bytes`` — typically the
    buffered reader from ``socket.makefile("rb")``.
    """
    lines: list[str] = []
    code: int | None = None
    while True:
        raw = reader.readline()
        if not raw:
            raise FTPError("Connection closed while waiting for a reply")
        line = raw.decode("utf-8", "replace").rstrip("\r\n")
        if code is None:
            line_code, multiline, text = parse_reply_line(line)
            code = line_code
            lines.append(text)
            if not multiline:
                return Reply(code=code, text=text, lines=lines)
            continue
        final = _FINAL_LINE.match(line)
        if final and int(final.group(1)) == code:
            lines.append(final.group(2))
            return Reply(code=code, text="\n".join(lines), lines=lines)
        lines.append(line)


def parse_pasv(text: str) -> tuple[str, int]:
    """Parse a ``227`` PASV reply into ``(host, port)``.

    >>> parse_pasv("Entering Passive Mode (192,168,1,10,195,80).")
    ('192.168.1.10', 50000)
    """
    match = _PASV.search(text)
    if not match:
        raise FTPError(f"Cannot parse PASV reply: {text!r}")
    numbers = [int(group) for group in match.groups()]
    host = ".".join(str(n) for n in numbers[:4])
    return host, numbers[4] * 256 + numbers[5]


def parse_epsv(text: str) -> int:
    """Parse a ``229`` EPSV reply into a port number.

    >>> parse_epsv("Entering Extended Passive Mode (|||6446|)")
    6446
    """
    match = _EPSV.search(text)
    if not match:
        raise FTPError(f"Cannot parse EPSV reply: {text!r}")
    return int(match.group(1))
