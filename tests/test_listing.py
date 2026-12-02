"""Unit tests for directory listing parsers (ftpclient.listing)."""

from datetime import datetime

from ftpclient.listing import (
    parse_listing,
    parse_mlsd_line,
    parse_unix_line,
)


def test_unix_file_line():
    entry = parse_unix_line(
        "-rw-r--r-- 1 alice staff 1234 Jan 02 15:04 report.txt")
    assert entry is not None
    assert entry.name == "report.txt"
    assert entry.kind == "file"
    assert entry.size == 1234
    assert entry.owner == "alice"
    assert entry.group == "staff"
    assert entry.permissions == "-rw-r--r--"
    assert entry.modified == datetime(datetime.now().year, 1, 2, 15, 4)


def test_unix_directory_line():
    entry = parse_unix_line(
        "drwxr-xr-x 2 alice staff 4096 Jan 02  2024 archive")
    assert entry is not None
    assert entry.kind == "dir"
    assert entry.modified == datetime(2024, 1, 2)


def test_unix_symlink_line():
    entry = parse_unix_line(
        "lrwxrwxrwx 1 alice staff 9 Jan 02 15:04 link -> target.txt")
    assert entry is not None
    assert entry.kind == "link"
    assert entry.name == "link"
    assert entry.target == "target.txt"


def test_unix_name_with_spaces():
    entry = parse_unix_line(
        "-rw-r--r-- 1 alice staff 42 Mar 10 09:30 my report final.txt")
    assert entry is not None
    assert entry.name == "my report final.txt"


def test_unix_total_line_is_skipped():
    assert parse_unix_line("total 12") is None


def test_mlsd_file_line():
    entry = parse_mlsd_line(
        "type=file;size=1234;modify=20240102150400; report.txt")
    assert entry is not None
    assert entry.name == "report.txt"
    assert entry.kind == "file"
    assert entry.size == 1234
    assert entry.modified == datetime(2024, 1, 2, 15, 4)


def test_mlsd_directory_line():
    entry = parse_mlsd_line("type=dir;modify=20240102150400; archive")
    assert entry is not None
    assert entry.kind == "dir"
    assert entry.size is None


def test_mlsd_symlink_line():
    entry = parse_mlsd_line(
        "type=OS.unix=slink:report.txt;size=9;modify=20240102150400; link")
    assert entry is not None
    assert entry.kind == "link"
    assert entry.name == "link"
    assert entry.target == "report.txt"


def test_mlsd_line_without_type_is_skipped():
    assert parse_mlsd_line("size=123; report.txt") is None


def test_parse_listing_auto_detects_unix():
    entries = parse_listing(
        "total 8\n"
        "-rw-r--r-- 1 alice staff 5 Jan 02 15:04 a.txt\n"
        "drwxr-xr-x 2 alice staff 4096 Jan 02  2024 sub\n")
    assert [e.name for e in entries] == ["a.txt", "sub"]
    assert [e.kind for e in entries] == ["file", "dir"]


def test_parse_listing_auto_detects_mlsd():
    entries = parse_listing(
        "type=file;size=5;modify=20240102150400; a.txt\n"
        "type=dir;modify=20240102150400; sub\n")
    assert [e.name for e in entries] == ["a.txt", "sub"]


def test_parse_listing_skips_garbage_lines():
    entries = parse_listing("garbage line\n-rw-r--r-- 1 a b 1 Jan 1 00:00 x\n")
    assert [e.name for e in entries] == ["x"]


def test_entry_to_dict():
    entry = parse_unix_line(
        "-rw-r--r-- 1 alice staff 42 Mar 10 09:30 notes.txt")
    assert entry is not None
    data = entry.to_dict()
    assert data["name"] == "notes.txt"
    assert data["kind"] == "file"
    assert data["size"] == 42
    assert data["modified"].startswith(str(datetime.now().year))
