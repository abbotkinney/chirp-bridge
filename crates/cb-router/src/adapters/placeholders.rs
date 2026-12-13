//! Reserved adapter modules for the next integrations.
//! These translate/describe packets only; transport-specific drivers can be
//! added behind the same PacketAdapter contract without changing ChirpFrame.
use super::{HumanEvent, PacketAdapter, PacketView, Severity};

pub const KIND_CHIRP_DISCOVERY: u8 = 0x17;
pub const KIND_RTT_PING: u8 = 0x18;
pub const KIND_RTT_PONG: u8 = 0x19;
pub const KIND_SDR_STATUS: u8 = 0x1a;
pub const KIND_SDR_SCAN: u8 = 0x1b;
pub const KIND_ROUTE_ANNOUNCE: u8 = 0x1c;
pub const KIND_LINK_QUALITY: u8 = 0x1d;

#[derive(Default)]
pub struct DiagnosticsAdapter;
impl PacketAdapter for DiagnosticsAdapter {
    fn name(&self) -> &'static str { "diagnostics" }
    fn handles(&self, k: u8) -> bool { matches!(k, KIND_CHIRP_DISCOVERY | KIND_RTT_PING | KIND_RTT_PONG | KIND_SDR_STATUS | KIND_SDR_SCAN | KIND_LINK_QUALITY) }
    fn translate(&self, p: &PacketView<'_>) -> Option<HumanEvent> {
        let (title, detail, severity) = match p.kind {
            KIND_CHIRP_DISCOVERY => ("Chirp discovery", format!("Discovery advertisement · {} payload bytes", p.body.len()), Severity::Info),
            KIND_RTT_PING => ("RTT ping sent", format!("Probe from node {} to {} · {} payload bytes", p.src, p.dst, p.body.len()), Severity::Debug),
            KIND_RTT_PONG => ("RTT ping reply", format!("Reply from node {} · {} payload bytes; compute RTT from echoed probe token/timestamp", p.src, p.body.len()), Severity::Notice),
            KIND_SDR_STATUS => ("SDR status", format!("Radio observation · {} payload bytes", p.body.len()), Severity::Info),
            KIND_SDR_SCAN => ("SDR scan request", format!("Spectrum scan request · {} payload bytes", p.body.len()), Severity::Info),
            KIND_LINK_QUALITY => ("Link quality", format!("Link measurement · {} payload bytes", p.body.len()), Severity::Info),
            _ => return None,
        };
        Some(HumanEvent { adapter: self.name(), title: title.into(), detail, severity })
    }
}

/// Reserved transport adapter identifiers. These are intentionally not wired to
/// hardware yet; each can become its own module when a concrete driver exists.
pub const RESERVED_TRANSPORT_ADAPTERS: &[&str] = &[
    "multi-sdr", "reticulum-rnode", "meshcore", "meshtastic", "kiss-ax25",
    "openwebrx", "usb-otg", "ble", "wifi-udp",
];

#[derive(Default)]
pub struct RouteAdapter;
impl PacketAdapter for RouteAdapter {
    fn name(&self) -> &'static str { "mesh-route" }
    fn handles(&self, k: u8) -> bool { k == KIND_ROUTE_ANNOUNCE }
    fn translate(&self, p: &PacketView<'_>) -> Option<HumanEvent> {
        Some(HumanEvent { adapter: self.name(), title: "Route announcement".into(),
            detail: format!("Node {} announced a route · {} payload bytes", p.src, p.body.len()),
            severity: Severity::Notice })
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test] fn rtt_packets_are_human_readable() {
        let p = PacketView { src: 4, dst: 9, sf: 7, bw: 1, subject_hash: 0, kind: KIND_RTT_PONG, body: &[1,2] };
        let e = DiagnosticsAdapter.translate(&p).unwrap();
        assert!(e.title.contains("RTT"));
        assert!(e.detail.contains("node 4"));
    }
}
