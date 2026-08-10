"""Apple Encrypted Archive (``AEA1``) container support.

A signed ``.shortcut`` file is an AEA container using **profile 0**
(``hkdf_sha256_hmac__none__ecdsa_p256``): nothing is encrypted, but every part
is authenticated with HMAC-SHA256 and the whole prologue is signed with
ECDSA-P256. This module reads and writes that profile.

Layout of the file::

    +---------------------------+
    | header      12 bytes      |  "AEA1", u24 profile, u8 scrypt, u32 auth size
    | auth data   <auth size>   |  bplist: {"SigningCertificateChain": [...]}
    | signature   128 bytes     |  DER ECDSA-P256, zero padded
    | key         32 bytes      |  random; the main key is derived from it
    | main salt   32 bytes      |
    | root MAC    32 bytes      |
    | root header 48 bytes      |  sizes, segment layout, compression, checksum
    | cluster MAC 32 bytes      |  MAC of the first cluster's segment headers
    +---------------------------+
    | clusters ...              |  segment headers, MACs, then segment payloads
    +---------------------------+

Only profile 0 is implemented, because that is the profile Shortcuts uses. The
encrypted profiles raise :class:`UnsupportedProfileError`; use the
``python-aea`` package for those.
"""

from __future__ import annotations

import enum
import hashlib
import hmac
import lzma
import os
import struct
import zlib
from dataclasses import dataclass
from typing import Any, Callable

__all__ = [
    "AEAError",
    "ParseError",
    "SignatureValidationError",
    "MACValidationError",
    "ChecksumValidationError",
    "UnsupportedProfileError",
    "MissingDependencyError",
    "Profile",
    "Compression",
    "Checksum",
    "RootHeader",
    "decode",
    "encode",
    "is_aea",
    "certificate_chain",
]


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------


class AEAError(Exception):
    """Base class for AEA container errors."""


class ParseError(AEAError):
    """The container is malformed."""


class SignatureValidationError(ParseError):
    """The ECDSA signature does not match the file."""


class MACValidationError(ParseError):
    """An HMAC did not match — the file has been modified or truncated."""


class ChecksumValidationError(ParseError):
    """A decompressed segment did not match its recorded checksum."""


class UnsupportedProfileError(AEAError):
    """The container uses an AEA profile this module does not implement."""


class MissingDependencyError(AEAError):
    """An optional dependency is needed for this file but is not installed."""


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------


class Profile(enum.IntEnum):
    SIGNED = 0
    SYMMETRIC_ENCRYPTION = 1
    SYMMETRIC_ENCRYPTION_SIGNED = 2
    ASYMMETRIC_ENCRYPTION = 3
    ASYMMETRIC_ENCRYPTION_SIGNED = 4
    PASSWORD_ENCRYPTION = 5


class Compression(str, enum.Enum):
    NONE = "-"
    LZ4 = "4"
    LZBITMAP = "b"
    LZFSE = "e"
    LZVN = "f"
    LZMA = "x"
    ZLIB = "z"


class Checksum(enum.IntEnum):
    NONE = 0
    MURMUR = 1
    SHA256 = 2


MAGIC = b"AEA1"
SIGNATURE_SIZE = 128
KEY_SECTION_SIZE = 32
MAIN_SALT_SIZE = 32
MAC_SIZE = 32
ROOT_HEADER_SIZE = 48

#: Prologue length for profile 0: everything before the first cluster.
_FIXED_PROLOGUE = (
    SIGNATURE_SIZE
    + KEY_SECTION_SIZE
    + MAIN_SALT_SIZE
    + MAC_SIZE
    + ROOT_HEADER_SIZE
    + MAC_SIZE
)

CHECKSUM_SIZES = {Checksum.NONE: 0, Checksum.MURMUR: 8, Checksum.SHA256: 32}

DEFAULT_SEGMENT_SIZE = 0x100000
DEFAULT_SEGMENTS_PER_CLUSTER = 256

_MURMUR_SEED = 0xE2236FDC26A5F6D2


