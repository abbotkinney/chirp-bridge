import tempfile
import unittest
from pathlib import Path

from prudence import (
    DuplicateRecord, EvidenceReceipt, FutureClock, InvalidRecord,
    LocalIdentity, PrudenceStore, ReceiptRejected, SignedPost,
)


class PrudenceTrustTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "prudence.sqlite3"
        self.now = 1_800_000_000_000
        self.clock = lambda: self.now
        self.author = LocalIdentity.generate()
        self.witness = LocalIdentity.generate()
        self.other = LocalIdentity.generate()
        self.store = PrudenceStore(
            self.path, max_clock_skew_ms=5_000, max_receipts=2,
            trusted_issuers=[self.witness.peer.peer_id], clock_ms=self.clock,
        )

    def tearDown(self):
        self.tmp.cleanup()

    def make_post(self, record_id="r-1", **overrides):
        payload = {"expected_action": "verify", "expected_outcome": "pass"}
        payload.update(overrides)
        return SignedPost.create(
            self.author, record_id, self.now, 0, payload
        )

    def test_ed25519_identity_and_signature(self):
        restored = LocalIdentity.from_private_bytes(self.author.private_bytes())
        self.assertEqual(restored.peer.peer_id, self.author.peer.peer_id)
        self.assertTrue(restored.peer.verify(b"test", restored.sign(b"test")))
        self.assertFalse(restored.peer.verify(b"changed", restored.sign(b"test")))

    def test_post_persists_across_reopen(self):
        post = self.make_post()
        digest = self.store.submit_post(post, self.author.peer)
        reopened = PrudenceStore(self.path, clock_ms=self.clock)
        self.assertEqual(reopened.get_post("r-1")["subject_hash"], digest)

    def test_duplicate_record_id_rejected(self):
        self.store.submit_post(self.make_post(), self.author.peer)
        with self.assertRaises(DuplicateRecord):
            self.store.submit_post(self.make_post(), self.author.peer)

    def test_future_hlc_rejected(self):
        post = SignedPost.create(
            self.author, "future", self.now + 5_001, 0,
            {"expected_action": "verify", "expected_outcome": "pass"},
        )
        with self.assertRaises(FutureClock):
            self.store.submit_post(post, self.author.peer)
        self.assertIsNone(self.store.get_post("future"))

    def test_tampered_post_signature_rejected(self):
        post = self.make_post()
        tampered = SignedPost(
            post.record_id, post.author_peer_id, post.hlc_wall_ms,
            post.hlc_logical, {"expected_action": "delete", "expected_outcome": "pass"},
            post.signature_b64,
        )
        with self.assertRaises(InvalidRecord):
            self.store.submit_post(tampered, self.author.peer)

    def test_bound_receipt_accepted(self):
        post = self.make_post()
        digest = self.store.submit_post(post, self.author.peer)
        receipt = EvidenceReceipt.create(
            self.witness, "r-1", digest, "verify", "pass"
        )
        self.assertEqual(self.store.submit_receipt(receipt, self.witness.peer), 1)
        self.assertEqual(self.store.receipt_count("r-1"), 1)

    def test_receipt_wrong_subject_rejected(self):
        post = self.make_post()
        self.store.submit_post(post, self.author.peer)
        receipt = EvidenceReceipt.create(
            self.witness, "r-1", "0" * 64, "verify", "pass"
        )
        with self.assertRaises(ReceiptRejected):
            self.store.submit_receipt(receipt, self.witness.peer)
        self.assertEqual(self.store.receipt_count("r-1"), 0)

    def test_receipt_wrong_action_or_outcome_rejected(self):
        post = self.make_post()
        digest = self.store.submit_post(post, self.author.peer)
        bad = EvidenceReceipt.create(self.witness, "r-1", digest, "delete", "pass")
        with self.assertRaises(ReceiptRejected):
            self.store.submit_receipt(bad, self.witness.peer)
        bad = EvidenceReceipt.create(self.witness, "r-1", digest, "verify", "fail")
        with self.assertRaises(ReceiptRejected):
            self.store.submit_receipt(bad, self.witness.peer)
        self.assertEqual(self.store.receipt_count("r-1"), 0)

    def test_author_cannot_witness_self(self):
        post = self.make_post()
        digest = self.store.submit_post(post, self.author.peer)
        receipt = EvidenceReceipt.create(self.author, "r-1", digest, "verify", "pass")
        with self.assertRaises(ReceiptRejected):
            self.store.submit_receipt(receipt, self.author.peer)

    def test_untrusted_witness_rejected(self):
        post = self.make_post()
        digest = self.store.submit_post(post, self.author.peer)
        receipt = EvidenceReceipt.create(self.other, "r-1", digest, "verify", "pass")
        with self.assertRaises(ReceiptRejected):
            self.store.submit_receipt(receipt, self.other.peer)

    def test_duplicate_witness_rejected(self):
        post = self.make_post()
        digest = self.store.submit_post(post, self.author.peer)
        receipt = EvidenceReceipt.create(self.witness, "r-1", digest, "verify", "pass")
        self.store.submit_receipt(receipt, self.witness.peer)
        with self.assertRaises(ReceiptRejected):
            self.store.submit_receipt(receipt, self.witness.peer)

    def test_receipt_limit_enforced(self):
        post = self.make_post()
        digest = self.store.submit_post(post, self.author.peer)
        self.store.submit_receipt(
            EvidenceReceipt.create(self.witness, "r-1", digest, "verify", "pass"),
            self.witness.peer,
        )
        second = LocalIdentity.generate()
        # Trusted issuer policy is fixed at store creation; use a second store
        # with both issuers to test the receipt ceiling.
        store = PrudenceStore(
            self.path, max_clock_skew_ms=5_000, max_receipts=1,
            trusted_issuers=[self.witness.peer.peer_id], clock_ms=self.clock,
        )
        with self.assertRaises(ReceiptRejected):
            store.submit_receipt(
                EvidenceReceipt.create(second, "r-1", digest, "verify", "pass"),
                second.peer,
            )


if __name__ == "__main__":
    unittest.main()
