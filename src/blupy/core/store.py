"""Persistent, encrypted storage for named account sessions.

Sessions are written as AES-256-GCM encrypted files (mode 0600, directory
0700) under the platform user-data directory. The file key comes from:

* ``keyring``: a random master key kept in the OS keyring (default when a
  real keyring backend is available);
* ``passphrase``: scrypt over a user passphrase, salted per file;
* ``memory``: nothing is written to disk (tests, short-lived scripts).

The account name is bound into each file as AEAD associated data, so files
cannot be swapped between accounts. Deleting a session overwrites the file
with random bytes before unlinking it (best effort: copy-on-write file systems
and SSD wear levelling may keep old blocks).
"""

from __future__ import annotations

import base64
import contextlib
import hashlib
import hmac
import json
import os
import threading
from abc import ABC, abstractmethod
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

from ..exceptions import PassphraseRequiredError, SessionStoreError
from .config import BluConfig
from .session import SessionState

MAGIC = b"BLUPY\x01"
KEYRING_SERVICE = "blupy"
KEYRING_ENTRY = "session-file-key"
SALT_SIZE = 16
NONCE_SIZE = 12


class KeyProvider(ABC):
    """Supplies the 32-byte file key for a given per-file salt."""

    kind: int = 0

    @abstractmethod
    def key_for(self, salt: bytes) -> bytes:
        """Return the file key for ``salt``."""


class KeyringKeyProvider(KeyProvider):
    """Master key held in the OS keyring; per-file keys are HMAC-derived from it."""

    kind = 1

    def __init__(self, service: str = KEYRING_SERVICE, entry: str = KEYRING_ENTRY) -> None:
        self._service = service
        self._entry = entry
        self._master: bytes | None = None
        self._lock = threading.Lock()

    def _load_master(self) -> bytes:
        import keyring

        with self._lock:
            if self._master is not None:
                return self._master
            stored = keyring.get_password(self._service, self._entry)
            if stored is None:
                fresh = os.urandom(32)
                keyring.set_password(self._service, self._entry, base64.b64encode(fresh).decode())
                self._master = fresh
            else:
                self._master = base64.b64decode(stored)
            if len(self._master) != 32:
                raise SessionStoreError("keyring master key has the wrong length")
            return self._master

    def key_for(self, salt: bytes) -> bytes:
        return hmac.new(self._load_master(), b"blupy-file-key" + salt, hashlib.sha256).digest()


class PassphraseKeyProvider(KeyProvider):
    """scrypt(passphrase, salt) with n=2**15, r=8, p=1."""

    kind = 2

    def __init__(self, passphrase: str) -> None:
        if not passphrase:
            raise PassphraseRequiredError("an empty session passphrase is not allowed")
        self._passphrase = passphrase.encode("utf-8")
        self._cache: dict[bytes, bytes] = {}

    def key_for(self, salt: bytes) -> bytes:
        if salt not in self._cache:
            kdf = Scrypt(salt=salt, length=32, n=2**15, r=8, p=1)
            self._cache[salt] = kdf.derive(self._passphrase)
        return self._cache[salt]

    def __repr__(self) -> str:
        return "PassphraseKeyProvider(<hidden>)"


class SessionBackend(ABC):
    """Raw byte storage for serialized sessions plus a small index."""

    @abstractmethod
    def read(self, name: str) -> bytes | None:
        """The stored plaintext for ``name``, or ``None``."""

    @abstractmethod
    def write(self, name: str, data: bytes) -> None:
        """Store ``data`` for ``name``."""

    @abstractmethod
    def delete(self, name: str) -> None:
        """Remove ``name`` securely; a missing entry is not an error."""

    @abstractmethod
    def read_index(self) -> dict[str, object]:
        """The non-secret index: ``{"current": str|None, "accounts": [str]}``."""

    @abstractmethod
    def write_index(self, index: dict[str, object]) -> None:
        """Replace the index."""


class MemoryBackend(SessionBackend):
    """Keeps sessions in process memory only."""

    def __init__(self) -> None:
        self._items: dict[str, bytes] = {}
        self._index: dict[str, object] = {"current": None, "accounts": []}

    def read(self, name: str) -> bytes | None:
        return self._items.get(name)

    def write(self, name: str, data: bytes) -> None:
        self._items[name] = data

    def delete(self, name: str) -> None:
        self._items.pop(name, None)

    def read_index(self) -> dict[str, object]:
        return dict(self._index)

    def write_index(self, index: dict[str, object]) -> None:
        self._index = dict(index)


def _write_all(fd: int, data: bytes) -> None:
    view = memoryview(data)
    while view:
        written = os.write(fd, view)
        view = view[written:]


def _write_private(path: Path, data: bytes) -> None:
    """Atomically write ``data`` to ``path`` with mode 0600."""
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        _write_all(fd, data)
        os.fsync(fd)
    finally:
        os.close(fd)
    os.replace(tmp, path)
    os.chmod(path, 0o600)


def secure_delete(path: Path) -> None:
    """Overwrite ``path`` with random bytes, fsync, then unlink it."""
    if not path.exists():
        return
    size = path.stat().st_size
    fd = os.open(path, os.O_WRONLY)
    try:
        _write_all(fd, os.urandom(max(size, 1)))
        os.fsync(fd)
    finally:
        os.close(fd)
    path.unlink()


