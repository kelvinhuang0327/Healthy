from __future__ import annotations

import argparse
import base64
import binascii
import fcntl
import getpass
import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import stat
import subprocess
import sys
import tempfile
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import quote

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import ArgumentError

from healthy.infrastructure import models as _models  # noqa: F401
from healthy.infrastructure.database import Base

ROOT = Path(__file__).resolve().parents[3]
ALEMBIC_CONFIG = ROOT / "migrations" / "alembic.ini"
BACKUP_DIR_ENV = "HEALTHY_BACKUP_DIR"
# Legacy (H7) key-injection point, kept only to restore v1 encrypted
# safety copies created before the H5 custody decision. New backups use
# the dual-wrapped v2 envelope (macOS Keychain + passphrase, ADR-0005).
BACKUP_KEY_ENV = "HEALTHY_BACKUP_KEY"
KEYCHAIN_SERVICE = "healthy-backup"
KEYCHAIN_ACCOUNT = "healthy-backup-v1"
MIN_PASSPHRASE_LENGTH = 12
_SCRYPT_N = 32768
_SCRYPT_R = 8
_SCRYPT_P = 1
SAFETY_RETENTION_ENV = "HEALTHY_SAFETY_COPY_RETENTION"
DEFAULT_SAFETY_RETENTION = 5
SQLITE_FILE_HEADER = b"SQLite format 3\x00"
ENCRYPTED_MAGIC = b"HEALTHY-ENC1\n"
ENCRYPTED_MAGIC_V2 = b"HEALTHY-ENC2\n"
MANIFEST_SUFFIX = ".manifest.json"
_NONCE_LENGTH = 16
_TAG_LENGTH = hashlib.sha256().digest_size
UNENCRYPTED_BACKUP_NOTICE = "The SQLite backup is unencrypted; keep it in a private location."
ENCRYPTED_BACKUP_NOTICE = (
    "The backup is dual-wrapped encrypted (macOS Keychain + Healthy "
    "passphrase); either credential can restore it, and losing both "
    "means it cannot be restored."
)
ENCRYPTED_SAFETY_NOTICE = (
    "The pre-restore safety copy is dual-wrapped encrypted (macOS "
    "Keychain + Healthy passphrase); either credential can restore it."
)


class LocalDataError(RuntimeError):
    """A safe, user-facing error for local database operations."""


class RestoreCancelled(LocalDataError):
    """The operator declined a restore before the live database was changed."""


@dataclass(frozen=True, slots=True)
class RestorePlan:
    source: Path
    target: Path
    safety_backup: Path | None


@dataclass(frozen=True, slots=True)
class RestoreResult:
    target: Path
    safety_backup: Path | None


@dataclass(frozen=True, slots=True)
class BackupInspection:
    path: Path
    is_plain_sqlite: bool
    permissions_private: bool
    is_healthy_encrypted: bool = False
    is_dual_wrapped: bool = False


def sqlite_database_path(database_url: str) -> Path:
    try:
        url = make_url(database_url)
    except (ArgumentError, TypeError, ValueError) as error:
        raise LocalDataError(
            "Healthy database URL is invalid; check HEALTHY_DATABASE_URL."
        ) from error

    if (
        url.drivername not in {"sqlite", "sqlite+pysqlite"}
        or not url.database
        or url.database == ":memory:"
        or url.query
    ):
        raise LocalDataError(
            "Local backup and restore require a file-based SQLite database without URL options."
        )

    path = Path(url.database).expanduser()
    if not path.is_absolute():
        path = Path.cwd() / path
    return path.resolve()


def _lock_path(database_path: Path) -> Path:
    return database_path.with_name(f"{database_path.name}.healthy.lock")


@contextmanager
def database_operation_lock(database_url: str) -> Iterator[None]:
    database_path = sqlite_database_path(database_url)
    if not database_path.parent.is_dir():
        raise LocalDataError(
            f"Database folder is missing: {database_path.parent}. Run `make local` first."
        )

    lock_path = _lock_path(database_path)
    flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
    try:
        descriptor = os.open(lock_path, flags, 0o600)
    except OSError as error:
        raise LocalDataError(
            f"Cannot open Healthy's local database lock at {lock_path}: {error.strerror}."
        ) from error

    try:
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise LocalDataError(
                "Healthy is using this database. "
                "Stop the local app, then retry the backup or restore."
            ) from error
        yield
    finally:
        try:
            fcntl.flock(descriptor, fcntl.LOCK_UN)
        finally:
            os.close(descriptor)


def _sqlite_uri(path: Path) -> str:
    return f"file:{quote(path.resolve().as_posix(), safe='/')}?mode=ro"


def _script_directory() -> ScriptDirectory:
    config = Config(str(ALEMBIC_CONFIG))
    config.set_main_option("script_location", str(ROOT / "migrations"))
    return ScriptDirectory.from_config(config)


def _validate_database(path: Path, *, require_current_schema: bool) -> None:
    if not path.is_file() or path.is_symlink():
        raise LocalDataError("The selected SQLite file is missing or is not a regular file.")

    try:
        with closing(sqlite3.connect(_sqlite_uri(path), uri=True, timeout=5)) as connection:
            integrity = connection.execute("PRAGMA integrity_check").fetchone()
            if integrity is None or integrity[0] != "ok":
                raise LocalDataError("SQLite integrity check failed; the file was not restored.")

            if connection.execute("PRAGMA foreign_key_check").fetchone() is not None:
                raise LocalDataError(
                    "The SQLite file contains broken references; it was not restored."
                )

            tables = {
                row[0]
                for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
            }
            minimum_tables = {"accounts", "persons", "sessions", "alembic_version"}
            if not minimum_tables.issubset(tables):
                raise LocalDataError(
                    "This is not a Healthy database backup; required account and migration "
                    "tables are missing."
                )

            revisions = [
                row[0] for row in connection.execute("SELECT version_num FROM alembic_version")
            ]
            if not revisions:
                raise LocalDataError(
                    "The Healthy backup has no migration version and cannot be restored."
                )
            try:
                script_directory = _script_directory()
                revisions_are_known = all(
                    isinstance(revision, str)
                    and script_directory.get_revision(revision) is not None
                    for revision in revisions
                )
            except Exception as error:
                raise LocalDataError(
                    "The backup's migration version is invalid or is not supported by "
                    "this Healthy version."
                ) from error
            if not revisions_are_known:
                raise LocalDataError(
                    "This backup was created by an unknown Healthy version and cannot be "
                    "migrated safely."
                )
            if require_current_schema and not set(Base.metadata.tables).issubset(tables):
                raise LocalDataError(
                    "The local database is incomplete or out of date. "
                    "Run `make local` and try again."
                )
    except sqlite3.Error as error:
        raise LocalDataError(
            "The selected file is not a readable, valid Healthy SQLite database."
        ) from error


