import tempfile
import unittest
from pathlib import Path
from prudence import (DuplicateRecord, EvidenceReceipt, FutureClock, InvalidRecord,
                      LocalIdentity, PrudenceStore, ReceiptRejected, SignedPost)

class PrudenceTrustTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "prudence.sqlite3"
        self.now = 1_800_000_000_000
        self.clock = lambda: self.now
        self.author = LocalIdentity.generate()
        self.witness = LocalIdentity.generate()
        self.second = LocalIdentity.generate()
        self.other = LocalIdentity.generate()
        self.store = PrudenceStore(self.path, max_clock_skew_ms=5000,
            max_receipts=2, trusted_issuers=[self.witness.peer.peer_id,
            self.second.peer.peer_id], clock_ms=self.clock)

    def tearDown(self): self.tmp.cleanup()

    def post(self, record_id="r-1"):
        return SignedPost.create(self.author, record_id, self.now, 0,
            {"expected_action":"verify", "expected_outcome":"pass"})

    def receipt(self, identity, digest, action="verify", outcome="pass"):
        return EvidenceReceipt.create(identity, "r-1", digest, action, outcome)

    def test_ed25519_identity_and_signature(self):
        restored = LocalIdentity.from_private_bytes(self.author.private_bytes())
        self.assertEqual(restored.peer.peer_id, self.author.peer.peer_id)
        self.assertTrue(restored.peer.verify(b"test", restored.sign(b"test")))
        self.assertFalse(restored.peer.verify(b"changed", restored.sign(b"test")))

    def test_post_persists_across_reopen(self):
        digest = self.store.submit_post(self.post(), self.author.peer)
        reopened = PrudenceStore(self.path, clock_ms=self.clock)
        self.assertEqual(reopened.get_post("r-1")["subject_hash"], digest)

    def test_duplicate_record_id_rejected(self):
        self.store.submit_post(self.post(), self.author.peer)
        with self.assertRaises(DuplicateRecord):
            self.store.submit_post(self.post(), self.author.peer)

    def test_future_hlc_rejected_without_persisting(self):
        post = SignedPost.create(self.author, "future", self.now+5001, 0,
            {"expected_action":"verify", "expected_outcome":"pass"})
        with self.assertRaises(FutureClock):
            self.store.submit_post(post, self.author.peer)
        self.assertIsNone(self.store.get_post("future"))

    def test_tampered_post_signature_rejected(self):
        post = self.post()
        changed = SignedPost(post.record_id, post.author_peer_id, post.hlc_wall_ms,
            post.hlc_logical, {"expected_action":"delete","expected_outcome":"pass"},
            post.signature_b64)
        with self.assertRaises(InvalidRecord):
            self.store.submit_post(changed, self.author.peer)

    def test_bound_receipt_accepted(self):
        digest = self.store.submit_post(self.post(), self.author.peer)
        self.assertEqual(self.store.submit_receipt(
            self.receipt(self.witness, digest), self.witness.peer), 1)

    def test_wrong_subject_action_and_outcome_rejected(self):
        digest = self.store.submit_post(self.post(), self.author.peer)
        for receipt in (self.receipt(self.witness, "0"*64),
                        self.receipt(self.witness, digest, "delete", "pass"),
                        self.receipt(self.witness, digest, "verify", "fail")):
            with self.assertRaises(ReceiptRejected):
                self.store.submit_receipt(receipt, self.witness.peer)
        self.assertEqual(self.store.receipt_count("r-1"), 0)

    def test_author_cannot_witness_self(self):
        digest = self.store.submit_post(self.post(), self.author.peer)
        with self.assertRaises(ReceiptRejected):
            self.store.submit_receipt(self.receipt(self.author, digest), self.author.peer)

    def test_untrusted_witness_rejected(self):
        digest = self.store.submit_post(self.post(), self.author.peer)
        with self.assertRaises(ReceiptRejected):
            self.store.submit_receipt(self.receipt(self.other, digest), self.other.peer)

    def test_duplicate_witness_rejected(self):
        digest = self.store.submit_post(self.post(), self.author.peer)
        receipt = self.receipt(self.witness, digest)
        self.store.submit_receipt(receipt, self.witness.peer)
        with self.assertRaises(ReceiptRejected):
            self.store.submit_receipt(receipt, self.witness.peer)

    def test_receipt_limit_enforced(self):
        digest = self.store.submit_post(self.post(), self.author.peer)
        limited = PrudenceStore(Path(self.tmp.name)/"limited.sqlite3",
            max_receipts=1, trusted_issuers=[self.witness.peer.peer_id,
            self.second.peer.peer_id], clock_ms=self.clock)
        limited.submit_post(self.post(), self.author.peer)
        limited.submit_receipt(self.receipt(self.witness, digest), self.witness.peer)
        with self.assertRaises(ReceiptRejected):
            limited.submit_receipt(self.receipt(self.second, digest), self.second.peer)

if __name__ == "__main__": unittest.main()
