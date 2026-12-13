//! Core packet-to-human translation. This is a presentation layer only;
//! the binary wire representation is never replaced with JSON.
use super::{led::LedAdapter, placeholders::{DiagnosticsAdapter, RouteAdapter}, AdapterRegistry, HumanEvent, PacketAdapter, PacketView, Severity};

#[derive(Default)]
pub struct CoreTextAdapter;
impl PacketAdapter for CoreTextAdapter {
    fn name(&self) -> &'static str { "core" }
    fn handles(&self, k: u8) -> bool { matches!(k, 0x01 | 0x02 | 0x05 | 0x09 | 0x0d | 0x0e | 0x0f | 0x10) }
    fn translate(&self, p: &PacketView<'_>) -> Option<HumanEvent> {
        let (title, detail, severity) = match p.kind {
            0x01 => ("Text message", String::from_utf8_lossy(p.body).into_owned(), Severity::Info),
            0x02 => ("Content pointer", format!("Pointer/metadata · {} bytes · subject {:016x}", p.body.len(), p.subject_hash), Severity::Info),
            0x05 if p.body.len() >= 9 => {
                let lat = i32::from_le_bytes(p.body[0..4].try_into().ok()?) as f64 / 1_000_000.0;
                let lon = i32::from_le_bytes(p.body[4..8].try_into().ok()?) as f64 / 1_000_000.0;
                ("GPS position", format!("Latitude {lat:.6}, longitude {lon:.6}, altitude byte {}", p.body[8]), Severity::Notice)
            }
            0x05 => ("GPS position", format!("Malformed/short GPS payload · {} bytes", p.body.len()), Severity::Warning),
            0x09 => ("SOS alert", format!("Emergency packet · {} payload bytes", p.body.len()), Severity::Critical),
            0x0d => ("Telemetry", format!("Telemetry sample · {} bytes", p.body.len()), Severity::Info),
            0x0e => ("Bulletin", format!("Community bulletin · {} bytes", p.body.len()), Severity::Notice),
            0x0f => ("Text-to-speech", String::from_utf8_lossy(p.body).into_owned(), Severity::Info),
            0x10 => ("Authentication", format!("Authentication/control payload · {} bytes", p.body.len()), Severity::Notice),
            _ => return None,
        };
        Some(HumanEvent { adapter: self.name(), title: title.into(), detail, severity })
    }
}

/// Standard registry used by dashboards and API handlers. Add a new module and
/// register it here; no changes are needed to the frame parser or radio drivers.
pub fn default_registry() -> AdapterRegistry {
    let mut r = AdapterRegistry::new();
    r.register(CoreTextAdapter);
    r.register(LedAdapter);
    r.register(DiagnosticsAdapter);
    r.register(RouteAdapter);
    r
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test] fn gps_payload_becomes_readable_coordinates() {
        let mut body = Vec::new(); body.extend_from_slice(&34_000_000i32.to_le_bytes());
        body.extend_from_slice(&(-118_000_000i32).to_le_bytes()); body.push(12);
        let p = PacketView { src: 1, dst: 2, sf: 7, bw: 1, subject_hash: 0, kind: 5, body: &body };
        let e = CoreTextAdapter.translate(&p).unwrap();
        assert!(e.detail.contains("34.000000"));
        assert!(e.detail.contains("-118.000000"));
    }
}
