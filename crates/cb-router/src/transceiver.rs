//! Phonecian-inspired transceiver policy primitives for Chirp Bridge.
//!
//! This module deliberately keeps transport I/O and durable storage outside the
//! router. It defines the invariants every adapter must preserve: an origin
//! signature, bounded payloads and lifetime, a finite hop budget, duplicate
//! suppression, explicit delivery states, and local forwarding policy.

use ed25519_dalek::{Signature, Signer, SigningKey, Verifier, VerifyingKey};
use std::collections::{HashSet, VecDeque};

pub const MAX_PAYLOAD_BYTES: usize = 64 * 1024;
pub const MAX_REPLAY_ENTRIES: usize = 4096;

#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord)]
#[repr(u8)]
pub enum Priority {
    Bulk = 0,
    Normal = 1,
    Urgent = 2,
    Emergency = 3,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum DeliveryState {
    Created,
    Heard,
    Stored,
    Forwarded,
    AcceptedByRelay,
    Acknowledged,
    Confirmed,
    Expired,
    Rejected,
}

impl DeliveryState {
    /// A state may only move forward through the evidence lifecycle. Expired
    /// and rejected are terminal local outcomes.
    pub fn can_transition_to(self, next: Self) -> bool {
        use DeliveryState::*;
        matches!(
            (self, next),
            (Created, Heard | Stored | Rejected | Expired)
                | (Heard, Stored | Forwarded | Rejected | Expired)
                | (Stored, Forwarded | Rejected | Expired)
                | (Forwarded, AcceptedByRelay | Acknowledged | Expired)
                | (AcceptedByRelay, Acknowledged | Confirmed | Expired)
                | (Acknowledged, Confirmed | Expired)
        )
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ForwardDecision {
    Forward,
    Duplicate,
    Expired,
    HopLimitReached,
    NotAuthorized,
    Oversized,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub struct FrameId {
    pub origin: [u8; 16],
    pub message: [u8; 16],
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct FrameSpec {
    pub id: FrameId,
    pub kind: crate::MsgKind,
    pub priority: Priority,
    pub max_hops: u8,
    pub created_at: u64,
    pub expires_at: u64,
    pub payload: Vec<u8>,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct AuthenticatedFrame {
    pub id: FrameId,
    pub kind: crate::MsgKind,
    pub priority: Priority,
    pub max_hops: u8,
    pub remaining_hops: u8,
    pub created_at: u64,
    pub expires_at: u64,
    pub payload: Vec<u8>,
    signature: Signature,
}

impl AuthenticatedFrame {
    pub fn sign(spec: FrameSpec, signer: &SigningKey) -> Result<Self, &'static str> {
        if spec.payload.len() > MAX_PAYLOAD_BYTES {
            return Err("payload exceeds transceiver limit");
        }
        if spec.expires_at <= spec.created_at {
            return Err("expiry must be after creation");
        }
        if spec.max_hops == 0 {
            return Err("maximum hop budget must be nonzero");
        }
        let unsigned = unsigned_bytes(&spec);
        Ok(Self {
            id: spec.id,
            kind: spec.kind,
            priority: spec.priority,
            max_hops: spec.max_hops,
            remaining_hops: spec.max_hops,
            created_at: spec.created_at,
            expires_at: spec.expires_at,
            payload: spec.payload,
            signature: signer.sign(&unsigned),
        })
    }

    pub fn verify(&self, key: &VerifyingKey) -> bool {
        if self.payload.len() > MAX_PAYLOAD_BYTES
            || self.expires_at <= self.created_at
            || self.max_hops == 0
            || self.remaining_hops > self.max_hops
        {
            return false;
        }
        let unsigned = unsigned_bytes(&FrameSpec {
            id: self.id,
            kind: self.kind,
            priority: self.priority,
            max_hops: self.max_hops,
            created_at: self.created_at,
            expires_at: self.expires_at,
            payload: self.payload.clone(),
        });
        key.verify(&unsigned, &self.signature).is_ok()
    }

    pub fn is_expired(&self, now: u64) -> bool {
        now >= self.expires_at
    }

    /// Forwarding consumes one hop without altering the origin-authenticated
    /// content. Adapters should record the local relay identity separately.
    pub fn next_hop(&self) -> Result<Self, &'static str> {
        if self.remaining_hops == 0 {
            return Err("hop limit reached");
        }
        let mut next = self.clone();
        next.remaining_hops -= 1;
        Ok(next)
    }
}

fn unsigned_bytes(spec: &FrameSpec) -> Vec<u8> {
    let mut out = Vec::with_capacity(4 + 16 + 16 + 1 + 1 + 1 + 8 + 8 + 4 + spec.payload.len());
    out.extend_from_slice(b"CBP1");
    out.extend_from_slice(&spec.id.origin);
    out.extend_from_slice(&spec.id.message);
    out.push(spec.kind as u8);
    out.push(spec.priority as u8);
    out.push(spec.max_hops);
    out.extend_from_slice(&spec.created_at.to_be_bytes());
    out.extend_from_slice(&spec.expires_at.to_be_bytes());
    out.extend_from_slice(&(spec.payload.len() as u32).to_be_bytes());
    out.extend_from_slice(&spec.payload);
    out
}

#[derive(Debug)]
pub struct ReplayWindow {
    max_entries: usize,
    order: VecDeque<FrameId>,
    seen: HashSet<FrameId>,
}

impl ReplayWindow {
    pub fn new(max_entries: usize) -> Result<Self, &'static str> {
        if max_entries == 0 {
            return Err("replay window must be nonzero");
        }
        Ok(Self {
            max_entries,
            order: VecDeque::new(),
            seen: HashSet::new(),
        })
    }

    pub fn admit(&mut self, id: FrameId) -> bool {
        if self.seen.contains(&id) {
            return false;
        }
        self.seen.insert(id);
        self.order.push_back(id);
        while self.order.len() > self.max_entries {
            if let Some(old) = self.order.pop_front() {
                self.seen.remove(&old);
            }
        }
        true
    }

    pub fn len(&self) -> usize {
        self.order.len()
    }

    pub fn is_empty(&self) -> bool {
        self.order.is_empty()
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct ForwardPolicy {
    pub allow_bulk: bool,
    pub allow_normal: bool,
    pub allow_urgent: bool,
    pub allow_emergency: bool,
}

impl ForwardPolicy {
    pub const FIELD_DEFAULT: Self = Self {
        allow_bulk: true,
        allow_normal: true,
        allow_urgent: true,
        allow_emergency: true,
    };

    pub fn allows(self, priority: Priority) -> bool {
        match priority {
            Priority::Bulk => self.allow_bulk,
            Priority::Normal => self.allow_normal,
            Priority::Urgent => self.allow_urgent,
            Priority::Emergency => self.allow_emergency,
        }
    }

    pub fn decide(
        &self,
        frame: &AuthenticatedFrame,
        now: u64,
        replay: &mut ReplayWindow,
    ) -> ForwardDecision {
        if frame.payload.len() > MAX_PAYLOAD_BYTES || !self.allows(frame.priority) {
            return if frame.payload.len() > MAX_PAYLOAD_BYTES {
                ForwardDecision::Oversized
            } else {
                ForwardDecision::NotAuthorized
            };
        }
        if frame.is_expired(now) {
            return ForwardDecision::Expired;
        }
        if frame.remaining_hops == 0 {
            return ForwardDecision::HopLimitReached;
        }
        if !replay.admit(frame.id) {
            return ForwardDecision::Duplicate;
        }
        ForwardDecision::Forward
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn frame(key: &SigningKey) -> AuthenticatedFrame {
        AuthenticatedFrame::sign(
            FrameSpec {
                id: FrameId {
                    origin: [1; 16],
                    message: [2; 16],
                },
                kind: crate::MsgKind::Text,
                priority: Priority::Urgent,
                max_hops: 3,
                created_at: 10,
                expires_at: 100,
                payload: b"hello".to_vec(),
            },
            key,
        )
        .unwrap()
    }

    #[test]
    fn signature_binds_frame_fields() {
        let key = SigningKey::from_bytes(&[7; 32]);
        let mut f = frame(&key);
        assert!(f.verify(&key.verifying_key()));
        f.payload[0] ^= 1;
        assert!(!f.verify(&key.verifying_key()));
    }

    #[test]
    fn policy_suppresses_duplicates_and_expiry() {
        let key = SigningKey::from_bytes(&[7; 32]);
        let f = frame(&key);
        let mut replay = ReplayWindow::new(8).unwrap();
        let policy = ForwardPolicy::FIELD_DEFAULT;
        assert_eq!(policy.decide(&f, 20, &mut replay), ForwardDecision::Forward);
        assert_eq!(
            policy.decide(&f, 20, &mut replay),
            ForwardDecision::Duplicate
        );
        assert_eq!(
            policy.decide(&f, 100, &mut ReplayWindow::new(8).unwrap()),
            ForwardDecision::Expired
        );
    }

    #[test]
    fn replay_window_is_bounded() {
        let mut replay = ReplayWindow::new(2).unwrap();
        assert!(replay.admit(FrameId {
            origin: [1; 16],
            message: [1; 16]
        }));
        assert!(replay.admit(FrameId {
            origin: [1; 16],
            message: [2; 16]
        }));
        assert!(replay.admit(FrameId {
            origin: [1; 16],
            message: [3; 16]
        }));
        assert_eq!(replay.len(), 2);
    }

    #[test]
    fn delivery_states_do_not_claim_confirmation_early() {
        assert!(!DeliveryState::Forwarded.can_transition_to(DeliveryState::Confirmed));
        assert!(DeliveryState::Acknowledged.can_transition_to(DeliveryState::Confirmed));
        assert!(!DeliveryState::Created.can_transition_to(DeliveryState::Confirmed));
    }

    #[test]
    fn forwarding_decrements_without_invalidating_origin_signature() {
        let key = SigningKey::from_bytes(&[7; 32]);
        let f = frame(&key);
        let next = f.next_hop().unwrap();
        assert_eq!(next.remaining_hops, 2);
        assert!(next.verify(&key.verifying_key()));
        assert_eq!(
            next.next_hop().unwrap().next_hop().unwrap().remaining_hops,
            0
        );
        assert!(next
            .next_hop()
            .unwrap()
            .next_hop()
            .unwrap()
            .next_hop()
            .is_err());
    }
}
