"""End-to-end tests for the pyftp CLI against the fake server."""

import json
import os

import pytest

from ftpclient.cli import main


def _args(ftp_server, *extra):
    host, port = ftp_server.server_address
    return ["--host", host, "--port", str(port),
            "--user", "tester", "--password", "secret", *extra]


def test_cli_ls_json(ftp_server, capsys):
    assert main(_args(ftp_server, "ls", "--json")) == 0
    entries = json.loads(capsys.readouterr().out)
    names = {entry["name"]: entry for entry in entries}
    assert names["readme.txt"]["kind"] == "file"
    assert names["readme.txt"]["size"] == 10
    assert names["docs"]["kind"] == "dir"


def test_cli_ls_table(ftp_server, capsys):
    assert main(_args(ftp_server, "ls")) == 0
    out = capsys.readouterr().out
    assert "readme.txt" in out
    assert "docs/" in out


def test_cli_get_and_put(ftp_server, tmp_path, capsys):
    local = tmp_path / "got.txt"
    assert main(_args(ftp_server, "get", "readme.txt", str(local))) == 0
    assert local.read_bytes() == b"hello ftp\n"
    up = tmp_path / "up.txt"
    up.write_bytes(b"via cli\n")
    assert main(_args(ftp_server, "put", str(up), "up.txt")) == 0
    assert main(_args(ftp_server, "cat", "up.txt")) == 0
    assert capsys.readouterr().out.endswith(b"via cli\n".decode())


def test_cli_get_missing_file_exits_2(ftp_server, tmp_path, capsys):
    code = main(_args(ftp_server, "get", "ghost.txt",
                      str(tmp_path / "ghost.txt")))
    assert code == 2
    assert "550" in capsys.readouterr().err


def test_cli_connection_refused_exits_1(capsys):
    code = main(["--host", "127.0.0.1", "--port", "1", "pwd"])
    assert code == 1
    assert "connection failed" in capsys.readouterr().err


def test_cli_pwd_and_size(ftp_server, capsys):
    assert main(_args(ftp_server, "pwd")) == 0
    assert capsys.readouterr().out.strip() == "/"
    assert main(_args(ftp_server, "size", "readme.txt")) == 0
    assert capsys.readouterr().out.strip() == "10"


def test_cli_features(ftp_server, capsys):
    assert main(_args(ftp_server, "features")) == 0
    assert "MLSD" in capsys.readouterr().out