# ---------------------------------------------------------------------------
# Primitives
# ---------------------------------------------------------------------------


def _hkdf(length: int, ikm: bytes, info: bytes, salt: bytes = b"") -> bytes:
    """HKDF-SHA256 (RFC 5869). Implemented here to avoid a hard dependency."""
    prk = hmac.digest(salt or bytes(hashlib.sha256().digest_size), ikm, "sha256")
    out = b""
    block = b""
    counter = 1
    while len(out) < length:
        block = hmac.digest(prk, block + info + bytes([counter]), "sha256")
        out += block
        counter += 1
    return out[:length]


def _mac(key: bytes, data: bytes, salt: bytes) -> bytes:
    """AEA's keyed MAC: HMAC-SHA256 over ``salt || data || len(salt)``."""
    return hmac.digest(key[:32], salt + data + struct.pack("<Q", len(salt)), "sha256")


def _verify_mac(key: bytes, data: bytes, salt: bytes, expected: bytes) -> bytes:
    if not hmac.compare_digest(_mac(key, data, salt), expected):
        raise MACValidationError("HMAC validation failed")
    return data


def _murmur64a(data: bytes, seed: int = _MURMUR_SEED) -> bytes:
    mask = 0xFFFFFFFFFFFFFFFF
    m = 0xC6A4A7935BD1E995
    r = 47
    h = (seed ^ ((len(data) * m) & mask)) & mask

    for offset in range(0, len(data) - (len(data) % 8), 8):
        k = struct.unpack_from("<Q", data, offset)[0]
        k = (k * m) & mask
        k ^= k >> r
        k = (k * m) & mask
        h = ((h ^ k) * m) & mask

    tail = data[len(data) - (len(data) % 8) :]
    if tail:
        h ^= int.from_bytes(tail, "little")
        h = (h * m) & mask

    h ^= h >> r
    h = (h * m) & mask
    h ^= h >> r
    return struct.pack("<Q", h & mask)


def _checksum(algorithm: Checksum, data: bytes) -> bytes:
    if algorithm == Checksum.NONE:
        return b""
    if algorithm == Checksum.SHA256:
        return hashlib.sha256(data).digest()
    if algorithm == Checksum.MURMUR:
        return _murmur64a(data)
    raise ParseError(f"unknown checksum algorithm {algorithm!r}")


def _require(module: str, why: str):
    try:
        return __import__(module)
    except ImportError as exc:  # pragma: no cover - depends on environment
        raise MissingDependencyError(
            f"{why} requires the {module!r} package (pip install {module})"
        ) from exc


def _decompress(algorithm: Compression, data: bytes, size: int) -> bytes:
    if algorithm == Compression.NONE:
        return data
    if algorithm == Compression.ZLIB:
        return zlib.decompress(data)
    if algorithm == Compression.LZMA:
        return lzma.decompress(data)
    if algorithm == Compression.LZFSE:
        liblzfse = _require("liblzfse", "reading an LZFSE-compressed archive")
        return liblzfse.decompress(data)
    if algorithm == Compression.LZ4:
        lz4 = _require("lz4", "reading an LZ4-compressed archive")
        return lz4.block.decompress(data, size)
    raise ParseError(f"unsupported compression algorithm {algorithm!r}")


def _compress(algorithm: Compression, data: bytes) -> bytes:
    if algorithm == Compression.NONE:
        return data
    if algorithm == Compression.ZLIB:
        return zlib.compress(data)
    if algorithm == Compression.LZMA:
        return lzma.compress(data)
    if algorithm == Compression.LZFSE:
        liblzfse = _require("liblzfse", "writing an LZFSE-compressed archive")
        return liblzfse.compress(data)
    if algorithm == Compression.LZ4:
        lz4 = _require("lz4", "writing an LZ4-compressed archive")
        return lz4.block.compress(data, store_size=False)
    raise ValueError(f"unsupported compression algorithm {algorithm!r}")


# ---------------------------------------------------------------------------
# Headers
# ---------------------------------------------------------------------------


