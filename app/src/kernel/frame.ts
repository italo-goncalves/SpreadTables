// Frame = u32 header length | header JSON | u32 buffer count | (u32 length | bytes)*  (little-endian)
// Mirrors kernel/spreadtables_kernel/server.py.

const enc = new TextEncoder();
const dec = new TextDecoder();

export function encodeFrame(header: unknown, buffers: Uint8Array[] = []): Uint8Array {
  const h = enc.encode(JSON.stringify(header));
  let size = 4 + h.length + 4;
  for (const b of buffers) size += 4 + b.length;
  const out = new Uint8Array(size);
  const dv = new DataView(out.buffer);
  let off = 0;
  dv.setUint32(off, h.length, true);
  off += 4;
  out.set(h, off);
  off += h.length;
  dv.setUint32(off, buffers.length, true);
  off += 4;
  for (const b of buffers) {
    dv.setUint32(off, b.length, true);
    off += 4;
    out.set(b, off);
    off += b.length;
  }
  return out;
}

export function decodeFrame(buf: ArrayBuffer | Uint8Array): { header: any; buffers: Uint8Array[] } {
  const u8 = buf instanceof Uint8Array ? buf : new Uint8Array(buf);
  const dv = new DataView(u8.buffer, u8.byteOffset, u8.byteLength);
  let off = 0;
  const hl = dv.getUint32(off, true);
  off += 4;
  const header = JSON.parse(dec.decode(u8.subarray(off, off + hl)));
  off += hl;
  const n = dv.getUint32(off, true);
  off += 4;
  const buffers: Uint8Array[] = [];
  for (let i = 0; i < n; i++) {
    const bl = dv.getUint32(off, true);
    off += 4;
    buffers.push(u8.subarray(off, off + bl));
    off += bl;
  }
  return { header, buffers };
}