def _backup_key_from_environment() -> bytes | None:
    """Return the operator-supplied safety-copy key, or None if unset.

    The value is never echoed in errors or logs. Custody of the key is
    deliberately not decided here (see BACKUP_KEY_ENV).
    """
    configured = os.getenv(BACKUP_KEY_ENV, "").strip()
    if not configured:
        return None
    padded = configured + "=" * (-len(configured) % 4)
    try:
        key = base64.b64decode(padded.translate(str.maketrans("-_", "+/")), validate=True)
    except (binascii.Error, ValueError) as error:
        raise LocalDataError(f"{BACKUP_KEY_ENV} must be a base64-encoded 32-byte key.") from error
    if len(key) != 32:
        raise LocalDataError(f"{BACKUP_KEY_ENV} must decode to exactly 32 bytes.")
    return key


def _require_backup_key(reason: str) -> bytes:
    key = _backup_key_from_environment()
    if key is None:
        raise LocalDataError(
            f"{reason} requires an encrypted safety copy, but {BACKUP_KEY_ENV} "
            "is not set. Generate one with `healthy-local-data generate-backup-key`, "
            "store it in a private location, and retry; nothing was changed."
        )
    return key


def _derive_key(key: bytes, label: bytes) -> bytes:
    return hmac.new(key, label, hashlib.sha256).digest()


def _keystream(encryption_key: bytes, nonce: bytes, length: int) -> bytes:
    blocks = []
    counter = 0
    produced = 0
    while produced < length:
        block = hmac.new(
            encryption_key, nonce + counter.to_bytes(8, "big"), hashlib.sha256
        ).digest()
        blocks.append(block)
        produced += len(block)
        counter += 1
    return b"".join(blocks)[:length]


def _xor(data: bytes, keystream: bytes) -> bytes:
    return bytes(byte ^ mask for byte, mask in zip(data, keystream, strict=True))


def _encrypt_bytes(key: bytes, plaintext: bytes) -> bytes:
    """Authenticated encryption with stdlib primitives only.

    HMAC-SHA256 in counter mode as the keystream PRF, encrypt-then-MAC
    with independently derived keys. The tag is verified before any
    decryption, so a wrong key or any tampering fails closed.
    """
    nonce = secrets.token_bytes(_NONCE_LENGTH)
    ciphertext = _xor(
        plaintext,
        _keystream(_derive_key(key, b"healthy-enc-v1"), nonce, len(plaintext)),
    )
    header = ENCRYPTED_MAGIC + nonce
    tag = hmac.new(
        _derive_key(key, b"healthy-mac-v1"), header + ciphertext, hashlib.sha256
    ).digest()
    return header + ciphertext + tag


def _decrypt_bytes(key: bytes, blob: bytes) -> bytes:
    minimum = len(ENCRYPTED_MAGIC) + _NONCE_LENGTH + _TAG_LENGTH
    if len(blob) < minimum or not blob.startswith(ENCRYPTED_MAGIC):
        raise LocalDataError("This is not a Healthy encrypted safety copy; it was not restored.")
    header = blob[: len(ENCRYPTED_MAGIC) + _NONCE_LENGTH]
    nonce = header[len(ENCRYPTED_MAGIC) :]
    ciphertext, tag = blob[len(header) : -_TAG_LENGTH], blob[-_TAG_LENGTH:]
    expected = hmac.new(
        _derive_key(key, b"healthy-mac-v1"), header + ciphertext, hashlib.sha256
    ).digest()
    if not hmac.compare_digest(tag, expected):
        raise LocalDataError(
            "The encrypted safety copy failed authentication (wrong "
            f"{BACKUP_KEY_ENV} or corrupted file); it was not restored."
        )
    return _xor(
        ciphertext,
        _keystream(_derive_key(key, b"healthy-enc-v1"), nonce, len(ciphertext)),
    )


# --- H6: dual-wrapped envelope (ADR-0005, custody option A) -------------
# Each backup gets a fresh random 32-byte DEK. The payload is encrypted
# with the same stdlib authenticated construction as v1 (HMAC-SHA256
# counter-mode keystream, encrypt-then-MAC). The DEK is wrapped twice:
# by a random wrapping key in the macOS Keychain and by a scrypt-derived
# key from the Healthy passphrase (different from FamilyPlatform's).
# Either wrap alone unwraps the DEK. Header fields are bound into every
# tag, so editing kind/created_at or swapping wraps fails authentication.
# Wrong credential, tampering, unknown format, or hostile KDF parameters
# all fail closed with one generic error and no partial plaintext.

_GENERIC_DECRYPT_ERROR = (
    "The encrypted backup failed authentication or has an unsupported "
    "format (wrong credential or corrupted file); it was not restored."
)


def _b64encode(raw: bytes) -> str:
    return base64.b64encode(raw).decode("ascii")


def _b64decode(value: object) -> bytes:
    if not isinstance(value, str):
        raise LocalDataError(_GENERIC_DECRYPT_ERROR)
    try:
        return base64.b64decode(value, validate=True)
    except (binascii.Error, ValueError) as error:
        raise LocalDataError(_GENERIC_DECRYPT_ERROR) from error


def _validate_passphrase(passphrase: str) -> None:
    if len(passphrase) < MIN_PASSPHRASE_LENGTH:
        raise LocalDataError(
            f"The Healthy backup passphrase must be at least "
            f"{MIN_PASSPHRASE_LENGTH} characters; nothing was written."
        )


def _validate_keychain_key(keychain_key: bytes) -> None:
    if len(keychain_key) != 32:
        raise LocalDataError("The Keychain wrapping key must be exactly 32 bytes.")


