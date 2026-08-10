"""Minimal Apple Archive (``AA01``) reader and writer.

Inside a signed ``.shortcut`` the AEA payload is an Apple Archive holding two
entries: the root directory, and a regular file named ``Shortcut.wflow`` whose
contents are the shortcut's property list.

An archive is a flat sequence of entries. Each entry is::

    "AA01"  u16 header_size  <fields...>  <blob payloads...>

Every field is a three-character key plus a one-character subtype:

===========  =======================================================
Subtype      Value encoding
===========  =======================================================
``1 2 4 8``  unsigned integer of that many bytes
``P``        u16 length, then UTF-8 bytes
``A B C``    blob: u16/u32/u64 length; the bytes follow the header
``T``        timespec: i64 seconds, u32 nanoseconds
``*``        flag; no value
===========  =======================================================

Blob payloads are stored after the header, in field order, so the next entry
begins at ``header_size`` plus the total size of this entry's blobs.

Only what a shortcut needs is implemented: enough field types to read Apple's
archives faithfully, and enough to write one back byte for byte.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field
from typing import Any, Iterator

__all__ = ["EntryType", "Entry", "parse", "build", "single_file", "MAGIC"]

MAGIC = b"AA01"


class EntryType:
    """``TYP`` field values."""

    REGULAR = ord("F")
    DIRECTORY = ord("D")
    SYMBOLIC_LINK = ord("L")
    FIFO = ord("P")
    CHARACTER_SPECIAL = ord("C")
    BLOCK_SPECIAL = ord("B")
    SOCKET = ord("S")
    WHITEOUT = ord("W")
    DOOR = ord("R")
    PORT = ord("T")
    METADATA = ord("M")


class ArchiveError(Exception):
    """The archive is malformed."""


@dataclass
class Entry:
    """One archive entry.

    ``fields`` keeps the raw key/subtype/value triples so an archive can be
    re-encoded exactly as it was read, including any fields this module does
    not interpret.
    """

    fields: list[tuple[str, str, Any]] = field(default_factory=list)

    # -- convenience accessors ---------------------------------------------

    def get(self, key: str, default: Any = None) -> Any:
        for name, _subtype, value in self.fields:
            if name == key:
                return value
        return default

    def set(self, key: str, subtype: str, value: Any) -> "Entry":
        for i, (name, _subtype, _value) in enumerate(self.fields):
            if name == key:
                self.fields[i] = (key, subtype, value)
                return self
        self.fields.append((key, subtype, value))
        return self

    @property
    def path(self) -> str:
        return self.get("PAT", "")

    @property
    def type(self) -> int | None:
        return self.get("TYP")

    @property
    def data(self) -> bytes | None:
        return self.get("DAT")

    @property
    def is_file(self) -> bool:
        return self.type == EntryType.REGULAR

    @property
    def is_directory(self) -> bool:
        return self.type == EntryType.DIRECTORY


# ---------------------------------------------------------------------------
# Field codecs
# ---------------------------------------------------------------------------

_BLOB_SIZE_FORMAT = {"A": ("<H", 2), "B": ("<I", 4), "C": ("<Q", 8)}


def _decode_field(
    subtype: str, header: bytes, pos: int, blobs: bytes, blob_pos: int
) -> tuple[Any, int, int]:
    """Decode one field value. Returns ``(value, new_pos, new_blob_pos)``."""
    if subtype in "1248":
        size = int(subtype)
        return int.from_bytes(header[pos : pos + size], "little"), pos + size, blob_pos
    if subtype == "P":
        size = int.from_bytes(header[pos : pos + 2], "little")
        pos += 2
        return header[pos : pos + size].decode("utf-8"), pos + size, blob_pos
    if subtype in _BLOB_SIZE_FORMAT:
        fmt, width = _BLOB_SIZE_FORMAT[subtype]
        size = struct.unpack_from(fmt, header, pos)[0]
        pos += width
        return blobs[blob_pos : blob_pos + size], pos, blob_pos + size
    if subtype == "T":
        seconds, nanoseconds = struct.unpack_from("<qI", header, pos)
        return (seconds, nanoseconds), pos + 12, blob_pos
    if subtype == "*":
        return None, pos, blob_pos
    raise ArchiveError(f"unsupported field subtype {subtype!r}")


def _encode_field(key: str, subtype: str, value: Any) -> tuple[bytes, bytes]:
    """Encode one field. Returns ``(header_bytes, blob_bytes)``."""
    head = key.encode("ascii") + subtype.encode("ascii")
    if len(head) != 4:
        raise ArchiveError(f"field key {key!r} must be exactly 3 characters")

    if subtype in "1248":
        return head + int(value).to_bytes(int(subtype), "little"), b""
    if subtype == "P":
        encoded = str(value).encode("utf-8")
        return head + struct.pack("<H", len(encoded)) + encoded, b""
    if subtype in _BLOB_SIZE_FORMAT:
        fmt, _width = _BLOB_SIZE_FORMAT[subtype]
        blob = bytes(value)
        return head + struct.pack(fmt, len(blob)), blob
    if subtype == "T":
        seconds, nanoseconds = value
        return head + struct.pack("<qI", seconds, nanoseconds), b""
    if subtype == "*":
        return head, b""
    raise ArchiveError(f"unsupported field subtype {subtype!r}")


# ---------------------------------------------------------------------------
# Parsing and building
# ---------------------------------------------------------------------------


def parse(data: bytes) -> list[Entry]:
    """Parse an Apple Archive into its entries."""
    return list(iter_entries(data))


def iter_entries(data: bytes) -> Iterator[Entry]:
    """Yield archive entries one at a time."""
    pos = 0
    while pos < len(data):
        if data[pos : pos + 4] != MAGIC:
            raise ArchiveError(f"bad entry magic at offset {pos}")
        header_size = struct.unpack_from("<H", data, pos + 4)[0]
        if header_size < 6:
            raise ArchiveError(f"entry header at {pos} is too small")
        header = data[pos : pos + header_size]
        if len(header) != header_size:
            raise ArchiveError("archive is truncated inside an entry header")

        entry = Entry()
        field_pos = 6
        blob_pos = pos + header_size
        blobs_consumed = 0
        while field_pos < header_size:
            key = header[field_pos : field_pos + 3].decode("ascii")
            subtype = chr(header[field_pos + 3])
            field_pos += 4
            value, field_pos, blobs_consumed = _decode_field(
                subtype, header, field_pos, data[blob_pos:], blobs_consumed
            )
            entry.fields.append((key, subtype, value))

        yield entry
        pos = blob_pos + blobs_consumed


def build(entries: list[Entry]) -> bytes:
    """Serialize entries back into an Apple Archive."""
    out = bytearray()
    for entry in entries:
        header = bytearray()
        blobs = bytearray()
        for key, subtype, value in entry.fields:
            head, blob = _encode_field(key, subtype, value)
            header += head
            blobs += blob
        out += MAGIC + struct.pack("<H", len(header) + 6) + header + blobs
    return bytes(out)


def single_file(
    name: str,
    data: bytes,
    *,
    mode: int = 0o644,
    directory_mode: int = 0o755,
    mtime: tuple[int, int] = (0, 0),
) -> bytes:
    """Build the one-file archive layout that Shortcuts uses.

    Produces a root directory entry followed by one regular file, with the same
    fields and field order Apple writes.
    """
    root = Entry(
        [
            ("TYP", "1", EntryType.DIRECTORY),
            ("PAT", "P", ""),
            ("MOD", "2", directory_mode),
            ("MTM", "T", mtime),
        ]
    )
    entry = Entry(
        [
            ("TYP", "1", EntryType.REGULAR),
            ("PAT", "P", name),
            ("MOD", "2", mode),
            ("MTM", "T", mtime),
            ("DAT", "B", data),
        ]
    )
    return build([root, entry])


def extract_file(data: bytes, name: str) -> bytes | None:
    """Return the contents of *name*, or ``None`` if the archive lacks it."""
    for entry in iter_entries(data):
        if entry.is_file and entry.path == name:
            return entry.data
    return None
