// Thu khung hình từ MediaStream, nén JPEG và gửi qua WebSocket kèm timestamp đã quy về đồng hồ server.
//
// Đồng bộ đồng hồ: client gửi {ping, t0}; server trả {pong, t0, ts}. Khi nhận ở t1:
//   offset = ts - (t0 + t1) / 2 ; RTT = t1 - t0
// Lấy trung vị offset của nửa số mẫu có RTT nhỏ nhất (giống backend/app/streaming/sync.py).

const MAGIC = [0x46, 0x52, 0x4d, 0x31] // 'FRM1'
const HEADER = 20

export interface StreamerStats { sent: number; fps: number; offsetMs: number; rttMs: number; connected: boolean; lastError?: string }

export interface StreamerOptions {
  url: string
  fps?: number
  width?: number
  quality?: number
  onMessage?: (msg: any) => void
  onStats?: (s: StreamerStats) => void
}

export class CameraStreamer {
  private ws?: WebSocket
  private timer?: number
  private clockTimer?: number
  private video: HTMLVideoElement
  private canvas = document.createElement('canvas')
  private seq = 0
  private offset = 0
  private samples: [number, number, number][] = []
  private sentTimes: number[] = []
  private busy = false
  private closed = false
  private retry = 0
  stats: StreamerStats = { sent: 0, fps: 0, offsetMs: 0, rttMs: 0, connected: false }

  constructor(stream: MediaStream, private o: StreamerOptions) {
    this.video = document.createElement('video')
    this.video.muted = true
    this.video.playsInline = true
    this.video.srcObject = stream
    void this.video.play().catch(() => undefined)
  }

  start() {
    this.closed = false
    this.connect()
  }

  private connect() {
    const ws = new WebSocket(this.o.url)
    ws.binaryType = 'arraybuffer'
    this.ws = ws
    ws.onopen = () => {
      this.retry = 0
      this.stats.connected = true
      this.samples = []
      this.syncClock()
      const period = 1000 / (this.o.fps ?? 8)
      this.timer = window.setInterval(() => this.capture(), period)
      this.clockTimer = window.setInterval(() => this.syncClock(3), 15000)
      this.emitStats()
    }
    ws.onmessage = (ev) => {
      if (typeof ev.data !== 'string') return
      const msg = JSON.parse(ev.data)
      if (msg.type === 'pong') {
        const t1 = Date.now()
        this.samples.push([msg.t0, msg.ts, t1])
        if (this.samples.length > 30) this.samples.shift()
        this.updateOffset()
      }
      this.o.onMessage?.(msg)
    }
    ws.onclose = (ev) => {
      this.stats.connected = false
      window.clearInterval(this.timer)
      window.clearInterval(this.clockTimer)
      this.emitStats()
      if (ev.code === 4401) {
        this.stats.lastError = 'Không có quyền gửi camera (token sai hoặc đã nộp bài)'
        this.emitStats()
        return
      }
      if (!this.closed) {
        const delay = Math.min(10000, 500 * 2 ** this.retry++)
        window.setTimeout(() => !this.closed && this.connect(), delay)
      }
    }
  }

  private syncClock(n = 8) {
    for (let i = 0; i < n; i++) {
      window.setTimeout(() => {
        if (this.ws?.readyState === WebSocket.OPEN) this.ws.send(JSON.stringify({ type: 'ping', t0: Date.now() }))
      }, i * 120)
    }
  }

  private updateOffset() {
    const scored = this.samples.map(([t0, ts, t1]) => ({ rtt: t1 - t0, off: ts - (t0 + t1) / 2 })).sort((a, b) => a.rtt - b.rtt)
    const best = scored.slice(0, Math.max(1, Math.floor(scored.length / 2))).map((x) => x.off).sort((a, b) => a - b)
    this.offset = best[Math.floor(best.length / 2)]
    this.stats.offsetMs = Math.round(this.offset)
    this.stats.rttMs = Math.round(scored[0].rtt)
  }

  private capture() {
    const ws = this.ws
    if (!ws || ws.readyState !== WebSocket.OPEN || this.busy) return
    if (ws.bufferedAmount > 1_500_000) return // mạng chậm: bỏ khung thay vì dồn độ trễ
    const v = this.video
    if (!v.videoWidth) return
    const w = this.o.width ?? 640
    const h = Math.round((v.videoHeight / v.videoWidth) * w)
    this.canvas.width = w
    this.canvas.height = h
    const ctx = this.canvas.getContext('2d')!
    ctx.drawImage(v, 0, 0, w, h)
    const ts = Date.now() + this.offset // thời điểm chụp theo đồng hồ server
    this.busy = true
    this.canvas.toBlob(async (blob) => {
      this.busy = false
      if (!blob || ws.readyState !== WebSocket.OPEN) return
      const jpeg = new Uint8Array(await blob.arrayBuffer())
      const buf = new ArrayBuffer(HEADER + jpeg.length)
      const dv = new DataView(buf)
      MAGIC.forEach((b, i) => dv.setUint8(i, b))
      dv.setUint32(4, this.seq++ >>> 0, true)
      dv.setFloat64(8, ts, true)
      dv.setUint16(16, w, true)
      dv.setUint16(18, h, true)
      new Uint8Array(buf, HEADER).set(jpeg)
      ws.send(buf)
      this.stats.sent++
      const now = performance.now()
      this.sentTimes.push(now)
      while (this.sentTimes.length && this.sentTimes[0] < now - 3000) this.sentTimes.shift()
      this.stats.fps = Math.round((this.sentTimes.length / 3) * 10) / 10
      if (this.stats.sent % 10 === 0) this.emitStats()
    }, 'image/jpeg', this.o.quality ?? 0.7)
  }

  private emitStats() { this.o.onStats?.({ ...this.stats }) }

  stop() {
    this.closed = true
    window.clearInterval(this.timer)
    window.clearInterval(this.clockTimer)
    this.ws?.close()
  }
}

export async function openCamera(facing: 'user' | 'environment' = 'user', deviceId?: string) {
  return navigator.mediaDevices.getUserMedia({
    audio: false,
    video: deviceId
      ? { deviceId: { exact: deviceId }, width: { ideal: 1280 }, height: { ideal: 720 } }
      : { facingMode: facing, width: { ideal: 1280 }, height: { ideal: 720 } },
  })
}

export function snapshot(stream: MediaStream): Promise<Blob> {
  const v = document.createElement('video')
  v.muted = true
  v.playsInline = true
  v.srcObject = stream
  return new Promise((resolve, reject) => {
    v.onloadeddata = () => {
      const c = document.createElement('canvas')
      c.width = v.videoWidth
      c.height = v.videoHeight
      c.getContext('2d')!.drawImage(v, 0, 0)
      c.toBlob((b) => (b ? resolve(b) : reject(new Error('Không chụp được ảnh'))), 'image/jpeg', 0.92)
    }
    void v.play()
  })
}
