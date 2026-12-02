"""Command-line interface for PyFTP.

One invocation = one session: connect, log in, optionally change into
``--dir``, run a single command, quit.  The password is never taken from
the command line in normal use — prefer the ``FTP_PASSWORD`` environment
variable or an interactive prompt (``--ask-password``); ``--password`` is
only there for scripts that already manage secrets themselves.
"""

from __future__ import annotations

import argparse
import getpass
import json
import os
import sys

from . import __version__
from .client import FTPClient
from .reply import FTPError

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_TRANSFER = 2

_TRANSFER_COMMANDS = {"get", "put", "cat"}


def _progress_printer(quiet: bool):
    """Return a progress callback that draws one updating line."""

    def show(transferred: int, total: int | None) -> None:
        if quiet:
            return
        if total:
            percent = transferred / total * 100
            print(f"\r{transferred}/{total} bytes ({percent:.1f}%)",
                  end="", flush=True)
        else:
            print(f"\r{transferred} bytes", end="", flush=True)

    return show


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="pyftp",
        description="PyFTP — a zero-dependency FTP client (RFC 959).",
    )
    parser.add_argument("--version", action="version",
                        version=f"pyftp {__version__}")
    parser.add_argument("--host", required=True,
                        help="FTP server hostname or IP address")
    parser.add_argument("--port", type=int, default=21,
                        help="FTP control port (default: 21)")
    parser.add_argument("--user", default="anonymous",
                        help="login name (default: anonymous)")
    parser.add_argument("--password",
                        help="password (prefer FTP_PASSWORD or --ask-password)")
    parser.add_argument("--ask-password", action="store_true",
                        help="prompt for the password interactively")
    parser.add_argument("--dir", default="",
                        help="change into this directory after login")
    parser.add_argument("--timeout", type=float, default=30.0,
                        help="socket timeout in seconds (default: 30)")
    parser.add_argument("--quiet", "-q", action="store_true",
                        help="suppress progress output")

    sub = parser.add_subparsers(dest="command", required=True)

    ls = sub.add_parser("ls", help="list a directory")
    ls.add_argument("path", nargs="?", default="",
                    help="remote directory (default: current)")
    ls.add_argument("--recursive", "-r", action="store_true",
                    help="list subdirectories too")
    ls.add_argument("--json", action="store_true",
                    help="print machine-readable JSON")

    get = sub.add_parser("get", help="download a file")
    get.add_argument("remote", help="remote file path")
    get.add_argument("local", nargs="?",
                     help="local path (default: basename of remote)")
    get.add_argument("--resume", action="store_true",
                     help="continue a partial download with REST")

    put = sub.add_parser("put", help="upload a file")
    put.add_argument("local", help="local file path")
    put.add_argument("remote", nargs="?",
                     help="remote path (default: basename of local)")

    cat = sub.add_parser("cat", help="print a remote file to stdout")
    cat.add_argument("remote", help="remote file path")

    mkdir = sub.add_parser("mkdir", help="create a remote directory")
    mkdir.add_argument("path", help="remote directory path")

    rm = sub.add_parser("rm", help="delete a remote file")
    rm.add_argument("path", help="remote file path")

    rmdir = sub.add_parser("rmdir", help="remove an empty remote directory")
    rmdir.add_argument("path", help="remote directory path")

    rename = sub.add_parser("rename", help="rename a remote file")
    rename.add_argument("source", help="current remote path")
    rename.add_argument("target", help="new remote path")

    sub.add_parser("pwd", help="print the working directory")
    sub.add_parser("features", help="list server features (FEAT)")

    size = sub.add_parser("size", help="print a remote file's size")
    size.add_argument("path", help="remote file path")

    return parser


def _resolve_password(args: argparse.Namespace) -> str:
    if args.password is not None:
        return args.password
    env_password = os.environ.get("FTP_PASSWORD")
    if env_password is not None:
        return env_password
    if args.user == "anonymous":
        return "anonymous@"
    if args.ask_password or sys.stdin.isatty():
        return getpass.getpass(f"Password for {args.user}@{args.host}: ")
    return ""


def _open_client(args: argparse.Namespace) -> FTPClient:
    client = FTPClient(
        args.host,
        port=args.port,
        timeout=args.timeout,
        user=args.user,
        password=_resolve_password(args),
    )
    client.connect()
    if args.dir:
        client.cwd(args.dir)
    return client


def _print_entries(args: argparse.Namespace, entries) -> None:
    if args.json:
        print(json.dumps([entry.to_dict() for entry in entries], indent=2))
        return
    for entry in entries:
        suffix = "/" if entry.kind == "dir" else (" -> " + entry.target
                                                  if entry.kind == "link"
                                                  and entry.target else "")
        size = str(entry.size) if entry.size is not None else "-"
        modified = (entry.modified.strftime("%Y-%m-%d %H:%M")
                    if entry.modified else " " * 16)
        perms = entry.permissions or "----------"
        print(f"{perms} {size:>10} {modified} {entry.name}{suffix}")


def _run(args: argparse.Namespace) -> int:
    client = _open_client(args)
    try:
        command = args.command
        if command == "ls":
            if args.recursive:
                for directory, entries in client.walk(args.path):
                    if not args.json:
                        print(f"{directory}:")
                    _print_entries(args, entries)
            else:
                _print_entries(args, client.list(args.path))
        elif command == "get":
            local = args.local or os.path.basename(args.remote)
            if os.path.isdir(local):
                local = os.path.join(local, os.path.basename(args.remote))
            transferred = client.download(
                args.remote, local, resume=args.resume,
                progress=_progress_printer(args.quiet))
            if not args.quiet:
                print(f"\nDownloaded {transferred} bytes -> {local}")
        elif command == "put":
            remote = args.remote or os.path.basename(args.local)
            transferred = client.upload(
                args.local, remote,
                progress=_progress_printer(args.quiet))
            if not args.quiet:
                print(f"\nUploaded {transferred} bytes -> {remote}")
        elif command == "cat":
            sys.stdout.buffer.write(client.cat(args.remote))
            sys.stdout.buffer.flush()
        elif command == "mkdir":
            client.mkdir(args.path)
            if not args.quiet:
                print(f"Created directory {args.path}")
        elif command == "rm":
            client.delete(args.path)
            if not args.quiet:
                print(f"Deleted {args.path}")
        elif command == "rmdir":
            client.rmdir(args.path)
            if not args.quiet:
                print(f"Removed directory {args.path}")
        elif command == "rename":
            client.rename(args.source, args.target)
            if not args.quiet:
                print(f"Renamed {args.source} -> {args.target}")
        elif command == "pwd":
            print(client.pwd())
        elif command == "features":
            for feature in sorted(client.features()):
                print(feature)
        elif command == "size":
            print(client.size(args.path))
        return EXIT_OK
    finally:
        client.quit()


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return _run(args)
    except FTPError as exc:
        detail = f" [{exc.code}]" if exc.code is not None else ""
        print(f"pyftp: {exc.message}{detail}", file=sys.stderr)
        return EXIT_TRANSFER if args.command in _TRANSFER_COMMANDS \
            else EXIT_ERROR
    except OSError as exc:
        print(f"pyftp: connection failed: {exc}", file=sys.stderr)
        return EXIT_ERROR
    except KeyboardInterrupt:
        print("\npyftp: interrupted", file=sys.stderr)
        return EXIT_ERROR
