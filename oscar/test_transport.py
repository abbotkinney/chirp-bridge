import tempfile
import unittest
from pathlib import Path

from message_bus import MessageStore
from prudence import LocalIdentity
from transport import ExchangeBatch, SyncEngine


class DirectStoreTransport:
    """Test-only adapter simulating a direct peer link between two stores."""

    def __init__(self, local, remote):
        self.local = local
        self.remote = remote

    def exchange(self, outbound_envelopes, delivery_receipts):
        accepted = []
        for receipt in delivery_receipts:
            self.remote.accept_delivery_receipt(receipt)
            accepted.append(receipt["message_id"])

        for envelope in outbound_envelopes:
            self.remote.receive(envelope)

        # Simulate the remote peer returning its durable receipts for our sends.
        remote_receipts = [
            receipt for receipt in self.remote.pending_receipts()
            if receipt["sender_peer_id"] == self.local.identity.peer.peer_id
        ]
        for receipt in remote_receipts:
            self.remote.mark_receipt_sent(receipt["message_id"])

        # Also deliver the remote peer's queued messages to this peer.
        inbound = []
        for envelope in self.remote.pending_outbox():
            if envelope["recipient_peer_id"] == self.local.identity.peer.peer_id:
                self.local.receive(envelope)
                inbound.append(envelope)

        return ExchangeBatch(
            inbound_envelopes=inbound,
            delivery_receipts=remote_receipts,
            accepted_receipt_ids=accepted,
        )


class SyncEngineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.now = 1_800_000_000_000
        self.clock = lambda: self.now
        self.a = LocalIdentity.generate()
        self.b = LocalIdentity.generate()
        self.store_a = MessageStore(
            Path(self.tmp.name) / "a.db", self.a, [self.b.peer], clock_ms=self.clock
        )
        self.store_b = MessageStore(
            Path(self.tmp.name) / "b.db", self.b, [self.a.peer], clock_ms=self.clock
        )
        self.engine_a = SyncEngine(
            self.store_a, DirectStoreTransport(self.store_a, self.store_b)
        )
        self.engine_b = SyncEngine(
            self.store_b, DirectStoreTransport(self.store_b, self.store_a)
        )

    def tearDown(self):
        self.tmp.cleanup()

    def test_signed_durable_delivery_and_return_receipt(self):
        outgoing = self.store_a.enqueue(self.b.peer, {"kind": "hello"})
        first = self.engine_a.sync_once()
        self.assertEqual(first.outbound_offered, 1)
        self.assertEqual(first.delivery_receipts_verified, 1)
        self.assertEqual(self.store_a.pending_outbox(), [])
        self.assertEqual(self.store_b.pending_inbox()[0]["message_id"], outgoing.message_id)

        # A reply travels the other direction; the next pass returns its proof.
        reply = self.store_b.enqueue(self.a.peer, {"kind": "reply"})
        second = self.engine_b.sync_once()
        self.assertEqual(second.outbound_offered, 1)
        self.assertEqual(second.delivery_receipts_verified, 1)
        self.assertEqual(self.store_a.pending_inbox()[0]["message_id"], reply.message_id)
        self.assertEqual(self.store_b.pending_outbox(), [])

    def test_transport_response_is_batch_bounded(self):
        class FloodTransport:
            def exchange(self, outbound_envelopes, delivery_receipts):
                return ExchangeBatch(
                    inbound_envelopes=[{}] * 2,
                    delivery_receipts=[],
                    accepted_receipt_ids=[],
                )

        engine = SyncEngine(self.store_a, FloodTransport())
        with self.assertRaisesRegex(Exception, "oversized"):
            engine.sync_once(batch_size=1)

    def test_invalid_receipt_cannot_complete_delivery(self):
        outgoing = self.store_a.enqueue(self.b.peer, {"kind": "hello"})
        forged = {
            "message_id": outgoing.message_id,
            "sender_peer_id": self.a.peer.peer_id,
            "recipient_peer_id": self.b.peer.peer_id,
            "received_at_ms": self.now,
            "status": "durably-stored",
            "signature_b64": "AAAA",
        }
        with self.assertRaisesRegex(Exception, "signature"):
            self.store_a.accept_delivery_receipt(forged)
        self.assertEqual(len(self.store_a.pending_outbox()), 1)


if __name__ == "__main__":
    unittest.main()