@dataclass
class RootHeader:
    """The 48-byte archive descriptor."""

    original_size: int
    archive_size: int
    segment_size: int = DEFAULT_SEGMENT_SIZE
    segments_per_cluster: int = DEFAULT_SEGMENTS_PER_CLUSTER
    compression: Compression = Compression.LZFSE
    checksum: Checksum = Checksum.SHA256

    def encode(self) -> bytes:
        return (
            struct.pack(
                "<QQII",
                self.original_size,
                self.archive_size,
                self.segment_size,
                self.segments_per_cluster,
            )
            + self.compression.value.encode()
            + bytes([self.checksum])
            + bytes(22)
        )

    @classmethod
    def decode(cls, data: bytes) -> "RootHeader":
        if len(data) != ROOT_HEADER_SIZE:
            raise ParseError("root header has the wrong size")
        original, archive, segment_size, per_cluster = struct.unpack_from("<QQII", data)
        try:
            compression = Compression(chr(data[24]))
        except ValueError:
            raise ParseError(f"invalid compression algorithm {data[24]!r}") from None
        try:
            checksum = Checksum(data[25])
        except ValueError:
            raise ParseError(f"invalid checksum algorithm {data[25]!r}") from None
        return cls(original, archive, segment_size, per_cluster, compression, checksum)


class _KeyDerivation:
    """Derives the per-part keys from the archive main key."""

    def __init__(self, main_key: bytes, key_size: int) -> None:
        self.main_key = main_key
        self.key_size = key_size

    def root_header_key(self) -> bytes:
        return _hkdf(self.key_size, self.main_key, b"AEA_RHEK")

    def cluster_key(self, index: int) -> bytes:
        return _hkdf(32, self.main_key, b"AEA_CK" + struct.pack("<I", index))

    def cluster_header_key(self, cluster_key: bytes) -> bytes:
        return _hkdf(self.key_size, cluster_key, b"AEA_CHEK")

    def segment_key(self, cluster_key: bytes, index: int) -> bytes:
        return _hkdf(self.key_size, cluster_key, b"AEA_SK" + struct.pack("<I", index))


def _main_key(profile: int, scrypt_strength: int, key: bytes, salt: bytes,
              signature_pub_raw: bytes) -> bytes:
    info = (
        b"AEA_AMK"
        + profile.to_bytes(3, "little")
        + bytes([scrypt_strength])
        + signature_pub_raw
    )
    return _hkdf(32, key, info, salt)


# ---------------------------------------------------------------------------
# Public helpers
# ---------------------------------------------------------------------------


def is_aea(data: bytes) -> bool:
    """Whether *data* starts with the AEA magic number."""
    return data[:4] == MAGIC


def certificate_chain(data: bytes) -> list[bytes]:
    """The DER certificates from the container's auth data, leaf first.

    Returns an empty list if the auth data is not a signing certificate chain.
    """
    import plistlib

    if not is_aea(data):
        return []
    auth_size = struct.unpack_from("<I", data, 8)[0]
    auth_data = data[12 : 12 + auth_size]
    try:
        parsed = plistlib.loads(auth_data)
    except Exception:
        return []
    if not isinstance(parsed, dict):
        return []
    return [bytes(c) for c in parsed.get("SigningCertificateChain", [])]


def _signing_public_key_raw(data: bytes) -> bytes:
    """The leaf certificate's public key in uncompressed X9.62 form (65 bytes).

    Profile 0 mixes this key into the main-key derivation, so it is needed even
    when the caller does not want the signature verified.
    """
    chain = certificate_chain(data)
    if not chain:
        raise ParseError(
            "container has no signing certificate chain, so the signing key "
            "needed to derive the main key cannot be recovered"
        )
    cryptography = _require("cryptography", "reading a signed AEA container")
    from cryptography import x509
    from cryptography.hazmat.primitives import serialization

    del cryptography
    certificate = x509.load_der_x509_certificate(chain[0])
    return certificate.public_key().public_bytes(
        serialization.Encoding.X962,
        serialization.PublicFormat.UncompressedPoint,
    )


