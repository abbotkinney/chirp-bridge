//! LED matrix/image adapter.
//!
//! The adapter defines the binary control plane and a hardware-neutral sink.
//! Actual GPIO/SPI/I2C drivers implement LedDevice; the default VirtualLedDevice
//! makes the bidirectional flow testable without attached hardware.
use super::{HumanEvent, PacketAdapter, PacketView, Severity};

pub const KIND_LED_FRAME_BEGIN: u8 = 0x12;
pub const KIND_LED_FRAME_DATA: u8 = 0x13;
pub const KIND_LED_FRAME_ACK: u8 = 0x14;
pub const KIND_LED_CAPTURE_REQUEST: u8 = 0x15;
pub const KIND_LED_CAPTURE_META: u8 = 0x16;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
#[repr(u8)]
pub enum PixelFormat { Mono1 = 1, Gray4 = 2, Rgb565 = 3 }

impl PixelFormat {
    pub fn from_u8(v: u8) -> Option<Self> { Some(match v { 1 => Self::Mono1, 2 => Self::Gray4, 3 => Self::Rgb565, _ => return None }) }
    pub fn label(self) -> &'static str { match self { Self::Mono1 => "1-bit monochrome", Self::Gray4 => "4-bit grayscale", Self::Rgb565 => "RGB565" } }
}

/// LED_FRAME_BEGIN body: version:u8, format:u8, width:u16 BE, height:u16 BE,
/// frame_id:u16 BE, total_bytes:u32 BE. Exactly 12 bytes.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct FrameBegin { pub format: PixelFormat, pub width: u16, pub height: u16, pub frame_id: u16, pub total_bytes: u32 }

impl FrameBegin {
    pub const WIRE_SIZE: usize = 12;
    pub fn decode(b: &[u8]) -> Option<Self> {
        if b.len() != Self::WIRE_SIZE || b[0] != 1 { return None; }
        let format = PixelFormat::from_u8(b[1])?;
        let width = u16::from_be_bytes([b[2], b[3]]);
        let height = u16::from_be_bytes([b[4], b[5]]);
        let frame_id = u16::from_be_bytes([b[6], b[7]]);
        let total_bytes = u32::from_be_bytes([b[8], b[9], b[10], b[11]]);
        if width == 0 || height == 0 || total_bytes == 0 { return None; }
        Some(Self { format, width, height, frame_id, total_bytes })
    }
    pub fn encode(self) -> [u8; Self::WIRE_SIZE] {
        let mut b = [0u8; Self::WIRE_SIZE]; b[0] = 1; b[1] = self.format as u8;
        b[2..4].copy_from_slice(&self.width.to_be_bytes()); b[4..6].copy_from_slice(&self.height.to_be_bytes());
        b[6..8].copy_from_slice(&self.frame_id.to_be_bytes()); b[8..12].copy_from_slice(&self.total_bytes.to_be_bytes()); b
    }
}

/// LED_FRAME_DATA body: frame_id:u16 BE, chunk_index:u16 BE, chunk_count:u16 BE,
/// followed by image bytes. Chunk size is selected by the transport MTU.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct FrameChunk<'a> { pub frame_id: u16, pub index: u16, pub count: u16, pub data: &'a [u8] }

impl<'a> FrameChunk<'a> {
    pub const HEADER_SIZE: usize = 6;
    pub fn decode(b: &'a [u8]) -> Option<Self> {
        if b.len() <= Self::HEADER_SIZE { return None; }
        let frame_id = u16::from_be_bytes([b[0], b[1]]);
        let index = u16::from_be_bytes([b[2], b[3]]);
        let count = u16::from_be_bytes([b[4], b[5]]);
        if count == 0 || index >= count { return None; }
        Some(Self { frame_id, index, count, data: &b[6..] })
    }
}

