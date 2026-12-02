"""Shared fixtures: a fake FTP server rooted at a temp directory."""

import pytest

from fake_server import start_server
from ftpclient import FTPClient


@pytest.fixture
def ftp_root(tmp_path_factory):
    """A populated server root in its OWN temp dir.

    Deliberately separate from the test's ``tmp_path``: the CLI tests
    download/upload files from ``tmp_path`` into the server root, and
    sharing one directory makes the server truncate the very file the
    client is reading (upload reports 0 bytes).
    """
    root = tmp_path_factory.mktemp("ftp-root")
    (root / "readme.txt").write_bytes(b"hello ftp\n")
    (root / "data.bin").write_bytes(bytes(range(256)) * 4)
    sub = root / "docs"
    sub.mkdir()
    (sub / "notes.txt").write_bytes(b"nested\n")
    try:
        (root / "latest").symlink_to("readme.txt")
    except OSError:
        pass  # symlinks need privileges on some platforms
    return root


@pytest.fixture
def ftp_server(ftp_root):
    server = start_server(str(ftp_root))
    yield server
    server.shutdown()
    server.server_close()


@pytest.fixture
def ftp_server_no_mlsd(ftp_root):
    server = start_server(str(ftp_root), offer_mlsd=False)
    yield server
    server.shutdown()
    server.server_close()


def _client_for(server, user="tester", password="secret"):
    host, port = server.server_address
    client = FTPClient(host, port=port, timeout=10,
                       user=user, password=password)
    client.connect()
    return client


@pytest.fixture
def client(ftp_server):
    client = _client_for(ftp_server)
    yield client
    client.quit()


@pytest.fixture
def client_no_mlsd(ftp_server_no_mlsd):
    client = _client_for(ftp_server_no_mlsd)
    yield client
    client.quit()