# ---------------------------------------------------------------------------
# Decoding
# ---------------------------------------------------------------------------


def decode(
    data: bytes, *, verify: bool = True, signature_pub_raw: bytes | None = None
) -> bytes:
    """Unwrap an AEA container and return the payload.

    Args:
        data: The whole ``.aea``/``.shortcut`` file.
        verify: Verify the ECDSA signature over the prologue. HMACs and
            checksums are always verified regardless of this flag.
        signature_pub_raw: The signer's 65-byte X9.62 public key. Profile 0
            mixes this into the key derivation, so it is needed to read the
            file at all — not just to check the signature. Apple's shortcuts
            carry it in the auth data as a certificate chain, which is used
            automatically; pass it here for containers that do not.

    Raises:
        UnsupportedProfileError: for encrypted profiles.
        SignatureValidationError: if ``verify`` is set and the signature is bad.
        MACValidationError, ChecksumValidationError: if the file is corrupt.
    """
    if not is_aea(data):
        raise ParseError("not an AEA container (bad magic number)")
    if len(data) < 12:
        raise ParseError("file is truncated")

    profile = int.from_bytes(data[4:7], "little")
    scrypt_strength = data[7]
    auth_size = struct.unpack_from("<I", data, 8)[0]

    if profile != Profile.SIGNED:
        raise UnsupportedProfileError(
            f"AEA profile {profile} is encrypted; this module implements "
            "profile 0 (signed, unencrypted), which is what Shortcuts uses. "
            "Use the 'python-aea' package for the encrypted profiles."
        )

    pos = 12
    auth_data = data[pos : pos + auth_size]
    pos += auth_size
    if len(auth_data) != auth_size:
        raise ParseError("file is truncated inside the auth data")

    signature_start = pos
    signature = data[pos : pos + SIGNATURE_SIZE]
    pos += SIGNATURE_SIZE
    signature_end = pos

    key = data[pos : pos + KEY_SECTION_SIZE]
    pos += KEY_SECTION_SIZE
    main_salt = data[pos : pos + MAIN_SALT_SIZE]
    pos += MAIN_SALT_SIZE
    root_header_mac = data[pos : pos + MAC_SIZE]
    pos += MAC_SIZE
    root_header_data = data[pos : pos + ROOT_HEADER_SIZE]
    pos += ROOT_HEADER_SIZE
    cluster_mac = data[pos : pos + MAC_SIZE]
    pos += MAC_SIZE

    if pos > len(data):
        raise ParseError("file is truncated inside the prologue")

    if signature_pub_raw is None:
        signature_pub_raw = _signing_public_key_raw(data)
    elif len(signature_pub_raw) != 65:
        raise ValueError("signature_pub_raw must be a 65-byte X9.62 public key")

    if verify:
        _verify_signature(data, signature, signature_start, signature_end, pos,
                          signature_pub_raw)

    derivation = _KeyDerivation(
        _main_key(profile, scrypt_strength, key, main_salt, signature_pub_raw),
        key_size=32,  # profile 0: MAC keys only, nothing is encrypted
    )

    _verify_mac(
        derivation.root_header_key(),
        root_header_data,
        cluster_mac + auth_data,
        root_header_mac,
    )
    root = RootHeader.decode(root_header_data)
    if root.original_size == 0:
        return b""

    return _read_clusters(data, pos, root, derivation, cluster_mac)


def _verify_signature(
    data: bytes,
    signature: bytes,
    signature_start: int,
    signature_end: int,
    prologue_end: int,
    signature_pub_raw: bytes,
) -> None:
    _require("cryptography", "verifying an AEA signature")
    from cryptography import exceptions
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec

    # The signature covers the prologue with its own bytes zeroed out.
    prologue = (
        data[:signature_start]
        + bytes(signature_end - signature_start)
        + data[signature_end:prologue_end]
    )

    if len(signature) < 2 or signature[0] != 0x30:
        raise SignatureValidationError("signature is not a DER sequence")
    der = signature[: signature[1] + 2]  # strip the zero padding

    public_key = ec.EllipticCurvePublicKey.from_encoded_point(
        ec.SECP256R1(), signature_pub_raw
    )
    try:
        public_key.verify(der, prologue, ec.ECDSA(hashes.SHA256()))
    except exceptions.InvalidSignature:
        raise SignatureValidationError("signature validation failed") from None