def _passphrase_key(passphrase: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    return hashlib.scrypt(
        passphrase.encode("utf-8"),
        salt=salt,
        n=n,
        r=r,
        p=p,
        dklen=32,
        maxmem=256 * 1024 * 1024,
    )


def _wrap_dek(wrapping_key: bytes, label: bytes, dek: bytes, aad: bytes) -> dict[str, object]:
    nonce = secrets.token_bytes(_NONCE_LENGTH)
    wrapped = _xor(dek, _keystream(_derive_key(wrapping_key, label + b"-enc"), nonce, len(dek)))
    tag = hmac.new(
        _derive_key(wrapping_key, label + b"-mac"), aad + nonce + wrapped, hashlib.sha256
    ).digest()
    return {"nonce": _b64encode(nonce), "wrapped": _b64encode(wrapped), "tag": _b64encode(tag)}


def _unwrap_dek(wrapping_key: bytes, label: bytes, wrap: object, aad: bytes) -> bytes:
    if not isinstance(wrap, dict):
        raise LocalDataError(_GENERIC_DECRYPT_ERROR)
    nonce = _b64decode(wrap.get("nonce"))
    wrapped = _b64decode(wrap.get("wrapped"))
    tag = _b64decode(wrap.get("tag"))
    if len(nonce) != _NONCE_LENGTH or len(wrapped) != 32 or len(tag) != _TAG_LENGTH:
        raise LocalDataError(_GENERIC_DECRYPT_ERROR)
    expected = hmac.new(
        _derive_key(wrapping_key, label + b"-mac"), aad + nonce + wrapped, hashlib.sha256
    ).digest()
    if not hmac.compare_digest(tag, expected):
        raise LocalDataError(_GENERIC_DECRYPT_ERROR)
    return _xor(
        wrapped, _keystream(_derive_key(wrapping_key, label + b"-enc"), nonce, len(wrapped))
    )


def _envelope_aad(header_core: dict[str, object]) -> bytes:
    return json.dumps(header_core, sort_keys=True, separators=(",", ":")).encode("utf-8")


def encrypt_envelope(plaintext: bytes, *, kind: str, passphrase: str, keychain_key: bytes) -> bytes:
    """Encrypt one backup under a fresh DEK wrapped by both credentials."""
    _validate_passphrase(passphrase)
    _validate_keychain_key(keychain_key)
    dek = secrets.token_bytes(32)
    payload_nonce = secrets.token_bytes(_NONCE_LENGTH)
    header_core = {
        "format": 2,
        "kind": kind,
        "created_at": datetime.now(UTC).isoformat(),
        "payload_nonce": _b64encode(payload_nonce),
    }
    aad = _envelope_aad(header_core)
    salt = secrets.token_bytes(16)
    header = {
        **header_core,
        "wraps": {
            "keychain": {
                "key_id": KEYCHAIN_ACCOUNT,
                **_wrap_dek(keychain_key, b"healthy-v2-keychain", dek, aad),
            },
            "passphrase": {
                "salt": _b64encode(salt),
                "scrypt": {"n": _SCRYPT_N, "r": _SCRYPT_R, "p": _SCRYPT_P},
                **_wrap_dek(
                    _passphrase_key(passphrase, salt, _SCRYPT_N, _SCRYPT_R, _SCRYPT_P),
                    b"healthy-v2-passphrase",
                    dek,
                    aad,
                ),
            },
        },
    }
    header_bytes = json.dumps(header, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ciphertext = _xor(
        plaintext,
        _keystream(_derive_key(dek, b"healthy-v2-enc"), payload_nonce, len(plaintext)),
    )
    prefix = ENCRYPTED_MAGIC_V2 + len(header_bytes).to_bytes(4, "big") + header_bytes
    tag = hmac.new(
        _derive_key(dek, b"healthy-v2-mac"), prefix + ciphertext, hashlib.sha256
    ).digest()
    return prefix + ciphertext + tag


def _parse_envelope(blob: bytes) -> tuple[dict[str, object], bytes, bytes, bytes]:
    """Return (header, prefix, ciphertext, tag) or fail closed generically."""
    minimum = len(ENCRYPTED_MAGIC_V2) + 4 + _TAG_LENGTH
    if len(blob) < minimum or not blob.startswith(ENCRYPTED_MAGIC_V2):
        raise LocalDataError(_GENERIC_DECRYPT_ERROR)
    header_length = int.from_bytes(
        blob[len(ENCRYPTED_MAGIC_V2) : len(ENCRYPTED_MAGIC_V2) + 4], "big"
    )
    header_end = len(ENCRYPTED_MAGIC_V2) + 4 + header_length
    if header_length < 2 or header_length > 65536 or header_end + _TAG_LENGTH > len(blob):
        raise LocalDataError(_GENERIC_DECRYPT_ERROR)
    try:
        header = json.loads(blob[len(ENCRYPTED_MAGIC_V2) + 4 : header_end].decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as error:
        raise LocalDataError(_GENERIC_DECRYPT_ERROR) from error
    if (
        not isinstance(header, dict)
        or header.get("format") != 2
        or not isinstance(header.get("kind"), str)
        or not isinstance(header.get("created_at"), str)
        or not isinstance(header.get("wraps"), dict)
    ):
        raise LocalDataError(_GENERIC_DECRYPT_ERROR)
    return header, blob[:header_end], blob[header_end:-_TAG_LENGTH], blob[-_TAG_LENGTH:]


def _envelope_dek(
    header: dict[str, object], *, passphrase: str | None, keychain_key: bytes | None
) -> bytes:
    header_core = {
        key: header.get(key) for key in ("format", "kind", "created_at", "payload_nonce")
    }
    aad = _envelope_aad(header_core)
    wraps = header["wraps"]
    assert isinstance(wraps, dict)
    if keychain_key is not None:
        _validate_keychain_key(keychain_key)
        wrap = wraps.get("keychain")
        if not isinstance(wrap, dict) or wrap.get("key_id") != KEYCHAIN_ACCOUNT:
            raise LocalDataError(_GENERIC_DECRYPT_ERROR)
        return _unwrap_dek(keychain_key, b"healthy-v2-keychain", wrap, aad)
    if passphrase is not None:
        wrap = wraps.get("passphrase")
        if not isinstance(wrap, dict) or not isinstance(wrap.get("scrypt"), dict):
            raise LocalDataError(_GENERIC_DECRYPT_ERROR)
        params = wrap["scrypt"]
        n, r, p = params.get("n"), params.get("r"), params.get("p")
        salt = _b64decode(wrap.get("salt"))
        if (
            not all(isinstance(value, int) for value in (n, r, p))
            or n < 1024
            or n > 2**20
            or n & (n - 1)
            or not 1 <= r <= 32
            or not 1 <= p <= 16
            or len(salt) != 16
        ):
            raise LocalDataError(_GENERIC_DECRYPT_ERROR)
        return _unwrap_dek(
            _passphrase_key(passphrase, salt, n, r, p),
            b"healthy-v2-passphrase",
            wrap,
            aad,
        )
    raise LocalDataError(_GENERIC_DECRYPT_ERROR)


def decrypt_envelope(
    blob: bytes, *, passphrase: str | None = None, keychain_key: bytes | None = None
) -> bytes:
    """Decrypt a v2 envelope with exactly one credential, all-or-nothing."""
    header, prefix, ciphertext, tag = _parse_envelope(blob)
    dek = _envelope_dek(header, passphrase=passphrase, keychain_key=keychain_key)
    expected = hmac.new(
        _derive_key(dek, b"healthy-v2-mac"), prefix + ciphertext, hashlib.sha256
    ).digest()
    if not hmac.compare_digest(tag, expected):
        raise LocalDataError(_GENERIC_DECRYPT_ERROR)
    payload_nonce = _b64decode(header.get("payload_nonce"))
    if len(payload_nonce) != _NONCE_LENGTH:
        raise LocalDataError(_GENERIC_DECRYPT_ERROR)
    return _xor(
        ciphertext,
        _keystream(_derive_key(dek, b"healthy-v2-enc"), payload_nonce, len(ciphertext)),
    )


def rewrap_envelope_passphrase(blob: bytes, *, old_passphrase: str, new_passphrase: str) -> bytes:
    """Rotation: re-wrap the DEK under a new passphrase; payload untouched."""
    _validate_passphrase(new_passphrase)
    header, _prefix, ciphertext, tag = _parse_envelope(blob)
    dek = _envelope_dek(header, passphrase=old_passphrase, keychain_key=None)
    # Prove the old credential really opens this envelope before rotating.
    decrypt_envelope(blob, passphrase=old_passphrase)
    header_core = {
        key: header.get(key) for key in ("format", "kind", "created_at", "payload_nonce")
    }
    aad = _envelope_aad(header_core)
    salt = secrets.token_bytes(16)
    wraps = header["wraps"]
    assert isinstance(wraps, dict)
    wraps["passphrase"] = {
        "salt": _b64encode(salt),
        "scrypt": {"n": _SCRYPT_N, "r": _SCRYPT_R, "p": _SCRYPT_P},
        **_wrap_dek(
            _passphrase_key(new_passphrase, salt, _SCRYPT_N, _SCRYPT_R, _SCRYPT_P),
            b"healthy-v2-passphrase",
            dek,
            aad,
        ),
    }
    header_bytes = json.dumps(header, sort_keys=True, separators=(",", ":")).encode("utf-8")
    prefix = ENCRYPTED_MAGIC_V2 + len(header_bytes).to_bytes(4, "big") + header_bytes
    # The payload tag binds the header, so re-tag under the same DEK.
    new_tag = hmac.new(
        _derive_key(dek, b"healthy-v2-mac"), prefix + ciphertext, hashlib.sha256
    ).digest()
    rotated = prefix + ciphertext + new_tag
    decrypt_envelope(rotated, passphrase=new_passphrase)
    return rotated


def macos_keychain_key(*, create: bool) -> bytes:
    """Read (or first create) the wrapping key in the macOS Keychain.

    Creation fails closed off macOS: without a Keychain there is no
    dual wrap, and silently degrading to passphrase-only would break the
    custody decision. Passphrase-only restore works anywhere.
    """
    if sys.platform != "darwin":
        raise LocalDataError(
            "Dual-wrapped encrypted backups require the macOS Keychain; "
            "creation fails closed on this platform. Passphrase restore "
            "of an existing backup still works."
        )
    found = subprocess.run(  # noqa: S603 - fixed argv, no shell
        [
            "/usr/bin/security",
            "find-generic-password",
            "-s",
            KEYCHAIN_SERVICE,
            "-a",
            KEYCHAIN_ACCOUNT,
            "-w",
        ],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    if found.returncode == 0 and found.stdout.strip():
        try:
            key = base64.b64decode(found.stdout.strip(), validate=True)
        except (binascii.Error, ValueError) as error:
            raise LocalDataError(
                "The Healthy Keychain wrapping key is malformed; nothing was written."
            ) from error
        _validate_keychain_key(key)
        return key
    if not create:
        raise LocalDataError(
            "No Healthy wrapping key exists in the macOS Keychain; restore "
            "with --passphrase instead. Nothing was changed."
        )
    key = secrets.token_bytes(32)
    # Note: `security add-generic-password -w` briefly exposes the value
    # in argv to same-user processes; accepted under the ADR-0005
    # threat model (malware as the owner is out of scope).
    added = subprocess.run(  # noqa: S603 - fixed argv, no shell
        [
            "/usr/bin/security",
            "add-generic-password",
            "-s",
            KEYCHAIN_SERVICE,
            "-a",
            KEYCHAIN_ACCOUNT,
            "-w",
            _b64encode(key),
        ],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    if added.returncode != 0:
        raise LocalDataError(
            "Could not store the Healthy wrapping key in the macOS Keychain; nothing was written."
        )
    return key


def _is_encrypted_file(path: Path) -> bool:
    with path.open("rb") as handle:
        header = handle.read(max(len(ENCRYPTED_MAGIC), len(ENCRYPTED_MAGIC_V2)))
    return header[: len(ENCRYPTED_MAGIC)] == ENCRYPTED_MAGIC or (
        header[: len(ENCRYPTED_MAGIC_V2)] == ENCRYPTED_MAGIC_V2
    )


def _is_dual_wrapped_file(path: Path) -> bool:
    with path.open("rb") as handle:
        return handle.read(len(ENCRYPTED_MAGIC_V2)) == ENCRYPTED_MAGIC_V2


def _manifest_path(path: Path) -> Path:
    return path.with_name(f"{path.name}{MANIFEST_SUFFIX}")


def _write_manifest(path: Path, *, kind: str, encrypted: bool) -> Path:
    payload = path.read_bytes()
    manifest = {
        "format": 1,
        "kind": kind,
        "encrypted": encrypted,
        "sha256": hashlib.sha256(payload).hexdigest(),
        "size_bytes": len(payload),
        "created_at": datetime.now(UTC).isoformat(),
    }
    manifest_path = _manifest_path(path)
    descriptor, staged_name = tempfile.mkstemp(
        prefix=".healthy-manifest-", suffix=".json", dir=path.parent
    )
    staged = Path(staged_name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(manifest, handle, indent=2, sort_keys=True)
            handle.write("\n")
        staged.chmod(0o600)
        try:
            os.link(staged, manifest_path)
        except FileExistsError as error:
            raise LocalDataError(
                f"Refusing to overwrite the existing manifest: {manifest_path}."
            ) from error
        manifest_path.chmod(0o600)
        return manifest_path
    finally:
        staged.unlink(missing_ok=True)


def _verify_manifest_if_present(path: Path) -> bool:
    """Refuse restore when a sidecar manifest disagrees with the file."""
    manifest_path = _manifest_path(path)
    if not manifest_path.exists() and not manifest_path.is_symlink():
        return False
    if manifest_path.is_symlink() or not manifest_path.is_file():
        raise LocalDataError(
            f"Backup manifest is not a regular file: {manifest_path}; restore refused."
        )
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise LocalDataError(
            f"Backup manifest cannot be read or parsed: {manifest_path}; restore refused."
        ) from error
    if (
        not isinstance(manifest, dict)
        or manifest.get("format") != 1
        or not isinstance(manifest.get("sha256"), str)
        or not isinstance(manifest.get("size_bytes"), int)
    ):
        raise LocalDataError(
            f"Backup manifest has an unsupported format: {manifest_path}; restore refused."
        )
    payload = path.read_bytes()
    if len(payload) != manifest["size_bytes"] or not hmac.compare_digest(
        hashlib.sha256(payload).hexdigest(), manifest["sha256"]
    ):
        raise LocalDataError(
            "Backup checksum does not match its manifest; the file may be "
            "corrupted or tampered with, so restore was refused and the "
            "current database was not changed."
        )
    return True


def _safety_retention() -> int:
    configured = os.getenv(SAFETY_RETENTION_ENV, "").strip()
    if not configured:
        return DEFAULT_SAFETY_RETENTION
    try:
        retention = int(configured)
    except ValueError as error:
        raise LocalDataError(f"{SAFETY_RETENTION_ENV} must be a positive integer.") from error
    if retention < 1:
        raise LocalDataError(f"{SAFETY_RETENTION_ENV} must be at least 1.")
    return retention


def _prune_safety_copies(directory: Path, *, keep: int, protect: Path) -> list[Path]:
    copies = sorted(
        directory.glob("healthy-before-restore-*.sqlite3.enc"),
        key=lambda candidate: (candidate.stat().st_mtime_ns, candidate.name),
    )
    excess = copies[: max(0, len(copies) - keep)]
    removed: list[Path] = []
    for candidate in excess:
        if candidate == protect:
            continue
        try:
            candidate.unlink()
            _manifest_path(candidate).unlink(missing_ok=True)
        except OSError as error:
            raise LocalDataError(
                f"Could not prune the old safety copy {candidate}; nothing was restored."
            ) from error
        removed.append(candidate)
    return removed


def _make_private_directory(directory: Path) -> Path:
    resolved = directory.expanduser().resolve()
    missing: list[Path] = []
    current = resolved
    while not current.exists():
        missing.append(current)
        current = current.parent
    if not current.is_dir():
        raise LocalDataError(f"Backup location is not a directory: {current}.")
    for path in reversed(missing):
        try:
            path.mkdir(mode=0o700)
        except FileExistsError:
            if not path.is_dir():
                raise LocalDataError(f"Backup location is not a directory: {path}.") from None
    if not resolved.is_dir():
        raise LocalDataError(f"Backup location is not a directory: {resolved}.")
    if stat.S_IMODE(resolved.stat().st_mode) & 0o077:
        raise LocalDataError(
            f"Backup folder permissions must be private (0700): {resolved}. "
            "Choose a private folder."
        )
    return resolved


def _new_backup_path(directory: Path, label: str, *, suffix: str = ".sqlite3") -> Path:
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    return directory / f"healthy-{label}-{stamp}-{secrets.token_hex(4)}{suffix}"


def _copy_database(source: Path, destination: Path) -> None:
    source_connection: sqlite3.Connection | None = None
    destination_connection: sqlite3.Connection | None = None
    try:
        source_connection = sqlite3.connect(_sqlite_uri(source), uri=True, timeout=30)
        destination_connection = sqlite3.connect(destination, timeout=30)
        source_connection.backup(destination_connection, pages=256, sleep=0.05)
        destination_connection.commit()
    except sqlite3.Error as error:
        raise LocalDataError(
            "Could not copy the SQLite database; no live database was changed."
        ) from error
    finally:
        if destination_connection is not None:
            destination_connection.close()
        if source_connection is not None:
            source_connection.close()


def _create_snapshot(
    source: Path,
    backup_directory: Path,
    *,
    label: str,
    destination: Path | None = None,
    suffix: str = ".sqlite3",
    require_current_schema: bool,
    encrypt: Callable[[bytes], bytes] | None = None,
    verify_decrypt: Callable[[bytes], bytes] | None = None,
) -> Path:
    directory = _make_private_directory(backup_directory)
    backup_path = destination or _new_backup_path(directory, label, suffix=suffix)
    if backup_path.parent.resolve() != directory:
        raise LocalDataError("The backup file must be inside the selected backup folder.")

    descriptor, staged_name = tempfile.mkstemp(
        prefix=".healthy-backup-",
        suffix=".sqlite3",
        dir=directory,
    )
    os.close(descriptor)
    staged = Path(staged_name)
    final_staged: Path | None = None
    try:
        _copy_database(source, staged)
        _validate_database(staged, require_current_schema=require_current_schema)
        publish = staged
        if encrypt is not None:
            plaintext = staged.read_bytes()
            blob = encrypt(plaintext)
            # Prove the envelope decrypts back to the exact snapshot bytes
            # before anything is published; a backup that cannot be read
            # back must never replace the operator's confidence.
            if verify_decrypt is not None and verify_decrypt(blob) != plaintext:
                raise LocalDataError(
                    "The encrypted backup did not verify against its "
                    "snapshot; nothing was published."
                )
            descriptor, final_name = tempfile.mkstemp(
                prefix=".healthy-encrypted-",
                suffix=".sqlite3.enc",
                dir=directory,
            )
            final_staged = Path(final_name)
            with os.fdopen(descriptor, "wb") as handle:
                handle.write(blob)
            final_staged.chmod(0o600)
            publish = final_staged
        try:
            os.link(publish, backup_path)
        except FileExistsError as error:
            raise LocalDataError(
                f"Refusing to overwrite the existing backup file: {backup_path}. "
                "Choose another backup folder."
            ) from error
        except OSError as error:
            raise LocalDataError(
                "The backup folder does not support safe, non-overwriting file creation."
            ) from error
        try:
            backup_path.chmod(0o600)
            _write_manifest(backup_path, kind=label, encrypted=encrypt is not None)
        except LocalDataError, OSError:
            backup_path.unlink(missing_ok=True)
            raise
        return backup_path
    finally:
        staged.unlink(missing_ok=True)
        if final_staged is not None:
            final_staged.unlink(missing_ok=True)


def create_backup(
    database_url: str,
    backup_directory: Path,
    *,
    passphrase: str,
    keychain_key: bytes,
) -> Path:
    """Create a dual-wrapped encrypted backup (H6); never plaintext."""
    _validate_passphrase(passphrase)
    _validate_keychain_key(keychain_key)
    database_path = sqlite_database_path(database_url)
    with database_operation_lock(database_url):
        if not database_path.is_file():
            raise LocalDataError(
                f"Healthy database not found at {database_path}. "
                "Run `make local` once before backing up."
            )
        _validate_database(database_path, require_current_schema=True)
        return _create_snapshot(
            database_path,
            backup_directory,
            label="backup",
            suffix=".sqlite3.enc",
            require_current_schema=True,
            encrypt=lambda plaintext: encrypt_envelope(
                plaintext,
                kind="backup",
                passphrase=passphrase,
                keychain_key=keychain_key,
            ),
            verify_decrypt=lambda blob: decrypt_envelope(blob, passphrase=passphrase),
        )


def _restore_source_path(path: Path) -> Path:
    candidate = path.expanduser()
    try:
        file_stat = candidate.lstat()
    except OSError as error:
        raise LocalDataError(f"Backup file cannot be read: {candidate}.") from error
    if stat.S_ISLNK(file_stat.st_mode) or not stat.S_ISREG(file_stat.st_mode):
        raise LocalDataError("Choose a regular Healthy backup file, not a folder or symbolic link.")
    return candidate.resolve()


def inspect_backup(backup_file: Path) -> BackupInspection:
    """Read-only check of a backup's encryption and permission status.

    A plain SQLite header proves the file is unencrypted. Its absence only
    proves the file is not plain SQLite (it may be encrypted, corrupt, or
    not a Healthy backup at all), so it is never reported as "encrypted".
    """
    source = _restore_source_path(backup_file)
    try:
        with source.open("rb") as handle:
            header = handle.read(
                max(len(SQLITE_FILE_HEADER), len(ENCRYPTED_MAGIC), len(ENCRYPTED_MAGIC_V2))
            )
        mode = stat.S_IMODE(source.stat().st_mode)
    except OSError as error:
        raise LocalDataError(f"Backup file cannot be read: {source}.") from error
    dual_wrapped = header[: len(ENCRYPTED_MAGIC_V2)] == ENCRYPTED_MAGIC_V2
    return BackupInspection(
        path=source,
        is_plain_sqlite=header[: len(SQLITE_FILE_HEADER)] == SQLITE_FILE_HEADER,
        permissions_private=not mode & 0o077,
        # Our own magic headers are the only things ever reported as
        # encrypted; any other non-SQLite file stays "cannot confirm".
        is_healthy_encrypted=dual_wrapped or header[: len(ENCRYPTED_MAGIC)] == ENCRYPTED_MAGIC,
        is_dual_wrapped=dual_wrapped,
    )


def _migration_url(path: Path) -> str:
    return URL.create("sqlite+pysqlite", database=str(path)).render_as_string(hide_password=False)


def _upgrade_staged_database(path: Path) -> None:
    config = Config(str(ALEMBIC_CONFIG))
    config.set_main_option("script_location", str(ROOT / "migrations"))
    previous_url = os.environ.get("HEALTHY_DATABASE_URL")
    os.environ["HEALTHY_DATABASE_URL"] = _migration_url(path)
    try:
        command.upgrade(config, "head")
    except Exception as error:
        raise LocalDataError(
            "This Healthy backup could not be upgraded to the installed version; "
            "the current database was left unchanged."
        ) from error
    finally:
        if previous_url is None:
            os.environ.pop("HEALTHY_DATABASE_URL", None)
        else:
            os.environ["HEALTHY_DATABASE_URL"] = previous_url


def _file_identity(path: Path) -> tuple[int, int, int, int] | None:
    try:
        current = path.stat()
    except FileNotFoundError:
        return None
    return (current.st_dev, current.st_ino, current.st_size, current.st_mtime_ns)


def _checkpoint_database(database_path: Path) -> None:
    try:
        with closing(sqlite3.connect(database_path, timeout=5)) as connection:
            result = connection.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
            if result is not None and result[0] != 0:
                raise LocalDataError(
                    "The database is still busy. Stop all Healthy processes and retry the restore."
                )
    except sqlite3.Error as error:
        raise LocalDataError(
            "Could not safely close the current SQLite database; it was not replaced."
        ) from error


def restore_database(
    database_url: str,
    backup_file: Path,
    backup_directory: Path,
    *,
    confirm: Callable[[RestorePlan], bool],
    passphrase: str | None = None,
    keychain_key: bytes | None = None,
    source_passphrase: str | None = None,
) -> RestoreResult:
    """Restore a backup, saving a dual-wrapped safety copy first (H6).

    ``passphrase`` + ``keychain_key`` wrap the new safety copy (both
    required when replacing an existing database). A v2 source decrypts
    with ``source_passphrase`` when given (off-site path), otherwise
    with ``keychain_key``. A legacy v1 safety copy still decrypts with
    HEALTHY_BACKUP_KEY. Missing credentials fail closed before prompting.
    """
    database_path = sqlite_database_path(database_url)
    source = _restore_source_path(backup_file)
    if source == database_path:
        raise LocalDataError("The backup file cannot be the live database file.")
    if not database_path.parent.is_dir():
        raise LocalDataError(f"Database folder is missing: {database_path.parent}.")
    _verify_manifest_if_present(source)
    source_dual_wrapped = _is_dual_wrapped_file(source)
    source_encrypted = _is_encrypted_file(source)

    with database_operation_lock(database_url):
        current_identity = _file_identity(database_path)
        # Fail closed before staging or prompting: replacing an existing
        # database requires a dual-wrapped safety copy (both credentials),
        # and an encrypted source requires its credential.
        if current_identity is not None:
            if passphrase is None or keychain_key is None:
                raise LocalDataError(
                    "Restore over an existing database requires a "
                    "dual-wrapped safety copy, but the Healthy passphrase "
                    "and/or Keychain key were not supplied; nothing was changed."
                )
            _validate_passphrase(passphrase)
            _validate_keychain_key(keychain_key)
        legacy_key: bytes | None = None
        if source_dual_wrapped:
            if source_passphrase is None and keychain_key is None:
                raise LocalDataError(
                    "Restoring an encrypted backup requires the Keychain "
                    "key or --passphrase; nothing was changed."
                )
        elif source_encrypted:
            legacy_key = _require_backup_key("Restoring a legacy encrypted safety copy")
        stage_descriptor, stage_name = tempfile.mkstemp(
            prefix=".healthy-restore-",
            suffix=".sqlite3",
            dir=database_path.parent,
        )
        os.close(stage_descriptor)
        staged = Path(stage_name)
        staged_exists = True
        try:
            if source_dual_wrapped:
                staged.write_bytes(
                    decrypt_envelope(
                        source.read_bytes(),
                        passphrase=source_passphrase,
                        keychain_key=None if source_passphrase is not None else keychain_key,
                    )
                )
                staged.chmod(0o600)
            elif source_encrypted:
                if legacy_key is None:  # pragma: no cover - guarded above
                    raise LocalDataError("Legacy encrypted safety copy requires a key.")
                staged.write_bytes(_decrypt_bytes(legacy_key, source.read_bytes()))
                staged.chmod(0o600)
            else:
                _copy_database(source, staged)
            _validate_database(staged, require_current_schema=False)
            _upgrade_staged_database(staged)
            _validate_database(staged, require_current_schema=True)

            safety_backup: Path | None = None
            if current_identity is not None:
                safety_directory = backup_directory.expanduser().resolve()
                safety_backup = _new_backup_path(
                    safety_directory, "before-restore", suffix=".sqlite3.enc"
                )
            plan = RestorePlan(source=source, target=database_path, safety_backup=safety_backup)
            if not confirm(plan):
                raise RestoreCancelled("Restore cancelled; the current database was not changed.")

            if _file_identity(database_path) != current_identity:
                raise LocalDataError(
                    "The current database changed during confirmation. "
                    "Nothing was restored; review it and retry."
                )
            if current_identity is not None:
                _validate_database(database_path, require_current_schema=False)
                if safety_backup is None:
                    raise LocalDataError("Could not prepare a pre-restore safety copy.")
                assert passphrase is not None and keychain_key is not None
                _create_snapshot(
                    database_path,
                    backup_directory,
                    label="before-restore",
                    destination=safety_backup,
                    require_current_schema=False,
                    encrypt=lambda plaintext: encrypt_envelope(
                        plaintext,
                        kind="before-restore",
                        passphrase=passphrase,
                        keychain_key=keychain_key,
                    ),
                    verify_decrypt=lambda blob: decrypt_envelope(blob, passphrase=passphrase),
                )
                _prune_safety_copies(
                    safety_backup.parent,
                    keep=_safety_retention(),
                    protect=safety_backup,
                )

            if current_identity is not None:
                _checkpoint_database(database_path)
            expected_identity_before_replace = _file_identity(database_path)
            sidecars = [Path(f"{database_path}-wal"), Path(f"{database_path}-shm")]
            if current_identity is None and any(path.exists() for path in sidecars):
                raise LocalDataError(
                    "SQLite sidecar files exist without a database. "
                    "Nothing was restored; inspect the local database first."
                )
            if current_identity is not None:
                for sidecar in sidecars:
                    try:
                        sidecar.unlink(missing_ok=True)
                    except OSError as error:
                        raise LocalDataError(
                            "Could not safely clear SQLite sidecar files; "
                            "the database was not replaced."
                        ) from error

            if _file_identity(database_path) != expected_identity_before_replace:
                raise LocalDataError(
                    "The current database changed before replacement. "
                    "Nothing was restored; review it and retry."
                )
            try:
                os.replace(staged, database_path)
            except OSError as error:
                safety_note = (
                    f" The pre-restore safety copy remains at {safety_backup}."
                    if safety_backup is not None
                    else ""
                )
                raise LocalDataError(
                    "Could not replace the local database atomically; "
                    f"the current database was not changed.{safety_note}"
                ) from error
            staged_exists = False
            return RestoreResult(target=database_path, safety_backup=safety_backup)
        finally:
            if staged_exists:
                staged.unlink(missing_ok=True)


def retire_plaintext_backups(
    backup_directory: Path, *, passphrase: str, keychain_key: bytes
) -> list[Path]:
    """Encrypt every plaintext Healthy backup in place, then remove it.

    Each envelope must decrypt back to the exact original bytes before
    the plaintext is deleted. A pre-existing ``.enc`` twin must match
    its plaintext or the run stops with both untouched. Plaintext and
    encrypted copies do not coexist long-term (ADR-0005 rule 6).
    """
    _validate_passphrase(passphrase)
    _validate_keychain_key(keychain_key)
    directory = _make_private_directory(backup_directory)
    retired: list[Path] = []
    for plain in sorted(directory.glob("healthy-*.sqlite3")):
        if plain.is_symlink() or not plain.is_file():
            continue
        with plain.open("rb") as handle:
            if handle.read(len(SQLITE_FILE_HEADER)) != SQLITE_FILE_HEADER:
                continue
        plaintext = plain.read_bytes()
        encrypted_path = plain.with_name(f"{plain.name}.enc")
        if encrypted_path.exists() or encrypted_path.is_symlink():
            if encrypted_path.is_symlink() or not encrypted_path.is_file():
                raise LocalDataError(
                    f"Refusing to retire {plain.name}: its encrypted twin "
                    "is not a regular file; both were left untouched."
                )
            if decrypt_envelope(encrypted_path.read_bytes(), passphrase=passphrase) != plaintext:
                raise LocalDataError(
                    f"Refusing to retire {plain.name}: the existing "
                    "encrypted copy does not match it; both were left untouched."
                )
        else:
            blob = encrypt_envelope(
                plaintext,
                kind="backup",
                passphrase=passphrase,
                keychain_key=keychain_key,
            )
            if decrypt_envelope(blob, passphrase=passphrase) != plaintext:
                raise LocalDataError(
                    f"The encrypted copy of {plain.name} did not verify; "
                    "the plaintext was left untouched."
                )
            descriptor = os.open(encrypted_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            try:
                with os.fdopen(descriptor, "wb") as handle:
                    handle.write(blob)
            except BaseException:
                encrypted_path.unlink(missing_ok=True)
                raise
            encrypted_path.chmod(0o600)
            _write_manifest(encrypted_path, kind="backup", encrypted=True)
        plain.unlink()
        _manifest_path(plain).unlink(missing_ok=True)
        retired.append(encrypted_path)
    return retired


def rewrap_backup_file(path: Path, *, old_passphrase: str, new_passphrase: str) -> Path:
    """Rotate one backup's passphrase wrap in place; refresh its manifest."""
    source = _restore_source_path(path)
    if not _is_dual_wrapped_file(source):
        raise LocalDataError("Only dual-wrapped encrypted backups can be re-wrapped.")
    _verify_manifest_if_present(source)
    rotated = rewrap_envelope_passphrase(
        source.read_bytes(), old_passphrase=old_passphrase, new_passphrase=new_passphrase
    )
    descriptor, staged_name = tempfile.mkstemp(
        prefix=".healthy-rewrap-", suffix=".sqlite3.enc", dir=source.parent
    )
    staged = Path(staged_name)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(rotated)
        staged.chmod(0o600)
        os.replace(staged, source)
    finally:
        staged.unlink(missing_ok=True)
    if _manifest_path(source).exists():
        _manifest_path(source).unlink()
        _write_manifest(source, kind="backup", encrypted=True)
    return source


def _backup_directory_from_environment() -> Path:
    configured = os.getenv(BACKUP_DIR_ENV)
    if configured:
        return Path(configured).expanduser()
    return Path.home() / ".healthy" / "backups"


def _restore_prompt(plan: RestorePlan) -> bool:
    print("Healthy restore will replace the local database after validating this backup.")
    print(f"Backup file: {plan.source}")
    print(f"Database to replace: {plan.target}")
    print("Only restore backups you created; the safety copy below protects the current database.")
    if plan.safety_backup is None:
        print("The database does not exist yet; there is no current database to snapshot.")
    else:
        print(f"A private pre-restore safety copy will be saved at: {plan.safety_backup}")
        print(ENCRYPTED_SAFETY_NOTICE)
    expected = f"RESTORE {plan.target.name}"
    try:
        response = input(f"Type `{expected}` to continue: ").strip()
    except EOFError:
        response = ""
    if response != expected:
        print("Restore cancelled; the current database was not changed.")
        return False
    return True


def _prompt_passphrase(prompt: str) -> str:
    """Read a passphrase from the terminal with echo off; never argv/env."""
    try:
        return getpass.getpass(prompt)
    except EOFError as error:
        raise LocalDataError("Passphrase input was cancelled; nothing was changed.") from error


def _prompt_confirmed_passphrase() -> str:
    passphrase = _prompt_passphrase("Healthy backup passphrase: ")
    _validate_passphrase(passphrase)
    if _prompt_passphrase("Repeat passphrase: ") != passphrase:
        raise LocalDataError("Passphrases do not match; nothing was written.")
    return passphrase


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="healthy-local-data",
        description="Create or restore private local Healthy SQLite backups.",
    )
    subcommands = parser.add_subparsers(dest="operation", required=True)
    prepare_parser = subcommands.add_parser(
        "prepare",
        help="create or verify the private local Healthy data directory",
    )
    prepare_parser.add_argument(
        "--directory", required=True, type=Path, help="private local Healthy data directory"
    )
    subcommands.add_parser(
        "backup",
        help="create a dual-wrapped encrypted backup (Keychain + passphrase prompt)",
    )
    subcommands.add_parser(
        "generate-backup-key",
        help="print a new base64 HEALTHY_BACKUP_KEY value (store it privately)",
    )
    inspect_parser = subcommands.add_parser(
        "inspect-backup",
        help="read-only check of a backup's encryption and permission status",
    )
    inspect_parser.add_argument(
        "--file", required=True, type=Path, help="Healthy SQLite backup file"
    )
    restore_parser = subcommands.add_parser(
        "restore",
        help="validate and restore a backup after an explicit terminal confirmation",
    )
    restore_parser.add_argument(
        "--file", required=True, type=Path, help="Healthy SQLite backup file"
    )
    restore_parser.add_argument(
        "--passphrase",
        action="store_true",
        help="decrypt the source with the passphrase instead of the Keychain",
    )
    subcommands.add_parser(
        "retire-plaintext-backups",
        help="encrypt plaintext backups in the backup folder, then remove them",
    )
    rewrap_parser = subcommands.add_parser(
        "rewrap-backup",
        help="rotate one encrypted backup to a new passphrase",
    )
    rewrap_parser.add_argument(
        "--file", required=True, type=Path, help="dual-wrapped encrypted backup file"
    )
    args = parser.parse_args(argv)

    try:
        if args.operation == "generate-backup-key":
            print(base64.b64encode(secrets.token_bytes(32)).decode("ascii"))
            print(
                "Store this key in a private location; Healthy never saves it, "
                "and safety copies cannot be restored without it.",
                file=sys.stderr,
            )
            return 0

        if args.operation == "prepare":
            data_directory = _make_private_directory(args.directory)
            print(f"Healthy local data directory ready: {data_directory}")
            return 0

        if args.operation == "inspect-backup":
            inspection = inspect_backup(args.file)
            print(f"Backup file: {inspection.path}")
            if inspection.is_dual_wrapped:
                print("Encryption: encrypted backup (dual-wrapped: macOS Keychain + passphrase).")
            elif inspection.is_healthy_encrypted:
                print("Encryption: Healthy encrypted safety copy (legacy v1).")
            elif inspection.is_plain_sqlite:
                print("Encryption: unencrypted (plain SQLite).")
                print(UNENCRYPTED_BACKUP_NOTICE)
            else:
                print(
                    "Encryption: not plain SQLite; the file may be encrypted, "
                    "corrupt, or not a Healthy backup, and cannot be restored as-is."
                )
            if inspection.permissions_private:
                print("Permissions: private (not accessible by other users).")
            else:
                print("Warning: permissions allow other users to access this backup file.")
            recognizable = inspection.is_plain_sqlite or inspection.is_healthy_encrypted
            return 0 if recognizable and inspection.permissions_private else 2

        database_url = os.getenv("HEALTHY_DATABASE_URL", "")
        backup_directory = _backup_directory_from_environment()
        if args.operation == "backup":
            backup_path = create_backup(
                database_url,
                backup_directory,
                passphrase=_prompt_confirmed_passphrase(),
                keychain_key=macos_keychain_key(create=True),
            )
            print(f"Healthy encrypted backup created: {backup_path}")
            print(ENCRYPTED_BACKUP_NOTICE)
            return 0

        if args.operation == "retire-plaintext-backups":
            retired = retire_plaintext_backups(
                backup_directory,
                passphrase=_prompt_confirmed_passphrase(),
                keychain_key=macos_keychain_key(create=True),
            )
            for encrypted_path in retired:
                print(f"Retired plaintext backup into: {encrypted_path}")
            print(f"Plaintext backups retired: {len(retired)}")
            return 0

        if args.operation == "rewrap-backup":
            old_passphrase = _prompt_passphrase("Current Healthy backup passphrase: ")
            new_passphrase = _prompt_confirmed_passphrase()
            rewrap_backup_file(
                args.file, old_passphrase=old_passphrase, new_passphrase=new_passphrase
            )
            print(f"Backup re-wrapped under the new passphrase: {args.file}")
            return 0

        passphrase = _prompt_confirmed_passphrase()
        restore_result = restore_database(
            database_url,
            args.file,
            backup_directory,
            confirm=_restore_prompt,
            passphrase=passphrase,
            keychain_key=macos_keychain_key(create=True),
            source_passphrase=passphrase if args.passphrase else None,
        )
    except RestoreCancelled:
        return 0
    except LocalDataError as error:
        print(f"Healthy backup/restore error: {error}", file=sys.stderr)
        return 2
    except OSError as error:
        reason = error.strerror or "the local path is not accessible"
        print(
            "Healthy backup/restore error: Could not access the local database or backup "
            f"path: {reason}.",
            file=sys.stderr,
        )
        return 2

    print(f"Healthy database restored: {restore_result.target}")
    if restore_result.safety_backup is not None:
        print(f"Pre-restore safety copy: {restore_result.safety_backup}")
        print(ENCRYPTED_SAFETY_NOTICE)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
