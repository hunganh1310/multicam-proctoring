// Xử lý âm thanh thuần (không phụ thuộc DOM — kiểm thử được bằng Node):
//  - makeDownsampler: lọc thông thấp (2 khâu biquad ~ Butterworth bậc 4, fc 3400 Hz) rồi hạ mẫu về 8 kHz
//    bằng nội suy tuyến tính. Hàm tự chứa (chỉ dùng Math) vì mã nguồn của nó được nhúng vào AudioWorklet
//    qua `makeDownsampler.toString()`.
//  - μ-law G.711 chuẩn (BIAS 0x84, kẹp 32635, đảo bit) — khớp backend/app/audio/codec.py.
//  - GridPacketizer: cắt luồng mẫu 8 kHz liên tục thành gói AUD1 theo LƯỚI THỜI GIAN đồng hồ server:
//    gói k chứa mẫu thuộc [k·P, (k+1)·P), ts = k·P (ms), gửi ngay khi đã có đủ mẫu tới (k+1)·P.

export const AUDIO_RATE = 8000
export const AUDIO_HEADER = 20
const AUD_MAGIC = [0x41, 0x55, 0x44, 0x31] // 'AUD1'

/** Tạo bộ hạ mẫu inRate → outRate. Trả hàm nhận một khối Float32 và trả các mẫu đầu ra. */
export function makeDownsampler(inRate: number, outRate: number): (x: Float32Array) => Float32Array {
  const ratio = inRate / outRate
  if (Math.abs(ratio - 1) < 1e-9) return (x: Float32Array) => x.slice(0)
  // Biquad thông thấp (RBJ). Hai khâu với Q của Butterworth bậc 4.
  const fc = Math.min(3400, outRate * 0.425)
  const mk = (q: number) => {
    const w0 = (2 * Math.PI * fc) / inRate
    const cs = Math.cos(w0)
    const alpha = Math.sin(w0) / (2 * q)
    const a0 = 1 + alpha
    return { b0: (1 - cs) / 2 / a0, b1: (1 - cs) / a0, b2: (1 - cs) / 2 / a0, a1: (-2 * cs) / a0, a2: (1 - alpha) / a0, x1: 0, x2: 0, y1: 0, y2: 0 }
  }
  const secs = [mk(0.5412), mk(1.3066)]
  let last = 0 // mẫu đã lọc cuối cùng của khối trước
  let t = 1 // vị trí mẫu ra kế tiếp, theo chỉ số của mảng [last, ...khối]
  return (x: Float32Array) => {
    const n = x.length
    const y = new Float32Array(n + 1)
    y[0] = last
    for (let i = 0; i < n; i++) {
      let v = x[i]
      for (let s = 0; s < 2; s++) {
        const f = secs[s]
        const o = f.b0 * v + f.b1 * f.x1 + f.b2 * f.x2 - f.a1 * f.y1 - f.a2 * f.y2
        f.x2 = f.x1; f.x1 = v; f.y2 = f.y1; f.y1 = o
        v = o
      }
      y[i + 1] = v
    }
    const out = new Float32Array(Math.ceil(n / ratio) + 2)
    let m = 0
    while (t < n) {
      const i = Math.floor(t)
      const fr = t - i
      out[m++] = y[i] * (1 - fr) + y[i + 1] * fr
      t += ratio
    }
    t -= n
    last = y[n]
    return out.subarray(0, m)
  }
}

const BIAS = 0x84
const CLIP = 32635

/** PCM16 có dấu → μ-law 8 bit (G.711 chuẩn). */
export function linearToMulaw(sample: number): number {
  let x = sample | 0
  const sign = x < 0 ? 0x80 : 0
  if (x < 0) x = -x
  if (x > CLIP) x = CLIP
  x += BIAS
  const v = x >> 7
  const exponent = v > 0 ? Math.min(7, 31 - Math.clz32(v)) : 0
  const mantissa = (x >> (exponent + 3)) & 0x0f
  return ~(sign | (exponent << 4) | mantissa) & 0xff
}