def _read_clusters(
    data: bytes,
    pos: int,
    root: RootHeader,
    derivation: _KeyDerivation,
    cluster_mac: bytes,
) -> bytes:
    header_size = 8 + CHECKSUM_SIZES[root.checksum]
    out = bytearray()
    cluster_index = 0

    while len(out) < root.original_size:
        cluster_key = derivation.cluster_key(cluster_index)
        cluster_header_key = derivation.cluster_header_key(cluster_key)

        headers_len = header_size * root.segments_per_cluster
        macs_len = MAC_SIZE * root.segments_per_cluster
        if pos + headers_len + MAC_SIZE + macs_len > len(data):
            raise ParseError("file is truncated inside a cluster header")

        segment_headers = data[pos : pos + headers_len]
        pos += headers_len
        next_cluster_mac = data[pos : pos + MAC_SIZE]
        pos += MAC_SIZE
        segment_macs = data[pos : pos + macs_len]
        pos += macs_len

        _verify_mac(
            cluster_header_key,
            segment_headers,
            next_cluster_mac + segment_macs,
            cluster_mac,
        )

        for i in range(root.segments_per_cluster):
            header = segment_headers[header_size * i : header_size * (i + 1)]
            original_size, compressed_size = struct.unpack_from("<II", header)
            expected_checksum = header[8:]

            segment = data[pos : pos + compressed_size]
            pos += compressed_size
            if len(segment) != compressed_size:
                raise ParseError("file is truncated inside a segment")

            _verify_mac(
                derivation.segment_key(cluster_key, i),
                segment,
                b"",
                segment_macs[MAC_SIZE * i : MAC_SIZE * (i + 1)],
            )

            # A segment that did not shrink is stored uncompressed.
            if original_size > compressed_size:
                segment = _decompress(root.compression, segment, original_size)
            if len(segment) != original_size:
                raise ParseError("segment has the wrong size after decompression")
            if _checksum(root.checksum, segment) != expected_checksum:
                raise ChecksumValidationError("segment checksum mismatch")

            out += segment
            if len(out) >= root.original_size:
                break

        cluster_mac = next_cluster_mac
        cluster_index += 1

    return bytes(out)


# ---------------------------------------------------------------------------
# Encoding
# ---------------------------------------------------------------------------


