"""Unit tests for FTP reply parsing (ftpclient.reply)."""

import io

import pytest

from ftpclient.reply import (
    FTPError,
    parse_epsv,
    parse_pasv,
    parse_reply_line,
    read_reply,
)


def _reader(text: str) -> io.BytesIO:
    return io.BytesIO(text.encode("utf-8"))


def test_parse_single_line_reply():
    code, multiline, text = parse_reply_line("220 Welcome to the server.")
    assert (code, multiline, text) == (220, False, "Welcome to the server.")


def test_parse_continuation_line():
    code, multiline, text = parse_reply_line("211-Features:")
    assert (code, multiline) == (211, True)


def test_parse_malformed_line_raises():
    with pytest.raises(FTPError):
        parse_reply_line("not a reply")


def test_read_single_line_reply():
    reply = read_reply(_reader("220 Welcome.\r\n"))
    assert reply.code == 220
    assert reply.text == "Welcome."
    assert reply.is_positive_completion


def test_read_multiline_reply():
    reply = read_reply(_reader(
        "211-Features:\r\n MLSD\r\n SIZE\r\n211 End\r\n"))
    assert reply.code == 211
    assert reply.lines == ["Features:", " MLSD", " SIZE", "End"]
    assert reply.text == "Features:\n MLSD\n SIZE\nEnd"


def test_read_reply_closed_connection_raises():
    with pytest.raises(FTPError, match="closed"):
        read_reply(_reader(""))


def test_reply_classification():
    from ftpclient.reply import Reply
    assert Reply(150, "Opening").is_positive_preliminary
    assert Reply(331, "Need password").is_positive_intermediate
    assert Reply(450, "Busy").is_transient_negative
    assert Reply(550, "Not found").is_permanent_negative


def test_parse_pasv():
    assert parse_pasv("Entering Passive Mode (192,168,1,10,195,80).") == (
        "192.168.1.10", 50000)
    assert parse_pasv("227 (127,0,0,1,4,20)") == ("127.0.0.1", 1044)


def test_parse_pasv_invalid_raises():
    with pytest.raises(FTPError):
        parse_pasv("227 No address here.")


def test_parse_epsv():
    assert parse_epsv("Entering Extended Passive Mode (|||6446|)") == 6446


def test_parse_epsv_invalid_raises():
    with pytest.raises(FTPError):
        parse_epsv("229 no port")
