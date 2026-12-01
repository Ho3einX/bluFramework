"""Session persistence: backends, encryption, permissions and deletion."""

from __future__ import annotations

import os
import stat
from pathlib import Path

import pytest

from blupy import BluConfig
from blupy.core.blocks import ProfileScope
from blupy.core.session import OtpChallenge, SessionState
from blupy.core.store import (
    EncryptedFileBackend,
    KeyringKeyProvider,
    MemoryBackend,
    PassphraseKeyProvider,
    SessionStore,
    secure_delete,
)
from blupy.exceptions import PassphraseRequiredError, SessionStoreError


def _state(name: str = "alice") -> SessionState:
    return SessionState(
        username=name,
        device_id="11111111-2222-4333-8444-555555555555",
        secret=bytes(range(32)),
        kid="kid",
        token="a.b.c",
        expires_at=2_000_000_000.0,
        scope=ProfileScope("main", 1, "123456789012345678"),
        pending_otp=OtpChallenge("req", "sess", 1, 2),
        created_at=1_700_000_000.0,
    )


def test_state_json_round_trip() -> None:
    state = _state()
    again = SessionState.from_json(state.to_json())
    assert again == state
    assert "a.b.c" not in repr(state)
    assert "secret" not in repr(state)


def test_bad_schema() -> None:
    with pytest.raises(SessionStoreError):
        SessionState.from_json({"v": 99})
    with pytest.raises(SessionStoreError):
        SessionState.from_json({"v": 1})


def test_memory_store_multiple_accounts() -> None:
    store = SessionStore(MemoryBackend())
    store.save(_state("alice"))
    store.save(_state("bob"))
    assert store.accounts() == ["alice", "bob"]
    assert store.current() == "bob"
    loaded = store.load("alice")
    assert loaded is not None and loaded.username == "alice"
    store.delete("bob")
    assert store.current() == "alice"
    assert store.load("bob") is None


def test_encrypted_file_backend(tmp_path: Path) -> None:
    backend = EncryptedFileBackend(tmp_path / "s", PassphraseKeyProvider("pw"))
    store = SessionStore(backend)
    store.save(_state())
    files = list((tmp_path / "s").glob("*.session"))
    assert len(files) == 1
    data = files[0].read_bytes()
    assert b"alice" not in data and b"a.b.c" not in data
    assert stat.S_IMODE(files[0].stat().st_mode) == 0o600
    assert stat.S_IMODE((tmp_path / "s").stat().st_mode) == 0o700
    assert stat.S_IMODE((tmp_path / "s" / "index.json").stat().st_mode) == 0o600
    loaded = SessionStore(EncryptedFileBackend(tmp_path / "s", PassphraseKeyProvider("pw"))).load()
    assert loaded == _state()


def test_wrong_passphrase_and_tamper(tmp_path: Path) -> None:
    SessionStore(EncryptedFileBackend(tmp_path, PassphraseKeyProvider("pw"))).save(_state())
    with pytest.raises(SessionStoreError):
        SessionStore(EncryptedFileBackend(tmp_path, PassphraseKeyProvider("other"))).load("alice")
    path = next(tmp_path.glob("*.session"))
    blob = bytearray(path.read_bytes())
    blob[-1] ^= 1
    path.write_bytes(bytes(blob))
    with pytest.raises(SessionStoreError):
        SessionStore(EncryptedFileBackend(tmp_path, PassphraseKeyProvider("pw"))).load("alice")


def test_files_are_bound_to_account_name(tmp_path: Path) -> None:
    backend = EncryptedFileBackend(tmp_path, PassphraseKeyProvider("pw"))
    backend.write("alice", b"{}")
    backend.write("bob", b"{}")
    a = backend._path("alice")
    b = backend._path("bob")
    b.write_bytes(a.read_bytes())
    with pytest.raises(SessionStoreError):
        backend.read("bob")


def test_secure_delete(tmp_path: Path) -> None:
    target = tmp_path / "x.session"
    target.write_bytes(b"secret" * 10)
    secure_delete(target)
    assert not target.exists()
    secure_delete(target)


class _MemoryKeyring:
    priority = 1

    def __init__(self) -> None:
        self.items: dict[tuple[str, str], str] = {}

    def get_password(self, service: str, user: str) -> str | None:
        return self.items.get((service, user))

    def set_password(self, service: str, user: str, value: str) -> None:
        self.items[(service, user)] = value


def test_keyring_key_provider(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import keyring

    ring = _MemoryKeyring()
    monkeypatch.setattr(keyring, "get_password", ring.get_password)
    monkeypatch.setattr(keyring, "set_password", ring.set_password)
    store = SessionStore(EncryptedFileBackend(tmp_path, KeyringKeyProvider()))
    store.save(_state())
    assert ("blupy", "session-file-key") in ring.items
    again = SessionStore(EncryptedFileBackend(tmp_path, KeyringKeyProvider()))
    assert again.load("alice") == _state()
    with pytest.raises(SessionStoreError):
        SessionStore(EncryptedFileBackend(tmp_path, PassphraseKeyProvider("pw"))).load("alice")


def test_store_selection(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import blupy.core.store as store_module

    monkeypatch.setattr(store_module, "keyring_usable", lambda: False)
    with pytest.raises(PassphraseRequiredError):
        SessionStore.from_config(BluConfig(data_dir=str(tmp_path)))
    store = SessionStore.from_config(
        BluConfig(data_dir=str(tmp_path), session_passphrase="pw")
    )
    assert isinstance(store.backend, EncryptedFileBackend)
    assert isinstance(SessionStore.from_config(BluConfig(session_backend="memory")).backend,
                      MemoryBackend)
    with pytest.raises(SessionStoreError):
        SessionStore.from_config(BluConfig(data_dir=str(tmp_path), session_backend="keyring"))
    assert os.path.isdir(tmp_path) is True
