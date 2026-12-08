"""Encrypted, restart-stable storage for Oscar's Ed25519 identity.

The passphrase is supplied by an OS keychain/Android Keystore adapter callback.
This module never stores the passphrase or writes an unencrypted private key.
"""
from __future__ import annotations

import os
import secrets
import stat
import tempfile
from pathlib import Path
from typing import Callable

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

from prudence import LocalIdentity

MAGIC = b"OSCARID1"
SALT_BYTES = 16
NONCE_BYTES = 12
KEY_BYTES = 32
PBKDF2_ITERATIONS = 600_000
MAX_VAULT_BYTES = 1024


class IdentityVaultError(Exception):
    """Identity could not be safely loaded or persisted."""


class IdentityVault:
    """Load or atomically create one encrypted identity file with mode 0600."""

    def __init__(self, path: str | Path, passphrase_provider: Callable[[], str]):
        if not callable(passphrase_provider):
            raise ValueError("passphrase_provider callback is required")
        self.path = Path(path)
        self.passphrase_provider = passphrase_provider

    def _passphrase(self) -> bytes:
        value = self.passphrase_provider()
        if not isinstance(value, str) or len(value) < 12:
            raise IdentityVaultError("vault passphrase must contain at least 12 characters")
        if "\\x00" in value:
            raise IdentityVaultError("vault passphrase contains an invalid character")
        return value.encode("utf-8")

    @staticmethod
    def _derive(passphrase: bytes, salt: bytes) -> bytes:
        kdf = PBKDF2HMAC(
            algorithm=hashes.SHA256(), length=KEY_BYTES,
            salt=salt, iterations=PBKDF2_ITERATIONS,
        )
        return kdf.derive(passphrase)

    def _encode(self, identity: LocalIdentity, passphrase: bytes) -> bytes:
        salt = secrets.token_bytes(SALT_BYTES)
        nonce = secrets.token_bytes(NONCE_BYTES)
        key = self._derive(passphrase, salt)
        ciphertext = AESGCM(key).encrypt(nonce, identity.private_bytes(), MAGIC)
        return MAGIC + salt + nonce + ciphertext

    def _read_identity(self, passphrase: bytes) -> LocalIdentity:
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
        try:
            fd = os.open(self.path, flags)
        except FileNotFoundError:
            raise
        except OSError as exc:
            raise IdentityVaultError("identity vault cannot be opened safely") from exc
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode):
                raise IdentityVaultError("identity vault must be a regular file")
            if info.st_mode & 0o077:
                raise IdentityVaultError("identity vault permissions must be 0600")
            if info.st_size < len(MAGIC) + SALT_BYTES + NONCE_BYTES + 16 or info.st_size > MAX_VAULT_BYTES:
                raise IdentityVaultError("identity vault size is invalid")
            chunks = []
            remaining = MAX_VAULT_BYTES + 1
            while remaining:
                chunk = os.read(fd, min(remaining, 4096))
                if not chunk:
                    break
                chunks.append(chunk)
                remaining -= len(chunk)
            raw = b"".join(chunks)
        finally:
            os.close(fd)
        if not raw.startswith(MAGIC):
            raise IdentityVaultError("identity vault format is unsupported")
        offset = len(MAGIC)
        salt = raw[offset:offset + SALT_BYTES]
        offset += SALT_BYTES
        nonce = raw[offset:offset + NONCE_BYTES]
        offset += NONCE_BYTES
        ciphertext = raw[offset:]
        try:
            key = self._derive(passphrase, salt)
            private_bytes = AESGCM(key).decrypt(nonce, ciphertext, MAGIC)
            return LocalIdentity.from_private_bytes(private_bytes)
        except Exception as exc:
            raise IdentityVaultError("identity vault authentication failed; identity was not replaced") from exc

    def _create_exclusive(self, encrypted: bytes) -> bool:
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd, temporary = tempfile.mkstemp(prefix=".oscar-identity-", dir=self.path.parent)
        try:
            os.fchmod(fd, 0o600)
            with os.fdopen(fd, "wb", closefd=True) as stream:
                stream.write(encrypted)
                stream.flush()
                os.fsync(stream.fileno())
            try:
                # Hard-link creation is atomic and refuses to overwrite an existing identity.
                os.link(temporary, self.path)
            except FileExistsError:
                return False
            try:
                directory_fd = os.open(self.path.parent, os.O_RDONLY)
                try:
                    os.fsync(directory_fd)
                finally:
                    os.close(directory_fd)
            except OSError:
                pass
            return True
        finally:
            try:
                os.unlink(temporary)
            except FileNotFoundError:
                pass

    def load_or_create(self) -> LocalIdentity:
        """Return the existing identity, or atomically create one if absent.

        A corrupt vault or wrong passphrase is a hard error; it never silently
        generates a replacement identity that would strand existing grants.
        """
        passphrase = self._passphrase()
        try:
            return self._read_identity(passphrase)
        except FileNotFoundError:
            identity = LocalIdentity.generate()
            encrypted = self._encode(identity, passphrase)
            if self._create_exclusive(encrypted):
                return identity
            # Another process won the creation race. Load its stable identity.
            return self._read_identity(passphrase)
