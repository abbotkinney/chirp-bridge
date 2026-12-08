import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path

from http_transport import HttpMessageTransport, make_peer_handler
from message_bus import MessageRejected, MessageStore
from prudence import LocalIdentity
from transport import SyncEngine


class HttpTransportTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.now = 1_800_000_000_000
        self.clock = lambda: self.now
        self.a = LocalIdentity.generate()
        self.b = LocalIdentity.generate()
        self.c = LocalIdentity.generate()
        self.store_a = MessageStore(
            Path(self.tmp.name) / "a.db", self.a, [self.b.peer], clock_ms=self.clock
        )
        self.store_b = MessageStore(
            Path(self.tmp.name) / "b.db", self.b, [self.a.peer, self.c.peer], clock_ms=self.clock
        )
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), make_peer_handler(self.store_b))
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        endpoint = f"http://127.0.0.1:{self.server.server_port}"
        self.client = HttpMessageTransport(
            endpoint, self.a, self.b.peer, clock_ms=self.clock,
            allow_insecure_loopback=True,
        )
        self.engine = SyncEngine(self.store_a, self.client)

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        self.tmp.cleanup()

    def test_real_http_exchange_and_signed_delivery_receipt(self):
        outgoing = self.store_a.enqueue(self.b.peer, {"kind": "hello", "text": "Oscar"})
        report = self.engine.sync_once()
        self.assertEqual(report.outbound_offered, 1)
        self.assertEqual(self.store_b.pending_inbox()[0]["message_id"], outgoing.message_id)
        self.assertEqual(self.store_a.pending_outbox(), [])  # signed proof returned in same exchange
        self.engine.sync_once()
        self.assertEqual(self.store_a.pending_outbox(), [])

    def test_bidirectional_exchange(self):
        self.store_a.enqueue(self.b.peer, {"kind": "hello"})
        self.engine.sync_once()  # authenticate A to B and establish the peer path
        self.store_b.enqueue(self.a.peer, {"kind": "reply"})
        self.engine.sync_once()
        self.assertEqual(self.store_a.pending_inbox()[0]["payload"]["kind"], "reply")

    def test_authenticated_empty_poll_receives_only_its_messages(self):
        self.store_b.enqueue(self.a.peer, {"kind": "private-to-a"})
        self.store_b.enqueue(self.c.peer, {"kind": "private-to-c"})
        batch = self.client.exchange([], [])
        self.assertEqual(len(batch.inbound_envelopes), 1)
        self.assertEqual(batch.inbound_envelopes[0]["recipient_peer_id"], self.a.peer.peer_id)
        self.assertEqual(len(self.store_b.pending_outbox()), 2)

    def test_exact_retry_after_lost_response_is_idempotent(self):
        envelope = self.store_a.enqueue(self.b.peer, {"kind": "retry"})
        # Simulate the first request committing remotely before the response is lost.
        self.store_b.receive(envelope.to_dict())
        self.engine.sync_once()
        self.assertEqual(self.store_b.pending_inbox()[0]["message_id"], envelope.message_id)

    def test_untrusted_peer_cannot_poll(self):
        outsider = LocalIdentity.generate()
        client = HttpMessageTransport(
            self.client.endpoint, outsider, self.b.peer, clock_ms=self.clock,
            allow_insecure_loopback=True,
        )
        with self.assertRaises(MessageRejected):
            client.exchange([], [])

    def test_public_cleartext_http_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "loopback"):
            HttpMessageTransport("http://192.0.2.10:8787", self.a, self.b.peer)

    def test_invalid_endpoint_and_batch_are_rejected(self):
        with self.assertRaises(ValueError):
            HttpMessageTransport("file:///tmp/oscar", self.a, self.b.peer)
        with self.assertRaises(ValueError):
            HttpMessageTransport("https://peer.example", self.a, self.b.peer, max_batch_size=101)


if __name__ == "__main__":
    unittest.main()