def encode(
    payload: bytes,
    *,
    auth_data: bytes = b"",
    signing_key: Any = None,
    signature_pub_raw: bytes | None = None,
    compression: Compression = Compression.NONE,
    checksum: Checksum = Checksum.SHA256,
    segment_size: int = DEFAULT_SEGMENT_SIZE,
    segments_per_cluster: int = DEFAULT_SEGMENTS_PER_CLUSTER,
    rand: Callable[[int], bytes] = os.urandom,
) -> bytes:
    """Wrap *payload* in a profile-0 AEA container.

    Args:
        payload: The bytes to wrap (for a shortcut, an ``AA01`` archive).
        auth_data: The auth-data blob, normally a binary plist holding a
            ``SigningCertificateChain``.
        signing_key: An ECDSA P-256 private key from ``cryptography``. If
            omitted the signature is left as zeros, which is what
            ``aea`` itself writes for an archive that will be signed later.
        signature_pub_raw: The 65-byte X9.62 public key to mix into the key
            derivation. Defaults to the public half of ``signing_key``; one of
            the two must be given, since profile 0 has no key-less form.
        compression: Defaults to no compression so that writing needs nothing
            beyond the standard library.
        rand: Randomness source; override for reproducible output in tests.

    Note:
        Apple only accepts shortcuts signed by its own signing service. A
        container produced here with your own key is structurally valid and
        round-trips through :func:`decode`, but iOS and macOS will reject it.
        Use ``shortcuts sign`` on macOS for a real signature.
    """
    if signature_pub_raw is None:
        if signing_key is None:
            raise ValueError("either signing_key or signature_pub_raw is required")
        from cryptography.hazmat.primitives import serialization

        signature_pub_raw = signing_key.public_key().public_bytes(
            serialization.Encoding.X962,
            serialization.PublicFormat.UncompressedPoint,
        )
    if len(signature_pub_raw) != 65:
        raise ValueError("signature_pub_raw must be a 65-byte X9.62 public key")
    if segment_size < 0x4000:
        raise ValueError("segment_size must be at least 0x4000 (16 KB)")
    if segments_per_cluster < 32:
        raise ValueError("segments_per_cluster must be at least 32")

    key = rand(32)
    main_salt = rand(32)
    derivation = _KeyDerivation(
        _main_key(Profile.SIGNED, 0, key, main_salt, signature_pub_raw), key_size=32
    )

    checksum_size = CHECKSUM_SIZES[checksum]
    cluster_size = segment_size * segments_per_cluster
    cluster_count = max(1, -(-len(payload) // cluster_size))

    # Clusters chain backwards: each cluster header carries the MAC of the next
    # one, so they have to be built last-to-first.
    clusters: list[bytes] = []
    next_cluster_mac = rand(32)

    for cluster_index in reversed(range(cluster_count)):
        cluster_key = derivation.cluster_key(cluster_index)
        cluster_header_key = derivation.cluster_header_key(cluster_key)

        segment_headers = b""
        segment_macs = b""
        segment_payloads = bytearray()

        base = cluster_index * cluster_size
        for segment_index in range(segments_per_cluster):
            start = base + segment_index * segment_size
            segment = payload[start : start + segment_size]
            if segment:
                compressed = _compress(compression, segment)
                if len(compressed) >= len(segment):
                    compressed = segment  # store it raw
                segment_headers += struct.pack(
                    "<II", len(segment), len(compressed)
                ) + _checksum(checksum, segment)
                segment_macs += _mac(
                    derivation.segment_key(cluster_key, segment_index), compressed, b""
                )
                segment_payloads += compressed
            else:
                segment_headers += bytes(8 + checksum_size)
                segment_macs += rand(32)

        cluster_mac = _mac(
            cluster_header_key, segment_headers, next_cluster_mac + segment_macs
        )
        clusters.append(
            segment_headers + next_cluster_mac + segment_macs + bytes(segment_payloads)
        )
        next_cluster_mac = cluster_mac

    clusters.reverse()

    prologue_size = 12 + len(auth_data) + _FIXED_PROLOGUE
    root = RootHeader(
        original_size=len(payload),
        archive_size=prologue_size + sum(len(c) for c in clusters),
        segment_size=segment_size,
        segments_per_cluster=segments_per_cluster,
        compression=compression,
        checksum=checksum,
    )
    root_header_data = root.encode()
    root_header_mac = _mac(
        derivation.root_header_key(), root_header_data, next_cluster_mac + auth_data
    )

    header = (
        MAGIC + int(Profile.SIGNED).to_bytes(3, "little") + bytes([0])
        + struct.pack("<I", len(auth_data))
    )
    prologue = bytearray(
        header
        + auth_data
        + bytes(SIGNATURE_SIZE)
        + key
        + main_salt
        + root_header_mac
        + root_header_data
        + next_cluster_mac
    )

    if signing_key is not None:
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import ec

        signature = signing_key.sign(bytes(prologue), ec.ECDSA(hashes.SHA256()))
        if len(signature) > SIGNATURE_SIZE:
            raise ValueError("signature is too large for the 128-byte field")
        offset = 12 + len(auth_data)
        prologue[offset : offset + len(signature)] = signature

    return bytes(prologue) + b"".join(clusters)