/** Float [-1, 1] → PCM16 (làm tròn, kẹp). */
export const floatToPcm16 = (f: number) => {
  const s = Math.round(f * 32768)
  return s > 32767 ? 32767 : s < -32768 ? -32768 : s
}

/** RMS dBFS (0 dBFS = biên độ cực đại), giống backend `rms_dbfs`; im lặng tuyệt đối → −100. */
export function rmsDbfs(x: ArrayLike<number>, start = 0, end = x.length): number {
  const n = end - start
  if (n <= 0) return -100
  let acc = 0
  for (let i = start; i < end; i++) acc += x[i] * x[i]
  const rms = Math.sqrt(acc / n)
  return rms > 0 ? Math.max(-100, 20 * Math.log10(rms)) : -100
}

/** Gói AUD1: header `<4sIdHH` little-endian + μ-law. */
export function buildAudioPacket(seq: number, tsMs: number, samples: Float32Array): ArrayBuffer {
  const buf = new ArrayBuffer(AUDIO_HEADER + samples.length)
  const dv = new DataView(buf)
  AUD_MAGIC.forEach((b, i) => dv.setUint8(i, b))
  dv.setUint32(4, seq >>> 0, true)
  dv.setFloat64(8, tsMs, true)
  dv.setUint16(16, AUDIO_RATE, true)
  dv.setUint16(18, 1, true)
  const u = new Uint8Array(buf, AUDIO_HEADER)
  for (let i = 0; i < samples.length; i++) u[i] = linearToMulaw(floatToPcm16(samples[i]))
  return buf
}

/** Nơi nhận gói (CameraStreamer camera chính). */
export interface AudioSink {
  /** offset đồng hồ server − client (ms); null khi chưa sẵn sàng gửi (chưa kết nối/chưa đồng bộ). */
  audioOffset(): number | null
  /** chu kỳ lưới P (ms) — lưới gốc, không nhân bước nhảy fps của ảnh. */
  audioPeriod(): number
  /** gửi gói; false nếu bỏ (WS đóng/nghẽn). */
  sendAudio(buf: ArrayBuffer): boolean
}

const ANCHOR_WINDOW_MS = 10000
const RESYNC_SAMPLES = 40 // lệch > 5 ms so với lưới → căn lại ngay (nhảy/lặp vài ms mẫu)
const SLEW_DEADBAND = 4 // lệch > 0,5 ms → kéo dần 1 mẫu mỗi gói
const GAP_MS = 300 // luồng mẫu bị ngắt (AudioContext dừng, tab treo) → đặt lại mốc thời gian

/**
 * Ánh xạ mẫu → thời gian và cắt gói theo lưới.
 * Thời điểm (đồng hồ client, ms) của mẫu thứ n: anchor + n/8. `anchor` ước lượng bằng MIN của
 * (thời điểm nhận − số mẫu đã nhận/8) trong 10 s gần nhất (khối mẫu chỉ có thể tới muộn, không tới sớm);
 * cửa sổ trượt bám theo trôi giữa đồng hồ âm thanh và đồng hồ hệ thống.
 */
export class GridPacketizer {
  private total = 0 // số mẫu đã nhận (chỉ số toàn cục của mẫu kế tiếp)
  private bufStart = 0 // chỉ số toàn cục của buf[0]
  private buf = new Float32Array(AUDIO_RATE * 4)
  private bufLen = 0
  private anchors: [number, number][] = [] // [thời điểm nhận, ứng viên anchor]
  private anchor = 0
  private nextK: number | null = null
  private nextStart = 0
  private seq = 0
  sent = 0
  dropped = 0
  resyncs = 0

  constructor(private now: () => number = () => Date.now()) {}

  /** Đặt lại hoàn toàn (vd sau khi AudioContext bị gián đoạn). */
  reset() {
    this.anchors = []
    this.nextK = null
    this.bufLen = 0
    this.bufStart = this.total
  }

