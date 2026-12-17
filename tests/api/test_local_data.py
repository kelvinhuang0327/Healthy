from __future__ import annotations

import base64
import hashlib
import json
import os
import sqlite3
import stat
from contextlib import closing
from pathlib import Path

import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory
from healthy.infrastructure import models as _models  # noqa: F401
from healthy.infrastructure.database import Base
from healthy.local_data import (
    LocalDataError,
    RestoreCancelled,
    RestorePlan,
    _backup_key_from_environment,
    _decrypt_bytes,
    _encrypt_bytes,
    _manifest_path,
    _prune_safety_copies,
    _restore_prompt,
    database_operation_lock,
    decrypt_envelope,
    encrypt_envelope,
    inspect_backup,
    retire_plaintext_backups,
    rewrap_backup_file,
    rewrap_envelope_passphrase,
    sqlite_database_path,
)
from healthy.local_data import create_backup as _create_backup
from healthy.local_data import (
    main as local_data_main,
)
from healthy.local_data import restore_database as _restore_database
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL

ROOT = Path(__file__).resolve().parents[2]
TEST_BACKUP_KEY = bytes(range(32))
TEST_PASSPHRASE = "synthetic-healthy-passphrase"  # noqa: S105 - synthetic test value
TEST_KEYCHAIN_KEY = bytes(reversed(range(32)))


def create_backup(database_url, backup_directory, **kwargs):
    kwargs.setdefault("passphrase", TEST_PASSPHRASE)
    kwargs.setdefault("keychain_key", TEST_KEYCHAIN_KEY)
    return _create_backup(database_url, backup_directory, **kwargs)


def restore_database(database_url, backup_file, backup_directory, **kwargs):
    kwargs.setdefault("passphrase", TEST_PASSPHRASE)
    kwargs.setdefault("keychain_key", TEST_KEYCHAIN_KEY)
    return _restore_database(database_url, backup_file, backup_directory, **kwargs)


