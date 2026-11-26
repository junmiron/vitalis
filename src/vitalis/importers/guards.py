"""Security guards for offline file ingestion: SHA-256, ZIP-bomb, Zip-Slip, and XXE defense."""

from __future__ import annotations

import hashlib
import io
import zipfile
from collections.abc import Iterator
from pathlib import Path, PurePosixPath
from typing import BinaryIO

from lxml import etree


class IngestionSecurityError(ValueError):
    """Raised when an uploaded/imported file violates size, ZIP, or XML safety limits."""


def sha256_file(path: str | Path, *, max_bytes: int | None = None) -> str:
    """Compute streaming SHA-256 while enforcing an optional file-size limit."""
    p = Path(path)
    if not p.is_file():
        raise ValueError(f"not a file: {p}")
    size = p.stat().st_size
    if max_bytes is not None and size > max_bytes:
        raise IngestionSecurityError(f"file {p.name} ({size} bytes) exceeds limit {max_bytes}")
    digest = hashlib.sha256()
    with p.open("rb") as fh:
        while chunk := fh.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


class BoundedStream(io.RawIOBase):
    """Stream wrapper that aborts if decompressed reads exceed `max_bytes`."""

    def __init__(self, inner: BinaryIO, max_bytes: int) -> None:
        self._inner = inner
        self._remaining = int(max_bytes)

    def readable(self) -> bool:
        return True

    def read(self, size: int = -1) -> bytes:
        if size == 0:
            return b""
        to_read = self._remaining + 1 if size < 0 else min(size, self._remaining + 1)
        chunk = self._inner.read(to_read)
        self._remaining -= len(chunk)
        if self._remaining < 0:
            raise IngestionSecurityError("decompressed entry exceeds uncompressed byte limit")
        return chunk

    def readinto(self, b: bytearray | memoryview) -> int:  # type: ignore[override]
        chunk = self.read(len(b))
        n = len(chunk)
        b[:n] = chunk
        return n


def validate_zip_archive(
    zf: zipfile.ZipFile,
    *,
    max_entries: int = 50_000,
    max_uncompressed_bytes: int = 4 * 1024 * 1024 * 1024,
    max_compression_ratio: float = 100.0,
) -> list[zipfile.ZipInfo]:
    """Validate ZIP entries against Zip-Slip, entry-count, uncompressed size, and ratio limits."""
    infos = zf.infolist()
    if len(infos) > max_entries:
        raise IngestionSecurityError(f"ZIP entry count {len(infos)} exceeds limit {max_entries}")
    total_uncompressed = 0
    for info in infos:
        posix = PurePosixPath(info.filename)
        if posix.is_absolute() or ".." in posix.parts:
            raise IngestionSecurityError(f"unsafe ZIP member path: {info.filename!r}")
        if info.file_size < 0:
            raise IngestionSecurityError(f"invalid member size in {info.filename!r}")
        total_uncompressed += info.file_size
        if total_uncompressed > max_uncompressed_bytes:
            raise IngestionSecurityError("ZIP total uncompressed size exceeds limit")
        if info.compress_size > 0 and info.file_size > 1024 * 1024:
            ratio = info.file_size / info.compress_size
            if ratio > max_compression_ratio:
                raise IngestionSecurityError(
                    f"ZIP member {info.filename!r} compression ratio {ratio:.1f}x exceeds limit"
                )
    return infos


def read_zip_member_bounded(
    zf: zipfile.ZipFile,
    info: zipfile.ZipInfo,
    *,
    max_bytes: int = 64 * 1024 * 1024,
) -> bytes:
    """Read a single ZIP entry safely with bounded decompression."""
    with zf.open(info, "r") as raw:
        bounded = BoundedStream(raw, max_bytes)
        chunks: list[bytes] = []
        while block := bounded.read(1024 * 1024):
            chunks.append(block)
        return b"".join(chunks)


def safe_iterparse(xml_stream: BinaryIO) -> Iterator[tuple[str, etree._Element]]:
    """XXE- and DTD-hardened streaming XML iterparse wrapper."""
    stream: BinaryIO = xml_stream if hasattr(xml_stream, "peek") else io.BufferedReader(xml_stream)  # type: ignore[arg-type]
    header = stream.peek(8192).upper()  # type: ignore[attr-defined]
    if b"<!DOCTYPE" in header or b"<!ENTITY" in header:
        raise IngestionSecurityError(
            "DTD and ENTITY declarations are forbidden in offline XML imports"
        )
    return etree.iterparse(
        stream,
        events=("start", "end"),
        resolve_entities=False,
        no_network=True,
        load_dtd=False,
        dtd_validation=False,
        huge_tree=False,
    )


__all__ = [
    "BoundedStream",
    "IngestionSecurityError",
    "read_zip_member_bounded",
    "safe_iterparse",
    "sha256_file",
    "validate_zip_archive",
]
