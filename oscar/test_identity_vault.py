import os
import tempfile
import unittest
from pathlib import Path

from identity_vault import IdentityVault, IdentityVaultError


class IdentityVaultTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "private" / "oscar.identity"
        self.passphrase = "correct horse battery staple"

    def tearDown(self):
        self.tmp.cleanup()

    def test_identity_survives_restart(self):
        first = IdentityVault(self.path, lambda: self.passphrase).load_or_create()
        second = IdentityVault(self.path, lambda: self.passphrase).load_or_create()
        self.assertEqual(first.peer.peer_id, second.peer.peer_id)

    def test_private_key_is_encrypted_and_file_is_private(self):
        identity = IdentityVault(self.path, lambda: self.passphrase).load_or_create()
        raw = self.path.read_bytes()
        self.assertTrue(raw.startswith(b"OSCARID1"))
        self.assertNotIn(identity.private_bytes(), raw)
        if hasattr(os, "stat"):
            self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)

    def test_wrong_passphrase_does_not_replace_identity(self):
        IdentityVault(self.path, lambda: self.passphrase).load_or_create()
        original = self.path.read_bytes()
        with self.assertRaises(IdentityVaultError):
            IdentityVault(self.path, lambda: "this is the wrong passphrase").load_or_create()
        self.assertEqual(self.path.read_bytes(), original)

    def test_tampered_vault_fails_closed(self):
        IdentityVault(self.path, lambda: self.passphrase).load_or_create()
        raw = bytearray(self.path.read_bytes())
        raw[-1] ^= 0x01
        self.path.write_bytes(raw)
        self.path.chmod(0o600)
        with self.assertRaises(IdentityVaultError):
            IdentityVault(self.path, lambda: self.passphrase).load_or_create()

    def test_weak_passphrase_rejected(self):
        with self.assertRaises(IdentityVaultError):
            IdentityVault(self.path, lambda: "short").load_or_create()
        self.assertFalse(self.path.exists())

    def test_permissive_file_mode_rejected(self):
        IdentityVault(self.path, lambda: self.passphrase).load_or_create()
        self.path.chmod(0o644)
        with self.assertRaisesRegex(IdentityVaultError, "permissions"):
            IdentityVault(self.path, lambda: self.passphrase).load_or_create()

    def test_symlink_vault_rejected(self):
        target = Path(self.tmp.name) / "target"
        target.write_bytes(b"not a vault")
        self.path.parent.mkdir(parents=True)
        self.path.symlink_to(target)
        with self.assertRaises(IdentityVaultError):
            IdentityVault(self.path, lambda: self.passphrase).load_or_create()


if __name__ == "__main__":
    unittest.main()
