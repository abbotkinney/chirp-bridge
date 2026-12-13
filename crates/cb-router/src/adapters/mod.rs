//! Extensible application adapters for Chirp Bridge packets.
//!
//! Adapters translate packet payloads into typed application events. They do not
//! own radio framing, routing, or transport reliability; those remain in cb-router
//! and the selected transport implementation.
pub mod led;
pub mod placeholders;
pub mod translate;

use crate::{BridgeHeader, MsgKind};

/// Borrowed view of a decoded 13-byte-header ChirpFrame.
#[derive(Debug, Clone, Copy)]
pub struct PacketView<'a> {
    pub src: u8,
    pub dst: u8,
    pub sf: u8,
    pub bw: u8,
    pub subject_hash: u64,
    pub kind: u8,
    pub body: &'a [u8],
}

impl<'a> PacketView<'a> {
    pub fn parse(bytes: &'a [u8]) -> Option<Self> {
        if bytes.len() < BridgeHeader::SIZE { return None; }
        let subject_hash = u64::from_le_bytes(bytes[4..12].try_into().ok()?);
        Some(Self { src: bytes[0], dst: bytes[1], sf: bytes[2], bw: bytes[3],
            subject_hash, kind: bytes[12], body: &bytes[BridgeHeader::SIZE..] })
    }
    pub fn msg_kind(&self) -> Option<MsgKind> { MsgKind::from_u8(self.kind) }
}

/// Stable, UI-friendly representation. Keep wire data binary; render this at
/// the dashboard/API boundary rather than serializing JSON over RF.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct HumanEvent {
    pub adapter: &'static str,
    pub title: String,
    pub detail: String,
    pub severity: Severity,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Severity { Debug, Info, Notice, Warning, Critical }

/// Application adapter contract. Implementations are small, independently
/// testable modules and may be registered without changing the core frame parser.
pub trait PacketAdapter: Send + Sync {
    fn name(&self) -> &'static str;
    fn handles(&self, kind: u8) -> bool;
    fn translate(&self, packet: &PacketView<'_>) -> Option<HumanEvent>;
}

/// Ordered registry: first adapter claiming a packet gets first translation.
#[derive(Default)]
pub struct AdapterRegistry { adapters: Vec<Box<dyn PacketAdapter>> }

impl AdapterRegistry {
    pub fn new() -> Self { Self::default() }
    pub fn register<A: PacketAdapter + 'static>(&mut self, adapter: A) { self.adapters.push(Box::new(adapter)); }
    pub fn translate(&self, packet: &PacketView<'_>) -> Option<HumanEvent> {
        self.adapters.iter().find(|a| a.handles(packet.kind)).and_then(|a| a.translate(packet))
    }
    pub fn adapter_names(&self) -> Vec<&'static str> { self.adapters.iter().map(|a| a.name()).collect() }
}

#[cfg(test)]
mod tests {
    use super::*;
    struct TestAdapter;
    impl PacketAdapter for TestAdapter {
        fn name(&self) -> &'static str { "test" }
        fn handles(&self, kind: u8) -> bool { kind == 1 }
        fn translate(&self, _: &PacketView<'_>) -> Option<HumanEvent> {
            Some(HumanEvent { adapter: self.name(), title: "text".into(), detail: "decoded".into(), severity: Severity::Info })
        }
    }
    #[test] fn packet_view_parses_fixed_header() {
        let mut frame = vec![1, 2, 7, 1]; frame.extend_from_slice(&42u64.to_le_bytes()); frame.push(1); frame.extend_from_slice(b"hi");
        let p = PacketView::parse(&frame).unwrap();
        assert_eq!((p.src, p.dst, p.kind, p.body), (1, 2, 1, &b"hi"[..]));
    }
    #[test] fn registry_dispatches_without_core_changes() {
        let mut r = AdapterRegistry::new(); r.register(TestAdapter);
        let p = PacketView { src: 1, dst: 2, sf: 7, bw: 1, subject_hash: 0, kind: 1, body: b"x" };
        assert_eq!(r.translate(&p).unwrap().adapter, "test");
    }
}
