"""Oscar Phase C: transport-independent synchronization contract.

Concrete transports (WebRTC, HTTPS, local LAN, or a relay) implement the
small exchange interface. This module contains no sockets or network stack.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

from message_bus import MessageRejected, MessageStore


@dataclass(frozen=True)
class ExchangeBatch:
    """A transport's response after processing the supplied durable queues."""
    inbound_envelopes: list[dict[str, Any]]
    delivery_receipts: list[dict[str, Any]]
    accepted_receipt_ids: list[str]


class MessageTransport(Protocol):
    """Adapter contract; implementation must preserve message bytes and identity."""

    def exchange(
        self,
        outbound_envelopes: list[dict[str, Any]],
        delivery_receipts: list[dict[str, Any]],
    ) -> ExchangeBatch:
        """Send queued data and return newly received data and authenticated proofs.

        A transport must not claim an envelope accepted until the remote peer has
        durably committed it. Transport-level receipt delivery must be confirmed
        before including its message ID in accepted_receipt_ids.
        """
        ...


@dataclass(frozen=True)
class SyncReport:
    outbound_offered: int
    receipts_offered: int
    inbound_committed: int
    delivery_receipts_verified: int
    receipts_confirmed_sent: int


class SyncEngine:
    """One bounded sync pass; no task execution or implicit retry loop."""

    def __init__(self, store: MessageStore, transport: MessageTransport):
        self.store = store
        self.transport = transport

    def sync_once(self, *, batch_size: int = 100) -> SyncReport:
        if type(batch_size) is not int or not 1 <= batch_size <= 1000:
            raise ValueError("batch_size must be between 1 and 1000")

        outbound = self.store.pending_outbox(batch_size)
        receipts = self.store.pending_receipts(batch_size)
        batch = self.transport.exchange(outbound, receipts)
        if not isinstance(batch, ExchangeBatch):
            raise MessageRejected("transport returned an invalid exchange batch")
        for name, values in (
            ("inbound envelopes", batch.inbound_envelopes),
            ("delivery receipts", batch.delivery_receipts),
            ("receipt acknowledgements", batch.accepted_receipt_ids),
        ):
            if not isinstance(values, list) or len(values) > batch_size:
                raise MessageRejected(f"transport returned invalid or oversized {name}")

        verified = 0
        for receipt in batch.delivery_receipts:
            self.store.accept_delivery_receipt(receipt)
            verified += 1

        committed = 0
        for envelope in batch.inbound_envelopes:
            self.store.receive(envelope)
            committed += 1

        confirmed = 0
        for message_id in batch.accepted_receipt_ids:
            if not isinstance(message_id, str):
                raise MessageRejected("transport receipt acknowledgement ID is invalid")
            self.store.mark_receipt_sent(message_id)
            confirmed += 1

        return SyncReport(
            outbound_offered=len(outbound),
            receipts_offered=len(receipts),
            inbound_committed=committed,
            delivery_receipts_verified=verified,
            receipts_confirmed_sent=confirmed,
        )
