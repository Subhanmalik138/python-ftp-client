# PyFTP — FTP Client CLI

A zero-dependency FTP client for Python 3.9+, speaking raw RFC 959 over
sockets. No `ftplib`, no third-party packages — the wire protocol, the
passive data connections, and both listing formats are implemented by hand
so the code reads as a protocol implementation, not a wrapper.

## What it does

- Log in (explicit or anonymous) and run one-shot commands: `ls`, `get`,
  `put`, `cat`, `mkdir`, `rm`, `rmdir`, `rename`, `pwd`, `size`, `features`
- Passive data connections only (`PASV`, with `EPSV` fallback) — the mode
  that actually works behind NAT and firewalls
- Downloads with `--resume` (`REST` + append), uploads, and in-memory
  transfers for scripting
- Directory listings in both formats: machine-readable `MLSD` (RFC 3659)
  when the server offers it, Unix-style `LIST` parsing otherwise
- Recursive listing (`ls --recursive`), JSON output (`ls --json`), progress
  display, and CI-friendly exit codes (0 ok, 1 connection/auth error,
  2 transfer error)
- Usable as a library: `from ftpclient import FTPClient`

## Design decisions

1. **Raw sockets, no `ftplib`.** The point of the project is the protocol:
   reply framing (including multiline `211-...` replies), the
   command/reply turn-taking on the control connection, and the
   open-data-connection-before-transfer-command ordering are all explicit.
2. **Passive only.** Active mode makes the server connect back to the
   client, which fails behind NAT; every transfer here is client-initiated.
3. **Binary mode always (`TYPE I`).** Text mode mangles line endings on
   transfer; binary mode transfers bytes exactly, which is what a file
   transfer tool must guarantee.
4. **A socket-factory injection seam.** `FTPClient(..., socket_factory=...)`
   lets tests substitute a transport without touching production code.
   The test suite instead runs a real in-process fake FTP server on
   loopback, so the client is exercised over genuine sockets.

## Install

```bash
pip install .
```

This installs the `pyftp` command. Or run it without installing:

```bash
PYTHONPATH=src python -m ftpclient --host ftp.example.com ls
```

## Usage

```bash
# List a public server anonymously
pyftp --host ftp.debian.org ls /debian

# Log in; password from FTP_PASSWORD or an interactive prompt
export FTP_PASSWORD='hunter2'
pyftp --host files.example.com --user alice ls --json

# Download with resume, upload, print a file
pyftp --host files.example.com --user alice get big.iso
pyftp --host files.example.com --user alice get big.iso --resume
pyftp --host files.example.com --user alice put report.pdf /uploads/report.pdf
pyftp --host files.example.com --user alice cat README.txt

# Manage remote files
pyftp --host files.example.com --user alice mkdir /uploads/new
pyftp --host files.example.com --user alice rename old.txt new.txt
pyftp --host files.example.com --user alice rm old.txt
pyftp --host files.example.com --user alice size big.iso

# Recursive listing, starting in a subdirectory
pyftp --host files.example.com --user alice --dir /pub ls -r
```

## Library use

```python
from ftpclient import FTPClient

with FTPClient("files.example.com", user="alice", password="hunter2") as ftp:
    print(ftp.pwd())                    # '/'
    for entry in ftp.list("/pub"):
        print(entry.kind, entry.size, entry.name)
    ftp.download("/pub/big.iso", "big.iso", resume=True,
                 progress=lambda done, total: print(done, "/", total))
    ftp.upload("report.pdf", "/uploads/report.pdf")
    for directory, entries in ftp.walk("/pub"):
        print(directory, len(entries))
```

## Tests

```bash
pip install pytest
python -m pytest -q
```

The suite runs against a fake FTP server implemented in
`tests/fake_server.py` — no network access and no real FTP server needed.
