"""A tiny in-process FTP server used only by the test suite.

Implements just enough of RFC 959 to exercise the client: USER/PASS,
SYST, FEAT, PWD, CWD, CDUP, MKD, RMD, DELE, RNFR/RNTO, SIZE, TYPE, NOOP,
PASV, LIST, MLSD, RETR, STOR, REST and QUIT, served from a temporary
directory.  The server can be started without MLSD support
(``mlsd=False``) so the client's ``LIST`` fallback is testable too.
"""

from __future__ import annotations

import os
import socket
import socketserver
import threading
from datetime import datetime


def _unix_line(path: str, name: str) -> str:
    stat = os.stat(path)
    mtime = datetime.fromtimestamp(stat.st_mtime)
    age_days = (datetime.now() - mtime).days
    date_field = (mtime.strftime("%b %d %H:%M") if age_days < 180
                  else mtime.strftime("%b %d  %Y"))
    if os.path.isdir(path):
        perms, links, size = "drwxr-xr-x", 2, 4096
    elif os.path.islink(path):
        perms, links, size = "lrwxrwxrwx", 1, len(os.readlink(path))
    else:
        perms, links, size = "-rw-r--r--", 1, stat.st_size
    display = name
    if os.path.islink(path):
        display = f"{name} -> {os.readlink(path)}"
    return (f"{perms} {links} owner group {size:>8} "
            f"{date_field} {display}")