class EncryptedFileBackend(SessionBackend):
    """One AES-256-GCM encrypted file per account."""

    def __init__(self, directory: Path, keys: KeyProvider) -> None:
        self._dir = directory
        self._keys = keys

    def _ensure_dir(self) -> None:
        self._dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        with contextlib.suppress(PermissionError):
            os.chmod(self._dir, 0o700)

    def _path(self, name: str) -> Path:
        digest = hashlib.sha256(name.encode("utf-8")).hexdigest()[:32]
        return self._dir / f"{digest}.session"

    def read(self, name: str) -> bytes | None:
        path = self._path(name)
        if not path.exists():
            return None
        blob = path.read_bytes()
        header = len(MAGIC) + 1 + SALT_SIZE
        if len(blob) < header + NONCE_SIZE + 16 or not blob.startswith(MAGIC):
            raise SessionStoreError(f"session file for {name!r} is not a BluPy session")
        kind = blob[len(MAGIC)]
        if kind != self._keys.kind:
            raise SessionStoreError(
                f"session file for {name!r} was written with a different key source"
            )
        salt = blob[len(MAGIC) + 1 : header]
        nonce, sealed = blob[header : header + NONCE_SIZE], blob[header + NONCE_SIZE :]
        aad = blob[:header] + name.encode("utf-8")
        try:
            return AESGCM(self._keys.key_for(salt)).decrypt(nonce, sealed, aad)
        except InvalidTag as exc:
            raise SessionStoreError(
                f"could not decrypt the session for {name!r} (wrong passphrase or key?)"
            ) from exc

    def write(self, name: str, data: bytes) -> None:
        self._ensure_dir()
        salt = os.urandom(SALT_SIZE)
        head = MAGIC + bytes([self._keys.kind]) + salt
        nonce = os.urandom(NONCE_SIZE)
        sealed = AESGCM(self._keys.key_for(salt)).encrypt(nonce, data, head + name.encode("utf-8"))
        _write_private(self._path(name), head + nonce + sealed)

    def delete(self, name: str) -> None:
        secure_delete(self._path(name))

    def read_index(self) -> dict[str, object]:
        path = self._dir / "index.json"
        if not path.exists():
            return {"current": None, "accounts": []}
        try:
            data = json.loads(path.read_text("utf-8"))
        except ValueError as exc:
            raise SessionStoreError("session index is corrupt") from exc
        if not isinstance(data, dict):
            raise SessionStoreError("session index is corrupt")
        return data

    def write_index(self, index: dict[str, object]) -> None:
        self._ensure_dir()
        _write_private(self._dir / "index.json", json.dumps(index).encode("utf-8"))


def keyring_usable() -> bool:
    """Whether a real (non-fail, positive priority) keyring backend is active."""
    try:
        import keyring
        from keyring.backends import fail
    except ImportError:
        return False
    backend = keyring.get_keyring()
    if isinstance(backend, fail.Keyring):
        return False
    return float(getattr(backend, "priority", 0)) > 0


def default_data_dir() -> Path:
    """The platform user-data directory for BluPy."""
    from platformdirs import user_data_dir

    return Path(user_data_dir("blupy", appauthor=False))


class SessionStore:
    """Named sessions on top of a :class:`SessionBackend`."""

    def __init__(self, backend: SessionBackend) -> None:
        self.backend = backend
        self._lock = threading.Lock()

    @classmethod
    def from_config(cls, config: BluConfig) -> SessionStore:
        """Pick a backend according to ``config.session_backend``."""
        mode = config.session_backend
        if mode == "memory":
            return cls(MemoryBackend())
        directory = Path(config.data_dir) if config.data_dir else default_data_dir()
        directory = directory / "sessions"
        if mode == "auto":
            mode = "keyring" if keyring_usable() else "passphrase"
        if mode == "keyring":
            if not keyring_usable():
                raise SessionStoreError("session_backend='keyring' but no usable OS keyring")
            return cls(EncryptedFileBackend(directory, KeyringKeyProvider()))
        if not config.session_passphrase:
            raise PassphraseRequiredError(
                "no usable OS keyring: set BLU_SESSION_PASSPHRASE (or session_passphrase=...) "
                "to encrypt sessions on disk, or use session_backend='memory'"
            )
        keys = PassphraseKeyProvider(config.session_passphrase)
        return cls(EncryptedFileBackend(directory, keys))

    def load(self, name: str | None = None) -> SessionState | None:
        """The session for ``name`` (or the current one), or ``None``."""
        target = name or self.current()
        if not target:
            return None
        raw = self.backend.read(target)
        if raw is None:
            return None
        try:
            data = json.loads(raw.decode("utf-8"))
        except ValueError as exc:
            raise SessionStoreError(f"session for {target!r} is not valid JSON") from exc
        return SessionState.from_json(data)

    def save(self, state: SessionState, name: str | None = None) -> None:
        """Store ``state`` under ``name`` (default: its username) and make it current."""
        target = name or state.username
        payload = json.dumps(state.to_json()).encode("utf-8")
        with self._lock:
            self.backend.write(target, payload)
            index = self.backend.read_index()
            accounts = [str(a) for a in _as_list(index.get("accounts"))]
            if target not in accounts:
                accounts.append(target)
            self.backend.write_index({"current": target, "accounts": accounts})

    def delete(self, name: str) -> None:
        """Securely delete the session for ``name``."""
        with self._lock:
            self.backend.delete(name)
            index = self.backend.read_index()
            accounts = [str(a) for a in _as_list(index.get("accounts")) if a != name]
            current = index.get("current")
            if current == name:
                current = accounts[0] if accounts else None
            self.backend.write_index({"current": current, "accounts": accounts})

    def accounts(self) -> list[str]:
        """Names of every stored session."""
        return [str(a) for a in _as_list(self.backend.read_index().get("accounts"))]

    def current(self) -> str | None:
        """Name of the most recently saved session."""
        value = self.backend.read_index().get("current")
        return str(value) if value else None


def _as_list(value: object) -> list[object]:
    return list(value) if isinstance(value, list) else []