@pytest.fixture(autouse=True)
def _backup_key_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Restore over an existing database fails closed without a key (H7)."""
    monkeypatch.setenv("HEALTHY_BACKUP_KEY", base64.b64encode(TEST_BACKUP_KEY).decode("ascii"))
    monkeypatch.delenv("HEALTHY_SAFETY_COPY_RETENTION", raising=False)


def _database_url(path: Path) -> str:
    return URL.create("sqlite+pysqlite", database=str(path)).render_as_string(hide_password=False)


def _create_healthy_database(path: Path, marker: str) -> None:
    engine = create_engine(_database_url(path))
    try:
        Base.metadata.create_all(engine)
        config = Config(str(ROOT / "migrations" / "alembic.ini"))
        config.set_main_option("script_location", str(ROOT / "migrations"))
        head = ScriptDirectory.from_config(config).get_current_head()
        assert head is not None
        with engine.begin() as connection:
            connection.execute(
                text("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL PRIMARY KEY)")
            )
            connection.execute(
                text("INSERT INTO alembic_version(version_num) VALUES (:version)"),
                {"version": head},
            )
            connection.execute(text("CREATE TABLE synthetic_probe (value TEXT NOT NULL)"))
            connection.execute(
                text("INSERT INTO synthetic_probe(value) VALUES (:value)"),
                {"value": marker},
            )
    finally:
        engine.dispose()


def _safety_marker(path: Path) -> str:
    """Decrypt an encrypted safety copy to a temp file and read its marker."""
    plaintext = decrypt_envelope(path.read_bytes(), passphrase=TEST_PASSPHRASE)
    assert plaintext.startswith(b"SQLite format 3\x00")
    decrypted = path.with_name(f"{path.name}.decrypted-test")
    decrypted.write_bytes(plaintext)
    try:
        return _marker(decrypted)
    finally:
        decrypted.unlink(missing_ok=True)


def _marker(path: Path) -> str:
    with closing(sqlite3.connect(path)) as connection, connection:
        result = connection.execute("SELECT value FROM synthetic_probe").fetchone()
    assert result is not None
    return str(result[0])


def test_prepare_command_creates_private_local_data_directory(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    data_directory = tmp_path / ".healthy"

    assert local_data_main(["prepare", "--directory", str(data_directory)]) == 0

    assert data_directory.is_dir()
    assert stat.S_IMODE(data_directory.stat().st_mode) == 0o700
    assert "Healthy local data directory ready" in capsys.readouterr().out


def test_backup_creates_private_non_overwriting_sqlite_snapshot(tmp_path: Path) -> None:
    database = tmp_path / "healthy.db"
    backup_directory = tmp_path / "private-backups"
    _create_healthy_database(database, "synthetic source")

    first = create_backup(_database_url(database), backup_directory)
    second = create_backup(_database_url(database), backup_directory)

    assert first != second
    assert first.is_file() and second.is_file()
    assert stat.S_IMODE(first.stat().st_mode) == 0o600
    assert stat.S_IMODE(backup_directory.stat().st_mode) == 0o700
    assert _safety_marker(first) == "synthetic source"
    assert not first.read_bytes().startswith(b"SQLite format 3\x00")


def test_backup_refuses_a_backup_folder_open_to_other_users(tmp_path: Path) -> None:
    database = tmp_path / "healthy.db"
    backup_directory = tmp_path / "shared-backups"
    _create_healthy_database(database, "synthetic source")
    backup_directory.mkdir(mode=0o700)
    backup_directory.chmod(0o755)

    with pytest.raises(LocalDataError, match="permissions must be private"):
        create_backup(_database_url(database), backup_directory)

    assert list(backup_directory.iterdir()) == []


def test_backup_and_restore_require_the_app_database_lock(tmp_path: Path) -> None:
    database = tmp_path / "healthy.db"
    source = tmp_path / "selected.sqlite3"
    _create_healthy_database(database, "synthetic source")
    _create_healthy_database(source, "synthetic backup")
    database_url = _database_url(database)

    with database_operation_lock(database_url):
        with pytest.raises(LocalDataError, match="Stop the local app"):
            create_backup(database_url, tmp_path / "backups")
        with pytest.raises(LocalDataError, match="Stop the local app"):
            restore_database(
                database_url,
                source,
                tmp_path / "backups",
                confirm=lambda _plan: pytest.fail("restore prompted while the app lock was held"),
            )


def test_backup_collision_does_not_overwrite_existing_file(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database = tmp_path / "healthy.db"
    backup_directory = tmp_path / "private-backups"
    backup_directory.mkdir(mode=0o700)
    occupied = backup_directory / "reserved.sqlite3"
    occupied.write_bytes(b"keep existing synthetic file")
    _create_healthy_database(database, "synthetic source")
    monkeypatch.setattr(
        "healthy.local_data._new_backup_path",
        lambda _directory, _label, suffix=".sqlite3": occupied,
    )

    with pytest.raises(LocalDataError, match="Refusing to overwrite"):
        create_backup(_database_url(database), backup_directory)

    assert occupied.read_bytes() == b"keep existing synthetic file"


def test_restore_prompt_requires_exact_database_confirmation(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    plan = RestorePlan(
        source=tmp_path / "backup.sqlite3",
        target=tmp_path / "healthy.db",
        safety_backup=tmp_path / "healthy-before-restore.sqlite3",
    )
    monkeypatch.setattr("builtins.input", lambda _prompt: "RESTORE healthy.db")
    assert _restore_prompt(plan)
    output = capsys.readouterr().out
    assert "safety copy is dual-wrapped encrypted" in output
    monkeypatch.setattr("builtins.input", lambda _prompt: "RESTORE")
    assert not _restore_prompt(plan)


def test_inspect_backup_reports_dual_wrapped_encrypted_backup(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    database = tmp_path / "healthy.db"
    _create_healthy_database(database, "synthetic source")
    backup = create_backup(_database_url(database), tmp_path / "private-backups")

    inspection = inspect_backup(backup)

    assert inspection.path == backup.resolve()
    assert not inspection.is_plain_sqlite
    assert inspection.is_healthy_encrypted
    assert inspection.is_dual_wrapped
    assert inspection.permissions_private
    assert backup.name.endswith(".sqlite3.enc")
    assert b"synthetic source" not in backup.read_bytes()
    assert local_data_main(["inspect-backup", "--file", str(backup)]) == 0
    output = capsys.readouterr().out
    assert "Encryption: encrypted backup (dual-wrapped" in output
    assert "Permissions: private" in output


def test_inspect_backup_flags_permissions_open_to_other_users(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    database = tmp_path / "healthy.db"
    _create_healthy_database(database, "synthetic source")
    backup = create_backup(_database_url(database), tmp_path / "private-backups")
    backup.chmod(0o644)

    assert not inspect_backup(backup).permissions_private
    assert local_data_main(["inspect-backup", "--file", str(backup)]) == 2
    assert "permissions allow other users" in capsys.readouterr().out


def test_inspect_backup_does_not_claim_non_sqlite_file_is_encrypted(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    candidate = tmp_path / "unknown.sqlite3"
    candidate.write_bytes(b"synthetic non-sqlite content")
    candidate.chmod(0o600)

    assert not inspect_backup(candidate).is_plain_sqlite
    assert local_data_main(["inspect-backup", "--file", str(candidate)]) == 2
    output = capsys.readouterr().out
    assert "not plain SQLite" in output
    assert "Encryption: unencrypted" not in output


def test_inspect_backup_rejects_missing_and_symlink_files(tmp_path: Path) -> None:
    target = tmp_path / "backup.sqlite3"
    target.write_bytes(b"SQLite format 3\x00synthetic")
    link = tmp_path / "link.sqlite3"
    link.symlink_to(target)

    with pytest.raises(LocalDataError):
        inspect_backup(tmp_path / "missing.sqlite3")
    with pytest.raises(LocalDataError):
        inspect_backup(link)


def test_cancelled_restore_does_not_change_database_or_create_safety_copy(
    tmp_path: Path,
) -> None:
    database = tmp_path / "healthy.db"
    source = tmp_path / "selected.sqlite3"
    backup_directory = tmp_path / "private-backups"
    _create_healthy_database(database, "current synthetic data")
    _create_healthy_database(source, "backup synthetic data")

    seen_plans = []
    with pytest.raises(RestoreCancelled):
        restore_database(
            _database_url(database),
            source,
            backup_directory,
            confirm=lambda plan: seen_plans.append(plan) or False,
        )

    assert len(seen_plans) == 1
    assert seen_plans[0].target == database.resolve()
    assert seen_plans[0].safety_backup is not None
    assert _marker(database) == "current synthetic data"
    assert not backup_directory.exists()
    assert not list(tmp_path.glob(".healthy-restore-*.sqlite3"))


def test_restore_keeps_pre_restore_copy_and_uses_validated_backup(tmp_path: Path) -> None:
    database = tmp_path / "healthy.db"
    source = tmp_path / "selected.sqlite3"
    backup_directory = tmp_path / "private-backups"
    _create_healthy_database(database, "current synthetic data")
    _create_healthy_database(source, "backup synthetic data")
    plans = []

    result = restore_database(
        _database_url(database),
        source,
        backup_directory,
        confirm=lambda plan: plans.append(plan) or True,
    )

    assert len(plans) == 1
    assert result.target == database.resolve()
    assert result.safety_backup == plans[0].safety_backup
    assert result.safety_backup is not None and result.safety_backup.is_file()
    assert stat.S_IMODE(result.safety_backup.stat().st_mode) == 0o600
    assert _marker(database) == "backup synthetic data"
    assert _safety_marker(result.safety_backup) == "current synthetic data"


def test_backup_restore_round_trip_drill(tmp_path: Path) -> None:
    """Restore drill: a backup produced by create_backup restores the data
    as of backup time, even after the live database changes."""
    database = tmp_path / "healthy.db"
    backup_directory = tmp_path / "private-backups"
    _create_healthy_database(database, "data at backup time")

    backup = create_backup(_database_url(database), backup_directory)

    with closing(sqlite3.connect(database)) as connection, connection:
        connection.execute("UPDATE synthetic_probe SET value = ?", ("changed after backup",))
    assert _marker(database) == "changed after backup"

    result = restore_database(
        _database_url(database),
        backup,
        backup_directory,
        confirm=lambda _plan: True,
    )

    assert _marker(database) == "data at backup time"
    assert result.safety_backup is not None
    assert _safety_marker(result.safety_backup) == "changed after backup"
    with closing(sqlite3.connect(database)) as connection, connection:
        assert connection.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []


def test_invalid_restore_file_leaves_database_untouched(tmp_path: Path) -> None:
    database = tmp_path / "healthy.db"
    invalid_backup = tmp_path / "not-a-database.sqlite3"
    invalid_backup.write_text("synthetic invalid input", encoding="utf-8")
    _create_healthy_database(database, "current synthetic data")
    confirmation_called = False

    def confirm(_plan) -> bool:
        nonlocal confirmation_called
        confirmation_called = True
        return True

    with pytest.raises(LocalDataError):
        restore_database(
            _database_url(database),
            invalid_backup,
            tmp_path / "private-backups",
            confirm=confirm,
        )

    assert not confirmation_called
    assert _marker(database) == "current synthetic data"
    assert not (tmp_path / "private-backups").exists()


@pytest.mark.parametrize(
    "database_url",
    [
        "sqlite+pysqlite:///:memory:",
        "postgresql+psycopg://example.invalid/healthy",
        "not a database URL",
    ],
)
def test_local_backup_rejects_non_file_or_non_sqlite_configuration(database_url: str) -> None:
    with pytest.raises(LocalDataError):
        sqlite_database_path(database_url)


# --- H7: encrypted safety copy + 0600 + retention; H8: manifest/checksum ---


def test_safety_copy_is_encrypted_private_and_manifested(tmp_path: Path) -> None:
    database = tmp_path / "healthy.db"
    source = tmp_path / "selected.sqlite3"
    backup_directory = tmp_path / "private-backups"
    _create_healthy_database(database, "current synthetic data")
    _create_healthy_database(source, "backup synthetic data")

    previous_umask = os.umask(0)
    try:
        result = restore_database(
            _database_url(database),
            source,
            backup_directory,
            confirm=lambda _plan: True,
        )
    finally:
        os.umask(previous_umask)

    assert result.safety_backup is not None
    safety = result.safety_backup
    assert safety.name.endswith(".sqlite3.enc")
    assert not safety.read_bytes().startswith(b"SQLite format 3\x00")
    assert b"current synthetic data" not in safety.read_bytes()
    assert stat.S_IMODE(safety.stat().st_mode) == 0o600
    manifest_path = _manifest_path(safety)
    assert stat.S_IMODE(manifest_path.stat().st_mode) == 0o600
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest["kind"] == "before-restore"
    assert manifest["encrypted"] is True
    assert manifest["sha256"] == hashlib.sha256(safety.read_bytes()).hexdigest()
    assert manifest["size_bytes"] == safety.stat().st_size
    inspection = inspect_backup(safety)
    assert inspection.is_healthy_encrypted
    assert inspection.is_dual_wrapped
    assert not inspection.is_plain_sqlite
    assert inspection.permissions_private
    assert local_data_main(["inspect-backup", "--file", str(safety)]) == 0
    assert _safety_marker(safety) == "current synthetic data"


def test_backup_writes_manifest_and_is_encrypted(tmp_path: Path) -> None:
    """H6: regular backups are dual-wrapped encrypted, manifest checksummed."""
    database = tmp_path / "healthy.db"
    _create_healthy_database(database, "synthetic source")

    backup = create_backup(_database_url(database), tmp_path / "private-backups")

    manifest = json.loads(_manifest_path(backup).read_text(encoding="utf-8"))
    assert manifest["kind"] == "backup"
    assert manifest["encrypted"] is True
    assert manifest["sha256"] == hashlib.sha256(backup.read_bytes()).hexdigest()
    assert stat.S_IMODE(_manifest_path(backup).stat().st_mode) == 0o600


@pytest.mark.parametrize(
    "credentials",
    [
        {"passphrase": None, "keychain_key": TEST_KEYCHAIN_KEY},
        {"passphrase": TEST_PASSPHRASE, "keychain_key": None},
        {"passphrase": None, "keychain_key": None},
        {"passphrase": "short", "keychain_key": TEST_KEYCHAIN_KEY},
        {"passphrase": TEST_PASSPHRASE, "keychain_key": b"too short"},
    ],
)
def test_restore_without_dual_wrap_credentials_fails_closed(
    tmp_path: Path,
    credentials: dict,
) -> None:
    database = tmp_path / "healthy.db"
    source = tmp_path / "selected.sqlite3"
    backup_directory = tmp_path / "private-backups"
    _create_healthy_database(database, "current synthetic data")
    _create_healthy_database(source, "backup synthetic data")

    with pytest.raises(LocalDataError):
        restore_database(
            _database_url(database),
            source,
            backup_directory,
            confirm=lambda _plan: pytest.fail("must fail before prompting"),
            **credentials,
        )

    assert _marker(database) == "current synthetic data"
    assert not backup_directory.exists()


@pytest.mark.parametrize(
    "tamper",
    [
        "magic",
        "nonce",
        "ciphertext",
        "tag",
        "truncate",
        "append",
    ],
)
def test_encrypted_safety_copy_tampering_fails_closed(tamper: str) -> None:
    blob = bytearray(_encrypt_bytes(TEST_BACKUP_KEY, b"synthetic plaintext"))
    if tamper == "magic":
        blob[0] ^= 0xFF
    elif tamper == "nonce":
        blob[20] ^= 0xFF
    elif tamper == "ciphertext":
        blob[-40] ^= 0xFF
    elif tamper == "tag":
        blob[-1] ^= 0xFF
    elif tamper == "truncate":
        blob = blob[:-1]
    else:
        blob += b"x"

    with pytest.raises(LocalDataError):
        _decrypt_bytes(TEST_BACKUP_KEY, bytes(blob))


def test_encrypted_safety_copy_wrong_key_fails_closed() -> None:
    blob = _encrypt_bytes(TEST_BACKUP_KEY, b"synthetic plaintext")
    with pytest.raises(LocalDataError, match="failed authentication"):
        _decrypt_bytes(bytes(reversed(range(32))), blob)
    assert _decrypt_bytes(TEST_BACKUP_KEY, blob) == b"synthetic plaintext"


def test_restore_from_encrypted_safety_copy_drill(tmp_path: Path) -> None:
    """Restore drill (H8 runbook): undo a restore using its safety copy."""
    database = tmp_path / "healthy.db"
    source = tmp_path / "selected.sqlite3"
    backup_directory = tmp_path / "private-backups"
    _create_healthy_database(database, "before first restore")
    _create_healthy_database(source, "first restore data")

    first = restore_database(
        _database_url(database),
        source,
        backup_directory,
        confirm=lambda _plan: True,
    )
    assert _marker(database) == "first restore data"
    assert first.safety_backup is not None

    second = restore_database(
        _database_url(database),
        first.safety_backup,
        backup_directory,
        confirm=lambda _plan: True,
    )

    assert _marker(database) == "before first restore"
    assert second.safety_backup is not None
    assert _safety_marker(second.safety_backup) == "first restore data"


@pytest.mark.parametrize(
    "corruption",
    ["checksum", "size", "invalid-json", "unsupported-format", "symlink-manifest"],
)
def test_restore_refuses_manifest_checksum_mismatch(
    tmp_path: Path,
    corruption: str,
) -> None:
    database = tmp_path / "healthy.db"
    backup_directory = tmp_path / "private-backups"
    _create_healthy_database(database, "data at backup time")
    backup = create_backup(_database_url(database), backup_directory)
    with closing(sqlite3.connect(database)) as connection, connection:
        connection.execute("UPDATE synthetic_probe SET value = ?", ("current data",))
    manifest_path = _manifest_path(backup)
    if corruption == "checksum":
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest["sha256"] = "0" * 64
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    elif corruption == "size":
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest["size_bytes"] += 1
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    elif corruption == "invalid-json":
        manifest_path.write_text("not json", encoding="utf-8")
    elif corruption == "unsupported-format":
        manifest_path.write_text(json.dumps({"format": 99}), encoding="utf-8")
    else:
        target = tmp_path / "elsewhere.json"
        target.write_text(manifest_path.read_text(encoding="utf-8"), encoding="utf-8")
        manifest_path.unlink()
        manifest_path.symlink_to(target)

    with pytest.raises(LocalDataError, match="restore refused|checksum does not match"):
        restore_database(
            _database_url(database),
            backup,
            backup_directory,
            confirm=lambda _plan: pytest.fail("must refuse before prompting"),
        )

    assert _marker(database) == "current data"


def test_restore_refuses_tampered_backup_file_with_manifest(tmp_path: Path) -> None:
    database = tmp_path / "healthy.db"
    backup_directory = tmp_path / "private-backups"
    _create_healthy_database(database, "data at backup time")
    backup = create_backup(_database_url(database), backup_directory)
    payload = bytearray(backup.read_bytes())
    payload[-1] ^= 0xFF
    backup.write_bytes(bytes(payload))

    with pytest.raises(LocalDataError, match="checksum does not match"):
        restore_database(
            _database_url(database),
            backup,
            backup_directory,
            confirm=lambda _plan: pytest.fail("must refuse before prompting"),
        )

    assert _marker(database) == "data at backup time"


@pytest.mark.parametrize(
    ("existing", "keep", "expected_remaining"),
    [(0, 5, 0), (3, 5, 3), (5, 5, 5), (8, 5, 5), (4, 1, 1), (4, 2, 2)],
)
def test_safety_copy_retention_prunes_oldest(
    tmp_path: Path,
    existing: int,
    keep: int,
    expected_remaining: int,
) -> None:
    directory = tmp_path / "private-backups"
    directory.mkdir(mode=0o700)
    copies = []
    for index in range(existing):
        copy = directory / f"healthy-before-restore-2026010{index}T000000Z-aaaa.sqlite3.enc"
        copy.write_bytes(b"synthetic")
        copy.chmod(0o600)
        _manifest_path(copy).write_text("{}", encoding="utf-8")
        os.utime(copy, ns=(index + 1, index + 1))
        copies.append(copy)
    protect = copies[-1] if copies else directory / "none.sqlite3.enc"

    removed = _prune_safety_copies(directory, keep=keep, protect=protect)

    remaining = sorted(directory.glob("healthy-before-restore-*.sqlite3.enc"))
    assert len(remaining) == expected_remaining
    assert len(removed) == existing - expected_remaining
    if copies:
        assert protect in remaining
    for gone in removed:
        assert not _manifest_path(gone).exists()


def test_restore_applies_safety_retention_from_environment(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("HEALTHY_SAFETY_COPY_RETENTION", "2")
    database = tmp_path / "healthy.db"
    source = tmp_path / "selected.sqlite3"
    backup_directory = tmp_path / "private-backups"
    _create_healthy_database(database, "current synthetic data")
    _create_healthy_database(source, "backup synthetic data")

    for _ in range(3):
        restore_database(
            _database_url(database),
            source,
            backup_directory,
            confirm=lambda _plan: True,
        )

    remaining = list(backup_directory.glob("healthy-before-restore-*.sqlite3.enc"))
    assert len(remaining) == 2
    for copy in remaining:
        assert _manifest_path(copy).is_file()


@pytest.mark.parametrize("retention", ["0", "-1", "many"])
def test_invalid_safety_retention_fails_closed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    retention: str,
) -> None:
    monkeypatch.setenv("HEALTHY_SAFETY_COPY_RETENTION", retention)
    database = tmp_path / "healthy.db"
    source = tmp_path / "selected.sqlite3"
    _create_healthy_database(database, "current synthetic data")
    _create_healthy_database(source, "backup synthetic data")

    with pytest.raises(LocalDataError, match="HEALTHY_SAFETY_COPY_RETENTION"):
        restore_database(
            _database_url(database),
            source,
            tmp_path / "private-backups",
            confirm=lambda _plan: True,
        )

    assert _marker(database) == "current synthetic data"


def test_generate_backup_key_command(
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert local_data_main(["generate-backup-key"]) == 0
    generated = capsys.readouterr().out.strip()
    monkeypatch.setenv("HEALTHY_BACKUP_KEY", generated)
    key = _backup_key_from_environment()
    assert key is not None and len(key) == 32


# --- H6: dual-wrapped envelope (Keychain + passphrase, ADR-0005) ---


def test_envelope_decrypts_with_either_credential() -> None:
    blob = encrypt_envelope(
        b"synthetic plaintext",
        kind="backup",
        passphrase=TEST_PASSPHRASE,
        keychain_key=TEST_KEYCHAIN_KEY,
    )
    assert not blob.startswith(b"SQLite format 3\x00")
    assert decrypt_envelope(blob, passphrase=TEST_PASSPHRASE) == b"synthetic plaintext"
    assert decrypt_envelope(blob, keychain_key=TEST_KEYCHAIN_KEY) == b"synthetic plaintext"


@pytest.mark.parametrize(
    "credential",
    [
        {"passphrase": "wrong-passphrase-value"},
        {"keychain_key": bytes(range(32))},
        {},
    ],
)
def test_envelope_wrong_credential_fails_closed(credential: dict) -> None:
    blob = encrypt_envelope(
        b"synthetic plaintext",
        kind="backup",
        passphrase=TEST_PASSPHRASE,
        keychain_key=TEST_KEYCHAIN_KEY,
    )
    with pytest.raises(LocalDataError, match="failed authentication"):
        decrypt_envelope(blob, **credential)


@pytest.mark.parametrize("tamper", ["magic", "header", "ciphertext", "tag", "truncate", "append"])
def test_envelope_tampering_fails_closed(tamper: str) -> None:
    blob = bytearray(
        encrypt_envelope(
            b"synthetic plaintext",
            kind="backup",
            passphrase=TEST_PASSPHRASE,
            keychain_key=TEST_KEYCHAIN_KEY,
        )
    )
    if tamper == "magic":
        blob[0] ^= 0xFF
    elif tamper == "header":
        blob[40] ^= 0xFF
    elif tamper == "ciphertext":
        blob[-40] ^= 0xFF
    elif tamper == "tag":
        blob[-1] ^= 0xFF
    elif tamper == "truncate":
        blob = blob[:-1]
    else:
        blob += b"x"
    with pytest.raises(LocalDataError):
        decrypt_envelope(bytes(blob), passphrase=TEST_PASSPHRASE)
    with pytest.raises(LocalDataError):
        decrypt_envelope(bytes(blob), keychain_key=TEST_KEYCHAIN_KEY)


def test_envelope_rejects_short_passphrase_and_bad_keychain_key() -> None:
    with pytest.raises(LocalDataError, match="at least 12"):
        encrypt_envelope(b"x", kind="backup", passphrase="short", keychain_key=TEST_KEYCHAIN_KEY)
    with pytest.raises(LocalDataError, match="32 bytes"):
        encrypt_envelope(b"x", kind="backup", passphrase=TEST_PASSPHRASE, keychain_key=b"short")


def test_envelope_hostile_scrypt_parameters_fail_closed() -> None:
    blob = encrypt_envelope(
        b"synthetic plaintext",
        kind="backup",
        passphrase=TEST_PASSPHRASE,
        keychain_key=TEST_KEYCHAIN_KEY,
    )
    assert b'"n":32768' in blob
    hostile = blob.replace(b'"n":32768', b'"n":999999')
    with pytest.raises(LocalDataError):
        decrypt_envelope(hostile, passphrase=TEST_PASSPHRASE)


def test_rewrap_rotates_passphrase_and_keeps_keychain_wrap() -> None:
    blob = encrypt_envelope(
        b"synthetic plaintext",
        kind="backup",
        passphrase=TEST_PASSPHRASE,
        keychain_key=TEST_KEYCHAIN_KEY,
    )
    rotated = rewrap_envelope_passphrase(
        blob, old_passphrase=TEST_PASSPHRASE, new_passphrase="new-synthetic-passphrase"
    )
    assert decrypt_envelope(rotated, passphrase="new-synthetic-passphrase") == (
        b"synthetic plaintext"
    )
    assert decrypt_envelope(rotated, keychain_key=TEST_KEYCHAIN_KEY) == (b"synthetic plaintext")
    with pytest.raises(LocalDataError):
        decrypt_envelope(rotated, passphrase=TEST_PASSPHRASE)
    with pytest.raises(LocalDataError):
        rewrap_envelope_passphrase(
            blob,
            old_passphrase="wrong-passphrase-value",
            new_passphrase="new-synthetic-passphrase",
        )


def test_retire_plaintext_backups_encrypts_then_removes(tmp_path: Path) -> None:
    backup_directory = tmp_path / "private-backups"
    backup_directory.mkdir(mode=0o700)
    plain = backup_directory / "healthy-backup-20260101T000000Z-aaaa.sqlite3"
    _create_healthy_database(plain, "retire synthetic data")
    plain.chmod(0o600)
    original = plain.read_bytes()

    retired = retire_plaintext_backups(
        backup_directory, passphrase=TEST_PASSPHRASE, keychain_key=TEST_KEYCHAIN_KEY
    )

    assert len(retired) == 1
    assert not plain.exists()
    assert decrypt_envelope(retired[0].read_bytes(), passphrase=TEST_PASSPHRASE) == original
    assert stat.S_IMODE(retired[0].stat().st_mode) == 0o600
    manifest = json.loads(_manifest_path(retired[0]).read_text(encoding="utf-8"))
    assert manifest["encrypted"] is True


def test_retire_refuses_mismatched_existing_encrypted_twin(tmp_path: Path) -> None:
    backup_directory = tmp_path / "private-backups"
    backup_directory.mkdir(mode=0o700)
    plain = backup_directory / "healthy-backup-20260101T000000Z-aaaa.sqlite3"
    _create_healthy_database(plain, "retire synthetic data")
    plain.chmod(0o600)
    twin = plain.with_name(f"{plain.name}.enc")
    twin.write_bytes(
        encrypt_envelope(
            b"different synthetic bytes",
            kind="backup",
            passphrase=TEST_PASSPHRASE,
            keychain_key=TEST_KEYCHAIN_KEY,
        )
    )
    twin.chmod(0o600)

    with pytest.raises(LocalDataError, match="does not match"):
        retire_plaintext_backups(
            backup_directory, passphrase=TEST_PASSPHRASE, keychain_key=TEST_KEYCHAIN_KEY
        )
    assert plain.exists() and twin.exists()


def test_rewrap_backup_file_refreshes_manifest(tmp_path: Path) -> None:
    database = tmp_path / "healthy.db"
    _create_healthy_database(database, "synthetic source")
    backup = create_backup(_database_url(database), tmp_path / "private-backups")

    rewrap_backup_file(
        backup,
        old_passphrase=TEST_PASSPHRASE,
        new_passphrase="new-synthetic-passphrase",
    )

    manifest = json.loads(_manifest_path(backup).read_text(encoding="utf-8"))
    assert manifest["sha256"] == hashlib.sha256(backup.read_bytes()).hexdigest()
    plaintext = decrypt_envelope(backup.read_bytes(), passphrase="new-synthetic-passphrase")
    assert plaintext.startswith(b"SQLite format 3\x00")


def test_restore_encrypted_backup_with_passphrase_only(tmp_path: Path) -> None:
    """Off-site path: source decrypts by passphrase, no Keychain needed for it."""
    database = tmp_path / "healthy.db"
    backup_directory = tmp_path / "private-backups"
    _create_healthy_database(database, "data at backup time")
    backup = create_backup(_database_url(database), backup_directory)
    with closing(sqlite3.connect(database)) as connection, connection:
        connection.execute("UPDATE synthetic_probe SET value = ?", ("changed",))

    restore_database(
        _database_url(database),
        backup,
        backup_directory,
        confirm=lambda _plan: True,
        keychain_key=bytes(range(32)),  # not the source's keychain key
        source_passphrase=TEST_PASSPHRASE,
    )
    assert _marker(database) == "data at backup time"


def test_restore_legacy_v1_safety_copy_still_works(tmp_path: Path) -> None:
    database = tmp_path / "healthy.db"
    backup_directory = tmp_path / "private-backups"
    legacy_source = tmp_path / "healthy-before-restore-legacy.sqlite3.enc"
    _create_healthy_database(database, "current synthetic data")
    legacy_plain = tmp_path / "legacy-plain.sqlite3"
    _create_healthy_database(legacy_plain, "legacy safety data")
    legacy_source.write_bytes(_encrypt_bytes(TEST_BACKUP_KEY, legacy_plain.read_bytes()))
    legacy_source.chmod(0o600)

    restore_database(
        _database_url(database),
        legacy_source,
        backup_directory,
        confirm=lambda _plan: True,
    )
    assert _marker(database) == "legacy safety data"