  push(samples: Float32Array, sink?: AudioSink | null) {
    const t = this.now()
    this.append(samples)
    const cand = t - (this.total * 1000) / AUDIO_RATE
    if (this.anchors.length && cand - this.anchor > GAP_MS) {
      // mẫu tới chậm hơn nhiều so với mốc: luồng bị ngắt → bỏ mốc cũ
      this.anchors = []
      this.nextK = null
    }
    this.anchors.push([t, cand])
    while (this.anchors.length > 1 && this.anchors[0][0] < t - ANCHOR_WINDOW_MS) this.anchors.shift()
    let a = Infinity
    for (const [, c] of this.anchors) if (c < a) a = c
    this.anchor = a
    this.drain(sink)
  }

  /** chỉ số mẫu (toàn cục) ứng với thời điểm server `ms` */
  private idxAt(serverMs: number, offset: number) {
    return Math.round(((serverMs - offset - this.anchor) * AUDIO_RATE) / 1000)
  }

  private drain(sink?: AudioSink | null) {
    const offset = sink?.audioOffset()
    if (!sink || offset == null) {
      this.nextK = null
      this.trim(this.total - AUDIO_RATE)
      return
    }
    const P = sink.audioPeriod()
    const N = Math.round((AUDIO_RATE * P) / 1000)
    for (let guard = 0; guard < 50; guard++) {
      if (this.nextK == null) {
        // mốc đầu tiên có đủ mẫu từ đầu chu kỳ
        const serverAtBuf = this.anchor + (this.bufStart * 1000) / AUDIO_RATE + offset
        this.nextK = Math.ceil(serverAtBuf / P - 1e-9)
        this.nextStart = this.idxAt(this.nextK * P, offset)
      }
      const expected = this.idxAt(this.nextK * P, offset)
      const diff = expected - this.nextStart
      if (Math.abs(diff) > RESYNC_SAMPLES) {
        this.resyncs++
        this.nextStart = expected
      } else if (Math.abs(diff) > SLEW_DEADBAND) {
        // trôi chậm (đồng hồ âm thanh ≠ đồng hồ hệ thống): kéo dần 1 mẫu/gói, không nghe thấy
        this.nextStart += Math.sign(diff)
      }
      if (this.nextStart < this.bufStart) { // mẫu đầu chu kỳ đã bị bỏ → sang mốc sau
        this.nextK = null
        const serverAtBuf = this.anchor + (this.bufStart * 1000) / AUDIO_RATE + offset
        this.nextK = Math.ceil(serverAtBuf / P - 1e-9)
        this.nextStart = this.idxAt(this.nextK * P, offset)
        continue
      }
      const end = this.nextStart + N
      if (end > this.total) break
      const a = this.nextStart - this.bufStart
      const chunk = this.buf.slice(a, a + N)
      const pkt = buildAudioPacket(this.seq, this.nextK * P, chunk)
      if (sink.sendAudio(pkt)) { this.seq = (this.seq + 1) >>> 0; this.sent++ } else this.dropped++
      this.nextK++
      this.nextStart = end
    }
    this.trim(Math.min(this.nextStart, this.total - AUDIO_RATE))
  }

  private append(x: Float32Array) {
    if (this.bufLen + x.length > this.buf.length) {
      const nb = new Float32Array(Math.max(this.buf.length * 2, this.bufLen + x.length))
      nb.set(this.buf.subarray(0, this.bufLen))
      this.buf = nb
    }
    this.buf.set(x, this.bufLen)
    this.bufLen += x.length
    this.total += x.length
  }

  /** bỏ các mẫu có chỉ số toàn cục < keepFrom */
  private trim(keepFrom: number) {
    const drop = Math.min(this.bufLen, Math.max(0, keepFrom - this.bufStart))
    if (drop <= 0) return
    this.buf.copyWithin(0, drop, this.bufLen)
    this.bufLen -= drop
    this.bufStart += drop
  }
}
