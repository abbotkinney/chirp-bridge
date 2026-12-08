import tempfile
import unittest
from pathlib import Path

from message_bus import MessageRejected, MessageStore
from prudence import LocalIdentity


class MessageStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path_a = Path(self.tmp.name) / "a.sqlite3"
        self.path_b = Path(self.tmp.name) / "b.sqlite3"
        self.now = 1_800_000_000_000
        self.clock = lambda: self.now
        self.a = LocalIdentity.generate()
        self.b = LocalIdentity.generate()
        self.c = LocalIdentity.generate()
        self.sender = MessageStore(self.path_a, self.a, [self.b.peer], clock_ms=self.clock)
        self.receiver = MessageStore(self.path_b, self.b, [self.a.peer], clock_ms=self.clock)

    def tearDown(self):
        self.tmp.cleanup()

    def test_offline_outbox_survives_restart_and_redelivers(self):
        env = self.sender.enqueue(self.b.peer, {"kind": "hello", "text": "offline"})
        restarted = MessageStore(self.path_a, self.a, [self.b.peer], clock_ms=self.clock)
        self.assertEqual(restarted.pending_outbox()[0]["message_id"], env.message_id)
        self.assertEqual(restarted.pending_outbox()[0]["payload"]["text"], "offline")

    def test_receive_is_durable_before_ack_and_restart_safe(self):
        env = self.sender.enqueue(self.b.peer, {"kind": "notice"})
        self.assertEqual(self.receiver.receive(env), env.message_id)
        restarted = MessageStore(self.path_b, self.b, [self.a.peer], clock_ms=self.clock)
        self.assertEqual(restarted.pending_inbox()[0]["message_id"], env.message_id)

    def test_replay_rejected(self):
        env = self.sender.enqueue(self.b.peer, {"kind": "notice"})
        self.receiver.receive(env)
        with self.assertRaisesRegex(MessageRejected, "replayed"):
            self.receiver.receive(env)

    def test_tampering_and_digest_mismatch_rejected(self):
        env = self.sender.enqueue(self.b.peer, {"kind": "notice"})
        altered = env.to_dict()
        altered["payload"]["kind"] = "execute"
        with self.assertRaisesRegex(MessageRejected, "digest"):
            self.receiver.receive(altered)
        altered = env.to_dict()
        altered["payload_sha256"] = "0" * 64
        with self.assertRaisesRegex(MessageRejected, "digest"):
            self.receiver.receive(altered)

    def test_invalid_signature_rejected(self):
        env = self.sender.enqueue(self.b.peer, {"kind": "notice"})
        altered = env.to_dict()
        altered["signature_b64"] = "AAAA"
        with self.assertRaisesRegex(MessageRejected, "signature"):
            self.receiver.receive(altered)

    def test_inbox_capacity_is_bounded(self):
        limited = MessageStore(
            Path(self.tmp.name) / "inbox-limited.sqlite3", self.b, [self.a.peer],
            clock_ms=self.clock, max_queue_messages=1,
        )
        first = self.sender.enqueue(self.b.peer, {"kind": "first"})
        second = self.sender.enqueue(self.b.peer, {"kind": "second"})
        limited.receive(first)
        with self.assertRaisesRegex(MessageRejected, "capacity"):
            limited.receive(second)

    def test_unknown_sender_rejected(self):
        env = self.sender.enqueue(self.b.peer, {"kind": "notice"})
        untrusted_receiver = MessageStore(
            Path(self.tmp.name) / "c.sqlite3", self.c, [], clock_ms=self.clock
        )
        forged = env.to_dict()
        forged["recipient_peer_id"] = self.c.peer.peer_id
        with self.assertRaisesRegex(MessageRejected, "sender"):
            untrusted_receiver.receive(forged)

    def test_expired_and_future_messages_rejected(self):
        env = self.sender.enqueue(self.b.peer, {"kind": "notice"}, ttl_ms=1000)
        self.now += 1000
        with self.assertRaisesRegex(MessageRejected, "expired"):
            self.receiver.receive(env)
        future = self.sender.enqueue(self.b.peer, {"kind": "later"})
        forged_future = future.to_dict()
        forged_future["created_at_ms"] += 999_999
        with self.assertRaisesRegex(MessageRejected, "future"):
            self.receiver.receive(forged_future)

    def test_queue_count_and_payload_limits(self):
        limited = MessageStore(
            Path(self.tmp.name) / "limited.sqlite3", self.a, [self.b.peer],
            clock_ms=self.clock, max_queue_messages=1,
            max_queue_bytes=100_000, max_payload_bytes=20,
        )
        limited.enqueue(self.b.peer, {"x": "ok"})
        with self.assertRaisesRegex(MessageRejected, "capacity"):
            limited.enqueue(self.b.peer, {"x": "ok"})
        with self.assertRaisesRegex(MessageRejected, "payload"):
            limited.enqueue(self.b.peer, {"x": "this is far too long"})

    def test_delivery_and_inbox_ack_are_idempotent(self):
        env = self.sender.enqueue(self.b.peer, {"kind": "notice"})
        self.receiver.receive(env)
        receipt = self.receiver.pending_receipts()[0]
        self.assertTrue(self.sender.accept_delivery_receipt(receipt))
        self.assertFalse(self.sender.accept_delivery_receipt(receipt))
        self.assertTrue(self.receiver.acknowledge_inbox(env.message_id))
        self.assertFalse(self.receiver.acknowledge_inbox(env.message_id))
        self.assertEqual(self.receiver.pending_inbox(), [])

    def test_signed_receipt_survives_receiver_restart(self):
        env = self.sender.enqueue(self.b.peer, {"kind": "durable-ack"})
        self.receiver.receive(env)
        restarted = MessageStore(
            self.path_b, self.b, [self.a.peer], clock_ms=self.clock
        )
        receipt = restarted.pending_receipts()[0]
        self.assertEqual(receipt["message_id"], env.message_id)
        self.assertTrue(self.sender.accept_delivery_receipt(receipt))

    def test_receipt_queue_is_bounded_atomically(self):
        limited = MessageStore(
            Path(self.tmp.name) / "receipt-limit.sqlite3", self.b, [self.a.peer],
            clock_ms=self.clock, max_queue_messages=1,
        )
        first = self.sender.enqueue(self.b.peer, {"kind": "first"})
        second = self.sender.enqueue(self.b.peer, {"kind": "second"})
        limited.receive(first)
        with self.assertRaisesRegex(MessageRejected, "capacity"):
            limited.receive(second)
        self.assertEqual(len(limited.pending_inbox()), 1)

    def test_expired_unacked_messages_release_queue_capacity(self):
        limited = MessageStore(
            Path(self.tmp.name) / "expiry.sqlite3", self.a, [self.b.peer],
            clock_ms=self.clock, max_queue_messages=1,
        )
        limited.enqueue(self.b.peer, {"kind": "short"}, ttl_ms=1000)
        self.now += 1000
        replacement = limited.enqueue(self.b.peer, {"kind": "replacement"})
        self.assertEqual(len(limited.pending_outbox()), 1)
        self.assertEqual(limited.pending_outbox()[0]["message_id"], replacement.message_id)

    def test_recipient_and_ttl_policy_rejected(self):
        with self.assertRaisesRegex(MessageRejected, "recipient"):
            self.sender.enqueue(self.c.peer, {"kind": "no"})
        with self.assertRaisesRegex(MessageRejected, "TTL"):
            self.sender.enqueue(self.b.peer, {"kind": "no"}, ttl_ms=10**20)


if __name__ == "__main__":
    unittest.main()
