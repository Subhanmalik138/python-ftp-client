"""A small, dependency-free FTP client speaking raw RFC 959 over sockets.

Design notes:

* Only passive data connections are used. Active mode (``PORT``) requires
  the server to connect back to the client, which breaks behind NAT and
  firewalls; passive mode is what every modern client defaults to.
* The control connection is read through a buffered binary reader so
  multiline replies are handled exactly once, in :mod:`ftpclient.reply`.
* Transfers always run in binary mode (``TYPE I``); the data connection is
  opened *before* the transfer command is sent, per the RFC.
* ``socket_factory`` is an injection seam (``(address, timeout) -> socket``)
  so tests can substitute a fake transport; production code passes nothing
  and gets :func:`socket.create_connection`.
"""

from __future__ import annotations

import io
import os
import socket
from typing import BinaryIO, Callable, Iterable, Iterator, Optional

from .listing import Entry, parse_listing
from .reply import FTPError, Reply, parse_epsv, parse_pasv, read_reply

ProgressCallback = Callable[[int, Optional[int]], None]

DEFAULT_PORT = 21
BUFFER_SIZE = 65536


class FTPClient:
    """A single FTP session: one control connection, passive data transfers."""

    def __init__(
        self,
        host: str,
        port: int = DEFAULT_PORT,
        timeout: float = 30.0,
        encoding: str = "utf-8",
        user: str = "anonymous",
        password: str = "anonymous@",
        socket_factory: Callable | None = None,
    ) -> None:
        self.host = host
        self.port = port
        self.timeout = timeout
        self.encoding = encoding
        self.user = user
        self.password = password
        self._socket_factory = socket_factory or socket.create_connection
        self._control: socket.socket | None = None
        self._reader: BinaryIO | None = None
        self._features: set[str] | None = None

    # -- connection lifecycle -------------------------------------------------

    def connect(self) -> Reply:
        """Open the control connection and log in. Returns the greeting."""
        if self._control is not None:
            raise FTPError("Already connected")
        self._control = self._socket_factory((self.host, self.port),
                                             self.timeout)
        self._control.settimeout(self.timeout)
        self._reader = self._control.makefile("rb")
        greeting = self._read()
        if greeting.code != 220:
            raise FTPError(f"Unexpected greeting: {greeting.text}",
                           greeting.code)
        reply = self._command(f"USER {self.user}", 230, 331)
        if reply.code == 331:
            self._command(f"PASS {self.password}", 230)
        self._ensure_binary()
        return greeting

    def quit(self) -> None:
        """Say goodbye and close the control connection (best effort)."""
        if self._control is None:
            return
        try:
            self._command("QUIT", 221)
        except (FTPError, OSError):
            pass
        finally:
            self.close()

    def close(self) -> None:
        for stream in (self._reader, self._control):
            try:
                if stream is not None:
                    stream.close()
            except OSError:
                pass
        self._reader = None
        self._control = None

    def __enter__(self) -> "FTPClient":
        self.connect()
        return self

    def __exit__(self, *exc) -> None:
        self.quit()

    # -- low-level control connection ------------------------------------------

    def _require_connected(self) -> None:
        if self._control is None or self._reader is None:
            raise FTPError("Not connected — call connect() first")

    def _send(self, command: str) -> None:
        self._require_connected()
        assert self._control is not None
        self._control.sendall((command + "\r\n").encode(self.encoding))

    def _read(self) -> Reply:
        self._require_connected()
        assert self._reader is not None
        return read_reply(self._reader)

    def _command(self, command: str, *expected: int) -> Reply:
        """Send a command and require one of the expected reply codes."""
        self._send(command)
        reply = self._read()
        if expected and reply.code not in expected:
            verb = command.split(None, 1)[0]
            raise FTPError(f"{verb} failed: {reply.text}", reply.code)
        return reply

    def _ensure_binary(self) -> None:
        self._command("TYPE I", 200)

    # -- data connections --------------------------------------------------------

    def _open_data_connection(self) -> socket.socket:
        """Open a passive data connection, falling back PASV -> EPSV."""
        try:
            reply = self._command("PASV", 227)
            data_host, data_port = parse_pasv(reply.text)
        except FTPError:
            reply = self._command("EPSV", 229)
            data_port = parse_epsv(reply.text)
            data_host = self.host
        data_sock = self._socket_factory((data_host, data_port),
                                         self.timeout)
        data_sock.settimeout(self.timeout)
        return data_sock

    def _transfer(
        self,
        commands: list[tuple[str, tuple[int, ...]]],
        handler: Callable[[socket.socket], None],
    ) -> Reply:
        """Run a data-transfer command sequence.

        Each ``(command, expected_codes)`` pair is sent in order and its
        reply checked; the last command must be the transfer command, whose
        preliminary reply (125/150) is read before ``handler`` runs against
        the open data socket. After the handler returns and the data socket
        is closed, the final completion reply (226/250) is read.
        """
        data_sock = self._open_data_connection()
        try:
            for command, expected in commands:
                self._send(command)
                reply = self._read()
                if reply.code not in expected:
                    verb = command.split(None, 1)[0]
                    raise FTPError(f"{verb} failed: {reply.text}",
                                   reply.code)
            handler(data_sock)
        finally:
            try:
                data_sock.close()
            except OSError:
                pass
        final = self._read()
        if final.code not in (226, 250):
            raise FTPError(f"Transfer did not complete: {final.text}",
                           final.code)
        return final

    # -- server information ------------------------------------------------------

    def system(self) -> str:
        """Return the server's ``SYST`` string."""
        return self._command("SYST", 215).text

    def features(self) -> set[str]:
        """Return the server's ``FEAT`` list (cached after the first call)."""
        if self._features is None:
            reply = self._command("FEAT", 211)
            self._features = {
                line.strip().upper()
                for line in reply.lines[1:-1]
                if line.strip()
            }
        return set(self._features)

    def noop(self) -> Reply:
        return self._command("NOOP", 200)

    # -- navigation and file management -------------------------------------------

    def pwd(self) -> str:
        """Return the current working directory (unquoted)."""
        reply = self._command("PWD", 257)
        text = reply.text.strip()
        if text.startswith('"'):
            return text[1:].split('"')[0]
        return text

    def cwd(self, path: str) -> Reply:
        return self._command(f"CWD {path}", 250)

    def cdup(self) -> Reply:
        return self._command("CDUP", 200, 250)

    def mkdir(self, path: str) -> Reply:
        return self._command(f"MKD {path}", 257)

    def rmdir(self, path: str) -> Reply:
        return self._command(f"RMD {path}", 250)

    def delete(self, path: str) -> Reply:
        return self._command(f"DELE {path}", 250)

    def rename(self, source: str, target: str) -> Reply:
        self._command(f"RNFR {source}", 350)
        return self._command(f"RNTO {target}", 250)

    def size(self, path: str) -> int:
        """Return a remote file's size in bytes (``SIZE``)."""
        reply = self._command(f"SIZE {path}", 213)
        return int(reply.text.strip().split()[0])

    # -- listings ------------------------------------------------------------------

    def list(self, path: str = "") -> list[Entry]:
        """List a directory, preferring machine-readable ``MLSD``.

        Falls back to parsing Unix-style ``LIST`` output when the server
        does not advertise MLSD.
        """
        self._ensure_binary()
        use_mlsd = "MLSD" in self.features()
        command = (f"MLSD {path}".rstrip() if use_mlsd
                   else f"LIST {path}".rstrip())
        chunks: list[bytes] = []

        def handler(data_sock: socket.socket) -> None:
            while True:
                chunk = data_sock.recv(BUFFER_SIZE)
                if not chunk:
                    break
                chunks.append(chunk)

        self._transfer([(command, (125, 150))], handler)
        text = b"".join(chunks).decode(self.encoding, "replace")
        return parse_listing(text)

    def walk(self, path: str = "") -> Iterator[tuple[str, list[Entry]]]:
        """Recursively list ``path`` and everything below it.

        Yields ``(directory, entries)`` pairs, depth-first.
        """
        entries = self.list(path)
        yield path or "/", entries
        for entry in entries:
            if entry.kind == "dir":
                child = (f"{path.rstrip('/')}/{entry.name}" if path
                         else f"/{entry.name}")
                yield from self.walk(child)

    # -- transfers -------------------------------------------------------------------

    def download(
        self,
        remote: str,
        local: str,
        resume: bool = False,
        progress: ProgressCallback | None = None,
    ) -> int:
        """Download ``remote`` to ``local``; returns bytes written.

        With ``resume=True`` an existing partial ``local`` file is continued
        with ``REST`` instead of restarted.
        """
        self._ensure_binary()
        offset = 0
        if resume and os.path.exists(local):
            offset = os.path.getsize(local)
        try:
            total: int | None = self.size(remote)
        except FTPError:
            total = None
        commands: list[tuple[str, tuple[int, ...]]] = []
        if offset:
            commands.append((f"REST {offset}", (350,)))
        commands.append((f"RETR {remote}", (125, 150)))
        transferred = offset
        mode = "ab" if offset else "wb"

        def handler(data_sock: socket.socket) -> None:
            nonlocal transferred
            with open(local, mode) as handle:
                while True:
                    chunk = data_sock.recv(BUFFER_SIZE)
                    if not chunk:
                        break
                    handle.write(chunk)
                    transferred += len(chunk)
                    if progress is not None:
                        progress(transferred, total)

        self._transfer(commands, handler)
        return transferred

    def download_bytes(self, remote: str) -> bytes:
        """Download a remote file and return its bytes."""
        buffer = io.BytesIO()

        def handler(data_sock: socket.socket) -> None:
            while True:
                chunk = data_sock.recv(BUFFER_SIZE)
                if not chunk:
                    break
                buffer.write(chunk)

        self._ensure_binary()
        self._transfer([(f"RETR {remote}", (125, 150))], handler)
        return buffer.getvalue()

    def cat(self, remote: str) -> bytes:
        """Download a remote file to memory (``cat``)."""
        return self.download_bytes(remote)

    def upload(
        self,
        local: str,
        remote: str,
        progress: ProgressCallback | None = None,
    ) -> int:
        """Upload ``local`` to ``remote``; returns bytes sent."""
        self._ensure_binary()
        total = os.path.getsize(local)
        transferred = 0

        def handler(data_sock: socket.socket) -> None:
            nonlocal transferred
            with open(local, "rb") as handle:
                while True:
                    chunk = handle.read(BUFFER_SIZE)
                    if not chunk:
                        break
                    data_sock.sendall(chunk)
                    transferred += len(chunk)
                    if progress is not None:
                        progress(transferred, total)

        self._transfer([(f"STOR {remote}", (125, 150))], handler)
        return transferred

    def upload_bytes(self, data: bytes, remote: str) -> int:
        """Upload ``data`` as the remote file ``remote``."""
        def handler(data_sock: socket.socket) -> None:
            data_sock.sendall(data)

        self._ensure_binary()
        self._transfer([(f"STOR {remote}", (125, 150))], handler)
        return len(data)