class _Handler(socketserver.BaseRequestHandler):
    def setup(self) -> None:
        self.data_listener: socket.socket | None = None
        self.rest_offset = 0
        self.cwd = "/"
        self.rename_from: str | None = None
        self.root: str = self.server.root  # type: ignore[attr-defined]
        self.offer_mlsd: bool = self.server.offer_mlsd  # type: ignore[attr-defined]

    # -- helpers ----------------------------------------------------------

    def _send(self, text: str) -> None:
        self.request.sendall((text + "\r\n").encode("utf-8"))

    def _resolve(self, arg: str) -> str:
        target = arg or "."
        if not os.path.isabs(target):
            target = os.path.join(self.cwd, target)
        resolved = os.path.normpath(target)
        full = os.path.join(self.root, resolved.lstrip("/"))
        full = os.path.normpath(full)
        if os.path.commonpath([full, self.root]) != self.root:
            raise ValueError("Path escapes server root")
        return full

    def _open_data(self) -> socket.socket:
        assert self.data_listener is not None
        self.data_listener.settimeout(5)
        conn, _ = self.data_listener.accept()
        self.data_listener.close()
        self.data_listener = None
        return conn

    # -- session commands --------------------------------------------------

    def cmd_USER(self, arg: str) -> bool:
        if arg == "baduser":
            self._send("530 Login incorrect.")
        else:
            self._send("331 Password required.")
        return False

    def cmd_PASS(self, arg: str) -> bool:
        self._send("230 Login successful.")
        return False

    def cmd_SYST(self, arg: str) -> bool:
        self._send("215 UNIX Type: L8")
        return False

    def cmd_FEAT(self, arg: str) -> bool:
        lines = ["211-Features:"]
        if self.offer_mlsd:
            lines.append(" MLSD")
        lines += [" SIZE", " REST STREAM", "211 End"]
        self._send("\r\n".join(lines))
        return False

    def cmd_NOOP(self, arg: str) -> bool:
        self._send("200 OK")
        return False

    def cmd_TYPE(self, arg: str) -> bool:
        if arg.upper() == "I":
            self._send("200 Switching to Binary mode.")
        else:
            self._send("504 Unknown type.")
        return False

    def cmd_PWD(self, arg: str) -> bool:
        self._send(f'257 "{self.cwd}" is the current directory')
        return False

    def cmd_CWD(self, arg: str) -> bool:
        try:
            full = self._resolve(arg)
        except ValueError:
            self._send("550 Invalid path.")
            return False
        if not os.path.isdir(full):
            self._send("550 Directory not found.")
            return False
        self.cwd = os.path.relpath(full, self.root)
        if self.cwd == ".":
            self.cwd = "/"
        else:
            self.cwd = "/" + self.cwd
        self._send("250 Directory changed.")
        return False

    def cmd_CDUP(self, arg: str) -> bool:
        return self.cmd_CWD("..")

    def cmd_MKD(self, arg: str) -> bool:
        try:
            os.mkdir(self._resolve(arg))
        except (OSError, ValueError):
            self._send("550 Cannot create directory.")
            return False
        self._send(f'257 "{arg}" created.')
        return False

    def cmd_RMD(self, arg: str) -> bool:
        try:
            os.rmdir(self._resolve(arg))
        except (OSError, ValueError):
            self._send("550 Cannot remove directory.")
            return False
        self._send("250 Directory removed.")
        return False

    def cmd_DELE(self, arg: str) -> bool:
        try:
            os.unlink(self._resolve(arg))
        except (OSError, ValueError):
            self._send("550 Cannot delete file.")
            return False
        self._send("250 File deleted.")
        return False

    def cmd_RNFR(self, arg: str) -> bool:
        try:
            full = self._resolve(arg)
        except ValueError:
            self._send("550 Invalid path.")
            return False
        if not os.path.exists(full):
            self._send("550 File not found.")
            return False
        self.rename_from = full
        self._send("350 Ready for destination.")
        return False

    def cmd_RNTO(self, arg: str) -> bool:
        if self.rename_from is None:
            self._send("503 Bad sequence of commands.")
            return False
        try:
            os.rename(self.rename_from, self._resolve(arg))
        except (OSError, ValueError):
            self._send("550 Cannot rename.")
            return False
        self.rename_from = None
        self._send("250 Rename successful.")
        return False

    def cmd_SIZE(self, arg: str) -> bool:
        try:
            full = self._resolve(arg)
        except ValueError:
            self._send("550 Invalid path.")
            return False
        if not os.path.isfile(full):
            self._send("550 File not found.")
            return False
        self._send(f"213 {os.path.getsize(full)}")
        return False

    def cmd_REST(self, arg: str) -> bool:
        try:
            self.rest_offset = int(arg)
        except ValueError:
            self._send("501 Invalid offset.")
            return False
        self._send(f"350 Restarting at {self.rest_offset}.")
        return False

    def cmd_PASV(self, arg: str) -> bool:
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        port = listener.getsockname()[1]
        self.data_listener = listener
        self._send(f"227 Entering Passive Mode (127,0,0,1,"
                   f"{port // 256},{port % 256}).")
        return False

    # -- transfer commands ---------------------------------------------------

    def _list_payload(self, arg: str, mlsd: bool) -> str:
        full = self._resolve(arg)
        if not os.path.isdir(full):
            raise ValueError("Not a directory")
        lines = []
        for name in sorted(os.listdir(full)):
            path = os.path.join(full, name)
            if mlsd:
                stat = os.stat(path)
                modify = datetime.fromtimestamp(stat.st_mtime).strftime(
                    "%Y%m%d%H%M%S")
                if os.path.islink(path):
                    type_fact = f"OS.unix=slink:{os.readlink(path)}"
                elif os.path.isdir(path):
                    type_fact = "dir"
                else:
                    type_fact = "file"
                lines.append(
                    f"type={type_fact};size={stat.st_size};"
                    f"modify={modify}; {name}")
            else:
                lines.append(_unix_line(path, name))
        return "\r\n".join(lines) + ("\r\n" if lines else "")

    def cmd_LIST(self, arg: str) -> bool:
        return self._do_listing(arg, mlsd=False)

    def cmd_MLSD(self, arg: str) -> bool:
        if not self.offer_mlsd:
            self._send("502 MLSD not implemented.")
            return False
        return self._do_listing(arg, mlsd=True)

    def _do_listing(self, arg: str, mlsd: bool) -> bool:
        try:
            payload = self._list_payload(arg, mlsd)
        except (OSError, ValueError):
            self._send("550 Directory not found.")
            return False
        self._send("150 Opening data connection.")
        conn = self._open_data()
        try:
            conn.sendall(payload.encode("utf-8"))
        finally:
            conn.close()
        self._send("226 Transfer complete.")
        return False

    def cmd_RETR(self, arg: str) -> bool:
        try:
            full = self._resolve(arg)
        except ValueError:
            self._send("550 Invalid path.")
            return False
        if not os.path.isfile(full):
            self._send("550 File not found.")
            return False
        self._send("150 Opening data connection.")
        conn = self._open_data()
        try:
            with open(full, "rb") as handle:
                handle.seek(self.rest_offset)
                while True:
                    chunk = handle.read(65536)
                    if not chunk:
                        break
                    conn.sendall(chunk)
        finally:
            conn.close()
            self.rest_offset = 0
        self._send("226 Transfer complete.")
        return False

    def cmd_STOR(self, arg: str) -> bool:
        try:
            full = self._resolve(arg)
        except ValueError:
            self._send("550 Invalid path.")
            return False
        self._send("150 Opening data connection.")
        conn = self._open_data()
        try:
            with open(full, "wb") as handle:
                while True:
                    chunk = conn.recv(65536)
                    if not chunk:
                        break
                    handle.write(chunk)
        finally:
            conn.close()
        self._send("226 Transfer complete.")
        return False

    def cmd_QUIT(self, arg: str) -> bool:
        self._send("221 Goodbye.")
        return True

    # -- dispatcher -------------------------------------------------------------

    def handle(self) -> None:
        self._send("220 FakeFTP ready.")
        reader = self.request.makefile("rb")
        while True:
            raw = reader.readline()
            if not raw:
                break
            line = raw.decode("utf-8", "replace").rstrip("\r\n")
            if not line:
                continue
            command, _, arg = line.partition(" ")
            method = getattr(self, "cmd_" + command.upper(), None)
            if method is None:
                self._send("502 Command not implemented.")
                continue
            try:
                if method(arg.strip()):
                    break
            except (BrokenPipeError, ConnectionResetError):
                break
        if self.data_listener is not None:
            self.data_listener.close()


class FakeFTPServer(socketserver.ThreadingTCPServer):
    """A threaded fake FTP server rooted at ``root``."""

    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, root: str, offer_mlsd: bool = True) -> None:
        self.root = root
        self.offer_mlsd = offer_mlsd
        super().__init__(("127.0.0.1", 0), _Handler)


def start_server(root: str, offer_mlsd: bool = True) -> FakeFTPServer:
    """Start the fake server on a loopback port; call ``shutdown`` to stop."""
    server = FakeFTPServer(root, offer_mlsd=offer_mlsd)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server
