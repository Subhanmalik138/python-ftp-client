"""Integration tests for FTPClient against the in-process fake server."""

import pytest

from ftpclient import FTPClient, FTPError
from conftest import _client_for


def test_login_rejected_for_bad_user(ftp_server):
    with pytest.raises(FTPError) as excinfo:
        _client_for(ftp_server, user="baduser")
    assert excinfo.value.code == 530


def test_system_and_noop(client):
    assert "UNIX" in client.system()
    assert client.noop().code == 200


def test_features_include_mlsd(client):
    features = client.features()
    assert "MLSD" in features
    assert "SIZE" in features
    assert "REST STREAM" in features


def test_pwd_and_cwd(client):
    assert client.pwd() == "/"
    client.cwd("docs")
    assert client.pwd() == "/docs"
    client.cdup()
    assert client.pwd() == "/"


def test_cwd_missing_directory_raises(client):
    with pytest.raises(FTPError) as excinfo:
        client.cwd("no-such-dir")
    assert excinfo.value.code == 550


def test_list_root_mlsd(client, ftp_root):
    entries = client.list()
    names = {entry.name: entry for entry in entries}
    assert names["readme.txt"].kind == "file"
    assert names["readme.txt"].size == 10
    assert names["docs"].kind == "dir"
    assert names["data.bin"].size == 1024
    if (ftp_root / "latest").is_symlink():
        assert names["latest"].kind == "link"


def test_list_unix_fallback(client_no_mlsd):
    entries = client_no_mlsd.list()
    names = {entry.name: entry for entry in entries}
    assert names["readme.txt"].kind == "file"
    assert names["readme.txt"].size == 10
    assert names["docs"].kind == "dir"
    assert names["readme.txt"].modified is not None
    assert "MLSD" not in client_no_mlsd.features()


def test_list_subdirectory(client):
    entries = client.list("docs")
    assert [entry.name for entry in entries] == ["notes.txt"]


def test_walk_is_recursive(client):
    tree = dict(client.walk())
    assert "/" in tree
    assert "/docs" in tree
    assert [e.name for e in tree["/docs"]] == ["notes.txt"]


def test_download_bytes(client):
    assert client.download_bytes("readme.txt") == b"hello ftp\n"


def test_download_to_file(client, tmp_path):
    local = tmp_path / "out.txt"
    transferred = client.download("readme.txt", str(local))
    assert transferred == 10
    assert local.read_bytes() == b"hello ftp\n"


def test_download_missing_file_raises(client, tmp_path):
    with pytest.raises(FTPError) as excinfo:
        client.download("ghost.txt", str(tmp_path / "ghost.txt"))
    assert excinfo.value.code == 550


def test_download_resume(client, tmp_path):
    local = tmp_path / "partial.bin"
    local.write_bytes(bytes(range(256)) * 2)  # first 512 of 1024 bytes
    transferred = client.download("data.bin", str(local), resume=True)
    assert transferred == 1024
    assert local.read_bytes() == bytes(range(256)) * 4


def test_download_progress_callback(client, tmp_path):
    seen = []
    local = tmp_path / "out.bin"
    client.download("data.bin", str(local),
                    progress=lambda done, total: seen.append((done, total)))
    assert seen[-1] == (1024, 1024)
    assert all(total == 1024 for _, total in seen)


def test_upload_and_roundtrip(client, tmp_path):
    local = tmp_path / "up.txt"
    local.write_bytes(b"uploaded content\n")
    assert client.upload(str(local), "up.txt") == 17
    assert client.download_bytes("up.txt") == b"uploaded content\n"


def test_upload_bytes(client):
    assert client.upload_bytes(b"abc", "mem.txt") == 3
    assert client.download_bytes("mem.txt") == b"abc"


def test_cat(client):
    assert client.cat("docs/notes.txt") == b"nested\n"


def test_size(client):
    assert client.size("readme.txt") == 10
    with pytest.raises(FTPError):
        client.size("ghost.txt")


def test_mkdir_rmdir_delete_rename(client):
    client.mkdir("newdir")
    assert any(e.name == "newdir" and e.kind == "dir"
               for e in client.list())
    client.upload_bytes(b"x", "old.txt")
    client.rename("old.txt", "new.txt")
    assert client.download_bytes("new.txt") == b"x"
    with pytest.raises(FTPError):
        client.download_bytes("old.txt")
    client.delete("new.txt")
    with pytest.raises(FTPError):
        client.download_bytes("new.txt")
    client.rmdir("newdir")
    assert not any(e.name == "newdir" for e in client.list())


def test_rename_missing_file_raises(client):
    with pytest.raises(FTPError):
        client.rename("ghost.txt", "other.txt")


def test_context_manager_closes_connection(ftp_server):
    host, port = ftp_server.server_address
    with FTPClient(host, port=port, timeout=10) as client:
        assert client.pwd() == "/"
    assert client._control is None