/// Hardware implementations can drive an LED matrix, panel, or virtual display.
/// Capture returns a pixel buffer so the same adapter can send the image back.
pub trait LedDevice: Send {
    fn begin_frame(&mut self, meta: FrameBegin) -> Result<(), &'static str>;
    fn write_chunk(&mut self, chunk: FrameChunk<'_>) -> Result<(), &'static str>;
    fn present(&mut self, frame_id: u16) -> Result<(), &'static str>;
    fn capture(&mut self) -> Result<(FrameBegin, Vec<u8>), &'static str>;
}

#[derive(Default)]
pub struct VirtualLedDevice { pub last_meta: Option<FrameBegin>, pub pixels: Vec<u8>, pub received_chunks: u16, pub presented: bool, pending_chunks: Vec<Option<Vec<u8>>> }

impl LedDevice for VirtualLedDevice {
    fn begin_frame(&mut self, meta: FrameBegin) -> Result<(), &'static str> {
        if meta.total_bytes > 4 * 1024 * 1024 { return Err("frame exceeds 4 MiB virtual-device limit"); }
        self.last_meta = Some(meta); self.pixels.clear(); self.pixels.reserve(meta.total_bytes as usize);
        self.received_chunks = 0; self.presented = false; self.pending_chunks.clear(); Ok(())
    }
    fn write_chunk(&mut self, chunk: FrameChunk<'_>) -> Result<(), &'static str> {
        let meta = self.last_meta.ok_or("frame not initialized")?;
        if chunk.frame_id != meta.frame_id { return Err("frame id mismatch"); }
        if usize::from(chunk.count) > meta.total_bytes as usize { return Err("invalid chunk count"); }
        if self.pending_chunks.is_empty() { self.pending_chunks.resize(usize::from(chunk.count), None); }
        if self.pending_chunks.len() != usize::from(chunk.count) { return Err("chunk count mismatch"); }
        let slot = self.pending_chunks.get_mut(usize::from(chunk.index)).ok_or("chunk index out of range")?;
        if slot.is_some() { return Err("duplicate chunk"); }
        *slot = Some(chunk.data.to_vec());
        self.received_chunks = self.pending_chunks.iter().filter(|c| c.is_some()).count() as u16;
        Ok(())
    }
    fn present(&mut self, frame_id: u16) -> Result<(), &'static str> {
        let meta = self.last_meta.ok_or("frame not initialized")?;
        if frame_id != meta.frame_id || self.pending_chunks.is_empty() || self.pending_chunks.iter().any(|c| c.is_none()) { return Err("incomplete frame"); }
        let total: usize = self.pending_chunks.iter().map(|c| c.as_ref().map_or(0, Vec::len)).sum();
        if total != meta.total_bytes as usize { return Err("frame byte count mismatch"); }
        self.pixels.clear();
        for chunk in &self.pending_chunks { self.pixels.extend_from_slice(chunk.as_ref().ok_or("incomplete frame")?); }
        self.presented = true; Ok(())
    }
    fn capture(&mut self) -> Result<(FrameBegin, Vec<u8>), &'static str> {
        let meta = self.last_meta.ok_or("no frame available")?;
        if !self.presented { return Err("frame not presented"); }
        Ok((meta, self.pixels.clone()))
    }
}

#[derive(Default)]
pub struct LedAdapter;
impl PacketAdapter for LedAdapter {
    fn name(&self) -> &'static str { "led-image" }
    fn handles(&self, kind: u8) -> bool {
        matches!(kind, KIND_LED_FRAME_BEGIN | KIND_LED_FRAME_DATA | KIND_LED_FRAME_ACK | KIND_LED_CAPTURE_REQUEST | KIND_LED_CAPTURE_META)
    }
    fn translate(&self, p: &PacketView<'_>) -> Option<HumanEvent> {
        let (title, detail, severity) = match p.kind {
            KIND_LED_FRAME_BEGIN => {
                let m = FrameBegin::decode(p.body)?;
                ("Incoming LED image", format!("Frame {} · {}×{} · {} · {} bytes", m.frame_id, m.width, m.height, m.format.label(), m.total_bytes), Severity::Info)
            }
            KIND_LED_FRAME_DATA => {
                let c = FrameChunk::decode(p.body)?;
                ("LED image data", format!("Frame {} · chunk {}/{} · {} bytes", c.frame_id, c.index + 1, c.count, c.data.len()), Severity::Debug)
            }
            KIND_LED_FRAME_ACK => ("LED image acknowledged", "Receiver accepted the frame".into(), Severity::Notice),
            KIND_LED_CAPTURE_REQUEST => ("LED capture requested", "Remote device is being asked to return its current image".into(), Severity::Info),
            KIND_LED_CAPTURE_META => {
                let m = FrameBegin::decode(p.body)?;
                ("LED image captured", format!("Frame {} · {}×{} · {} · {} bytes ready to return", m.frame_id, m.width, m.height, m.format.label(), m.total_bytes), Severity::Notice)
            }
            _ => return None,
        };
        Some(HumanEvent { adapter: self.name(), title: title.into(), detail, severity })
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test] fn frame_metadata_round_trips_big_endian() {
        let m = FrameBegin { format: PixelFormat::Rgb565, width: 64, height: 32, frame_id: 0x1234, total_bytes: 4096 };
        assert_eq!(FrameBegin::decode(&m.encode()).unwrap(), m);
    }
    #[test] fn virtual_device_receives_and_captures_image() {
        let m = FrameBegin { format: PixelFormat::Mono1, width: 8, height: 2, frame_id: 7, total_bytes: 2 };
        let mut d = VirtualLedDevice::default(); d.begin_frame(m).unwrap();
        d.write_chunk(FrameChunk { frame_id: 7, index: 1, count: 2, data: &[0x55] }).unwrap();
        d.write_chunk(FrameChunk { frame_id: 7, index: 0, count: 2, data: &[0xaa] }).unwrap();
        d.present(7).unwrap();
        assert_eq!(d.capture().unwrap().1, vec![0xaa, 0x55]);
    }
}
