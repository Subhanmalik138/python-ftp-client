"""PyFTP — a zero-dependency FTP client (RFC 959) with a small CLI.

The public surface is intentionally tiny: :class:`FTPClient` for library use,
:data:`FTPError` for failures, and :class:`listing.Entry` for directory
listings.
"""

from .client import FTPClient
from .listing import Entry
from .reply import FTPError, Reply

__version__ = "1.0.0"

__all__ = ["FTPClient", "FTPError", "Entry", "Reply", "__version__"]
