// Thu khung hình từ MediaStream theo LƯỚI THỜI GIAN của đồng hồ server, nén JPEG và gửi qua WebSocket.
//
// Đồng bộ đồng hồ: client gửi {ping, t0}; server trả {pong, t0, ts}. Khi nhận ở t1:
//   offset = ts - (t0 + t1) / 2 ; RTT = t1 - t0
// Lấy trung vị offset của nửa số mẫu có RTT nhỏ nhất (giống backend/app/streaming/sync.py). Resync mỗi 15 s.
//
// Lưới chụp (xem .claude/context/protocol.md): P = 1000 / capture_hz (capture_hz lấy từ `hello`, mặc định 5).
// Chụp tại mốc k·P theo đồng hồ server: next = ceil((Date.now() + offset) / P) · P, hẹn giờ next − offset − Date.now().
// Hai camera (webcam + điện thoại/webcam USB) cùng lưới nên khung cùng mốc k được chụp gần như cùng lúc.
// Đến mốc mà mạng đang nghẽn / khung trước chưa nén xong / hẹn giờ trễ quá P/2 → BỎ cả mốc (không dồn).
//
// Đo nghẽn: server báo nhận từng khung (`ack`). Quá MIN_INFLIGHT khung chưa được báo nhận nghĩa là hình đang kẹt trên
// đường truyền → bỏ mốc, nên hình tới server không bao giờ cũ quá khoảng 1 s. bufferedAmount không đủ để biết điều này
// vì hệ điều hành và proxy còn giữ thêm dữ liệu. Suốt STALL_MS không có `ack` nào về → kết nối coi như chết, nối lại
// ngay. Còn `ack` về, dù chậm, thì giữ kết nối: cắt đi chỉ làm mạng yếu phải gánh thêm dữ liệu dở dang.
//
// Thích ứng: hạ chất lượng trước (bậc TIERS), chỉ khi ở bậc thấp nhất mới giảm fps (chụp mốc chẵn 2P, vẫn thẳng lưới).
// Trần chất lượng là bậc mặc định (512 px, 0,6): ưu tiên băng thông và đồng bộ hơn độ nét, không tự nâng lên 640.
//
// Âm thanh (camera chính): MicCapture gọi sendAudio() với gói AUD1 theo cùng lưới P gốc (không nhân bước nhảy fps).
// Gói âm thanh nhỏ (~1,6 KB/200 ms) được ưu tiên: vẫn gửi khi ảnh phải bỏ mốc, chỉ bỏ khi bufferedAmount > AUDIO_BUFFER_HIGH.

const MAGIC = [0x46, 0x52, 0x4d, 0x31] // 'FRM1'
const HEADER = 20

/** Bậc chất lượng: [chiều rộng px, chất lượng JPEG]. Bậc 0 = mặc định = trần (không có bậc 640). */
export const TIERS: ReadonlyArray<readonly [number, number]> = [[512, 0.6], [480, 0.5], [384, 0.5], [320, 0.45]]
export const DEFAULT_TIER = 0
const BUFFER_HIGH = 64 * 1024 // byte
const AUDIO_BUFFER_HIGH = 96 * 1024 // byte
const MIN_INFLIGHT = 3
const MAX_INFLIGHT = 5
const STALL_MS = 6000
const OPEN_TIMEOUT_MS = 10000
const CLOSE_ABANDONED = 4000 // tự bỏ kết nối kẹt để nối lại: server coi như rớt mạng, không phải tắt camera
const DROP_WINDOW_MS = 2000
const DROP_LIMIT = 2
const DOWNGRADE_COOLDOWN_MS = 2000
const UPGRADE_AFTER_MS = 10000
const UPGRADE_AFTER_MAX_MS = 80000 // vừa nâng bậc đã nghẽn lại → lần sau chờ lâu gấp đôi, để không lên xuống liên tục
const WEAK_HOLD_MS = 8000
const STATS_EVERY_MS = 2000
const DEFAULT_HZ = 5

export interface StreamerStats {
  sent: number
  /** fps gửi thực tế (3 s gần nhất) */
  fps: number
  offsetMs: number
  rttMs: number
  connected: boolean
  /** capture_hz của server */
  hz: number
  /** tần số chụp hiện tại (= hz / stride) */
  effHz: number
  /** nhãn bậc, vd "512x0.60" */
  tier: string
  tierIndex: number
  /** số mốc đã bỏ (cộng dồn) */
  dropped: number
  /** băng thông gửi (kbit/s) */
  kbps: number
  /** chất lượng đường truyền để hiện cho thí sinh */
  net: 'good' | 'weak' | 'lost'
  lastError?: string
  /** mã đóng WS khiến streamer dừng hẳn (4400/4401/4409/4410) */
  closeCode?: number
}

/** Lỗi khi lấy URL WS mà không nên thử lại; `closeCode` nếu tương đương một mã đóng WS (vd 4409: đã kết thúc). */
export class FatalStreamError extends Error {
  fatal = true
  constructor(message: string, public closeCode?: number) { super(message) }
}

export interface StreamerOptions {
  /** URL WS cố định, hoặc hàm lấy URL mới mỗi lần (kết nối lại) — vd lấy vé WS dùng một lần. */
  url: string | (() => Promise<string>)
  /** Thẻ <video> đang hiển thị stream (tái dùng thay vì tạo thẻ ẩn — cần cho Safari iOS). */
  video?: HTMLVideoElement
  onMessage?: (msg: any) => void
  onStats?: (s: StreamerStats) => void
}

const tierLabel = (i: number) => `${TIERS[i][0]}x${TIERS[i][1].toFixed(2)}`

export class CameraStreamer {
  private ws?: WebSocket
  private gen = 0
  private captureTimer?: number
  private clockTimer?: number
  private statsTimer?: number
  private startTimer?: number
  private retryTimer?: number
  private video: HTMLVideoElement
  private track?: MediaStreamTrack
  private canvas = document.createElement('canvas')
  private seq = 0
  private offset = 0
  private samples: [number, number, number][] = []
  private sentTimes: number[] = []
  private busy = false
  private closed = true
  private retry = 0
  private authFails = 0
  private capturing = false
  private hz = DEFAULT_HZ
  private stride = 1
  private tier = DEFAULT_TIER
  private lastMark = 0
  private dropped = 0
  private dropTimes: number[] = []
  private lastChange = 0
  private lastTrouble = 0
  private upgradeAfter = UPGRADE_AFTER_MS
  private lastUpgrade = -Infinity
  private acks = false
  /** khung đã gửi mà server chưa báo nhận */
  private inflight: { seq: number; t: number }[] = []
  private lastAck = 0
  /** RTT nhỏ nhất của cả kết nối (ms): độ trễ của đường truyền khi không nghẽn */
  private baseRtt = 0
  private endedSent = false
  private openTimer?: number
  private winBytes = 0
  private winStart = 0
  stats: StreamerStats = {
    sent: 0, fps: 0, offsetMs: 0, rttMs: 0, connected: false, hz: DEFAULT_HZ, effHz: DEFAULT_HZ,
    tier: tierLabel(DEFAULT_TIER), tierIndex: DEFAULT_TIER, dropped: 0, kbps: 0, net: 'lost',
  }

  constructor(stream: MediaStream, private o: StreamerOptions) {
    this.track = stream.getVideoTracks()[0]
    if (o.video) {
      this.video = o.video
    } else {
      this.video = document.createElement('video')
      this.video.muted = true
      this.video.playsInline = true
      this.video.setAttribute('playsinline', '')
      this.video.srcObject = stream
      void this.video.play().catch(() => undefined)
    }
  }

  start() {
    if (!this.closed) return
    this.closed = false
    void this.connect()
  }

  stop() {
    this.closed = true
    this.capturing = false
    this.gen++
    this.clearTimers()
    window.clearTimeout(this.retryTimer)
    const ws = this.ws
    this.ws = undefined
    ws?.close(1000) // chủ động dừng: server phân biệt với rớt mạng
  }

  // ------------------------------------------------------------ kết nối
  private async connect() {
    const gen = ++this.gen
    let url: string
    try {
      url = typeof this.o.url === 'string' ? this.o.url : await this.o.url()
    } catch (e: any) {
      if (this.closed || gen !== this.gen) return
      this.stats.lastError = e?.message ?? String(e)
      if (e?.closeCode) this.stats.closeCode = e.closeCode
      this.emitStats()
      if (!e?.fatal) this.reconnectLater()
      return
    }
    if (this.closed || gen !== this.gen) return
    let ws: WebSocket
    try {
      ws = new WebSocket(url)
    } catch (e: any) {
      this.stats.lastError = 'Không mở được WebSocket: ' + (e?.message ?? e)
      this.emitStats()
      this.reconnectLater()
      return
    }
    ws.binaryType = 'arraybuffer'
    this.ws = ws
    this.acks = false
    this.inflight = []
    this.lastAck = 0
    this.baseRtt = 0
    this.endedSent = false
    this.openTimer = window.setTimeout(() => this.abandon('Kết nối máy chủ camera quá lâu. Đang thử lại…'), OPEN_TIMEOUT_MS)
    let opened = false
    ws.onopen = () => {
      if (ws !== this.ws) return
      window.clearTimeout(this.openTimer)
      opened = true
      this.retry = 0
      this.stats.connected = true
      this.stats.lastError = undefined
      this.samples = []
      this.syncClock(8)
      this.clockTimer = window.setInterval(() => this.syncClock(3), 15000)
      this.winBytes = 0
      this.winStart = performance.now()
      this.statsTimer = window.setInterval(() => this.sendClientStats(), STATS_EVERY_MS)
      // Dự phòng: nếu chưa đủ mẫu đồng hồ sau 1,5 s vẫn bắt đầu chụp (offset sẽ được chỉnh dần).
      this.startTimer = window.setTimeout(() => this.startCapture(), 1500)
      this.emitStats()
    }
    ws.onmessage = (ev) => {
      if (ws !== this.ws || typeof ev.data !== 'string') return
      let msg: any
      try { msg = JSON.parse(ev.data) } catch { return }
      if (msg.type === 'hello') {
        this.acks = msg.ack === true
        const hz = Number(msg.capture_hz)
        this.hz = hz > 0 && hz <= 30 ? hz : DEFAULT_HZ
        this.stats.hz = this.hz
        this.stats.effHz = this.hz / this.stride
        // Ước lượng thô ban đầu (sai số = độ trễ một chiều) cho tới khi có mẫu ping/pong.
        if (!this.samples.length && typeof msg.server_ts === 'number') this.offset = msg.server_ts - Date.now()
      } else if (msg.type === 'ack') {
        while (this.inflight.length && this.inflight[0].seq <= msg.seq) this.inflight.shift()
        this.lastAck = performance.now()
        return
      } else if (msg.type === 'pong') {
        const t1 = Date.now()
        this.samples.push([msg.t0, msg.ts, t1])
        if (this.samples.length > 30) this.samples.shift()
        this.baseRtt = Math.min(this.baseRtt || Infinity, t1 - msg.t0)
        this.updateOffset()
        if (this.samples.length >= 3) this.startCapture()
      }
      this.o.onMessage?.(msg)
    }
    ws.onclose = (ev) => {
      if (ws !== this.ws) return
      this.stats.connected = false
      this.clearTimers()
      if (ev.code === 4409 || ev.code === 4400) {
        // 4409: lượt thi đã kết thúc (nộp bài hoặc giám thị dừng hẳn); 4400: camera không hợp lệ → dừng hẳn, không thử lại
        this.stats.closeCode = ev.code
        this.stats.lastError = ev.code === 4409 ? 'Bài thi đã kết thúc – ngừng gửi camera.' : 'Camera không hợp lệ cho lượt thi này.'
        this.closed = true
        this.emitStats()
        return
      }
      if (ev.code === 4410) {
        // Đã có kết nối khác cho cùng camera (điện thoại ↔ webcam USB, trang mở ở cửa sổ khác): không giành lại
        this.stats.closeCode = ev.code
        this.stats.lastError = 'Camera này đã được chuyển sang thiết bị hoặc cửa sổ khác.'
        this.closed = true
        this.emitStats()
        return
      }
      if (ev.code === 4401) {
        this.authFails++
        // URL động (vé dùng một lần): vé có thể hết hạn giữa chừng → thử lấy vé mới vài lần.
        if (typeof this.o.url === 'string' || this.authFails >= 3) {
          this.stats.closeCode = 4401
          this.closed = true
          this.stats.lastError = 'Không có quyền gửi camera (mã sai hoặc đã hết hạn)'
          this.emitStats()
          return
        }
      } else {
        this.authFails = 0
      }
      // Server từ chối trước khi bắt tay (trình duyệt chỉ thấy mã 1006) hoặc mất mạng: báo lỗi, vẫn thử lại.
      if (!opened && this.retry >= 2) this.stats.lastError = 'Không kết nối được máy chủ camera (mất mạng, hoặc mã đã hết hạn). Đang thử lại…'
      this.emitStats()
      this.reconnectLater()
    }
  }

  /** Bỏ kết nối đang kẹt và nối lại. Không chờ `onclose`: khi mất mạng trình duyệt có thể mất cả phút mới báo đóng. */
  private abandon(reason: string) {
    const ws = this.ws
    if (this.closed || !ws) return
    this.ws = undefined // mọi handler của kết nối cũ tự bỏ qua
    this.clearTimers()
    this.stats.connected = false
    this.stats.lastError = reason
    this.emitStats()
    ws.close(CLOSE_ABANDONED)
    this.reconnectLater()
  }

  private reconnectLater() {
    if (this.closed) return
    const delay = Math.min(10000, 500 * 2 ** this.retry++)
    window.clearTimeout(this.retryTimer)
    this.retryTimer = window.setTimeout(() => { if (!this.closed) void this.connect() }, delay)
  }

  private clearTimers() {
    window.clearTimeout(this.captureTimer)
    window.clearInterval(this.clockTimer)
    window.clearInterval(this.statsTimer)
    window.clearTimeout(this.startTimer)
    window.clearTimeout(this.openTimer)
    this.capturing = false
  }

  // ------------------------------------------------------------ đồng hồ
  private syncClock(n = 8) {
    const ws = this.ws
    if (!ws) return
    for (let i = 0; i < n; i++) {
      window.setTimeout(() => {
        if (ws === this.ws && ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify({ type: 'ping', t0: Date.now() }))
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

  // ------------------------------------------------------------ lưới chụp
  private period() { return (1000 / this.hz) * this.stride }

  private startCapture() {
    if (this.capturing || this.ws?.readyState !== WebSocket.OPEN) return
    window.clearTimeout(this.startTimer)
    this.capturing = true
    this.lastMark = 0
    this.lastChange = performance.now()
    this.lastTrouble = 0
    this.dropTimes = []
    this.schedule()
  }

  private schedule() {
    if (!this.capturing) return
    const P = this.period()
    const serverNow = Date.now() + this.offset
    let mark = Math.ceil(serverNow / P) * P
    if (mark <= this.lastMark) mark = (Math.floor(this.lastMark / P) + 1) * P
    // Hẹn giờ trễ (tab nền, CPU bận) làm lỡ trọn mốc → tính là bỏ mốc.
    if (this.lastMark > 0 && !document.hidden) {
      const missed = Math.round((mark - this.lastMark) / P) - 1
      if (missed > 0) this.dropped += missed
    }
    const delay = Math.max(0, mark - this.offset - Date.now())
    this.captureTimer = window.setTimeout(() => this.tick(mark), delay)
  }

  private tick(mark: number) {
    if (!this.capturing) return
    try {
      this.onMark(mark)
    } finally {
      this.lastMark = mark
      this.schedule()
    }
  }

  private onMark(mark: number) {
    const ws = this.ws
    if (!ws || ws.readyState !== WebSocket.OPEN) return
    const now = performance.now()
    const P = this.period()
    const late = Date.now() + this.offset - mark
    const jammed = this.jammed(ws)
    if (late > P / 2 || this.busy || jammed) {
      this.registerDrop(now)
      this.adapt(now)
      return
    }
    // Camera bị rút: thẻ <video> vẫn giữ khung cuối, gửi lặp lại thì server không biết là đã mất hình
    if (this.track?.readyState === 'ended') {
      if (!this.endedSent) ws.send(JSON.stringify({ type: 'camera_ended' })) // không phải do mạng: server xử lý sớm hơn
      this.endedSent = true
      return
    }
    const v = this.video
    if (!v.videoWidth || !v.videoHeight) return
    this.capture(ws)
    this.adapt(now)
  }

  /** Hình đang kẹt trên đường truyền. Mạng có RTT lớn thì cho phép nhiều khung trên đường hơn. */
  private jammed(ws: WebSocket) {
    if (ws.bufferedAmount > BUFFER_HIGH) return true
    const allowed = Math.ceil(this.baseRtt / this.period()) + 2
    return this.acks && this.inflight.length >= Math.min(MAX_INFLIGHT, Math.max(MIN_INFLIGHT, allowed))
  }

  private registerDrop(now: number) {
    if (document.hidden) return // trang ẩn: không tính vào thích ứng
    this.dropped++
    this.dropTimes.push(now)
  }

  private adapt(now: number) {
    if (document.hidden) return
    while (this.dropTimes.length && this.dropTimes[0] < now - DROP_WINDOW_MS) this.dropTimes.shift()
    const congested = this.dropTimes.length >= DROP_LIMIT
    if (congested) {
      this.lastTrouble = now
      if (now - this.lastChange < DOWNGRADE_COOLDOWN_MS) return
      if (now - this.lastUpgrade < UPGRADE_AFTER_MS) {
        this.upgradeAfter = Math.min(UPGRADE_AFTER_MAX_MS, this.upgradeAfter * 2)
        this.lastUpgrade = -Infinity // một lần nâng hụt chỉ tính một lần
      }
      if (this.tier < TIERS.length - 1) this.tier++
      else if (this.stride === 1) this.stride = 2 // bậc thấp nhất rồi: giảm fps, chụp mốc chẵn 2P
      else return
    } else {
      if (now - this.lastTrouble < this.upgradeAfter || now - this.lastChange < this.upgradeAfter) return
      if (this.stride > 1) this.stride = 1 // khôi phục fps trước, rồi mới nâng chất lượng
      else if (this.tier > 0) this.tier--
      else { this.upgradeAfter = UPGRADE_AFTER_MS; return }
      this.lastUpgrade = now
    }
    this.lastChange = now
    this.dropTimes = []
    this.stats.tier = tierLabel(this.tier)
    this.stats.tierIndex = this.tier
    this.stats.effHz = this.hz / this.stride
    this.emitStats()
  }

  private capture(ws: WebSocket) {
    const v = this.video
    const [tw, quality] = TIERS[this.tier]
    // Ảnh dọc (điện thoại dựng đứng): giới hạn chiều cao, nếu không ảnh lớn gấp hơn 3 lần ảnh ngang cùng chiều rộng
    const scale = Math.min(1, tw / v.videoWidth, (tw * 1.25) / v.videoHeight)
    const w = Math.round(v.videoWidth * scale)
    const h = Math.round(v.videoHeight * scale)
    if (this.canvas.width !== w) this.canvas.width = w
    if (this.canvas.height !== h) this.canvas.height = h
    const ctx = this.canvas.getContext('2d')
    if (!ctx) return
    ctx.drawImage(v, 0, 0, w, h)
    const ts = Date.now() + this.offset // thời điểm chụp thực theo đồng hồ server (ms)
    this.busy = true
    this.canvas.toBlob((blob) => {
      if (!blob) { this.busy = false; return }
      blob.arrayBuffer().then((ab) => {
        this.busy = false
        if (ws !== this.ws || ws.readyState !== WebSocket.OPEN) return
        const jpeg = new Uint8Array(ab)
        const buf = new ArrayBuffer(HEADER + jpeg.length)
        const dv = new DataView(buf)
        MAGIC.forEach((b, i) => dv.setUint8(i, b))
        const seq = this.seq++ >>> 0
        dv.setUint32(4, seq, true)
        dv.setFloat64(8, ts, true)
        dv.setUint16(16, w, true)
        dv.setUint16(18, h, true)
        new Uint8Array(buf, HEADER).set(jpeg)
        ws.send(buf)
        this.winBytes += buf.byteLength
        this.stats.sent++
        const now = performance.now()
        if (this.acks) this.inflight.push({ seq, t: now })
        this.sentTimes.push(now)
        while (this.sentTimes.length && this.sentTimes[0] < now - 3000) this.sentTimes.shift()
        this.stats.fps = Math.round((this.sentTimes.length / 3) * 10) / 10
      }).catch(() => { this.busy = false })
    }, 'image/jpeg', quality)
  }

  // ------------------------------------------------------------ âm thanh (AudioSink)
  /** offset đồng hồ (ms) khi đã kết nối và bắt đầu lưới chụp; null nếu chưa sẵn sàng. */
  audioOffset(): number | null {
    return this.capturing && this.ws?.readyState === WebSocket.OPEN ? this.offset : null
  }

  /** chu kỳ lưới gốc P = 1000 / capture_hz (không nhân bước nhảy fps của ảnh). */
  audioPeriod(): number { return 1000 / this.hz }

  /** Gửi gói AUD1 ngay (không xếp hàng ở client); bỏ gói khi WS đóng hoặc nghẽn nặng. */
  sendAudio(buf: ArrayBuffer): boolean {
    const ws = this.ws
    if (!ws || ws.readyState !== WebSocket.OPEN || ws.bufferedAmount > AUDIO_BUFFER_HIGH) return false
    ws.send(buf)
    this.winBytes += buf.byteLength
    return true
  }

  // ------------------------------------------------------------ thống kê
  private sendClientStats() {
    const now = performance.now()
    if (this.inflight.length && now - Math.max(this.lastAck, this.inflight[0].t) > STALL_MS && !document.hidden) {
      this.abandon('Mạng bị đứng, đang nối lại…')
      return
    }
    const secs = Math.max(0.001, (now - this.winStart) / 1000)
    this.stats.kbps = Math.round((this.winBytes * 8) / 1000 / secs)
    this.stats.dropped = this.dropped
    this.winBytes = 0
    this.winStart = now
    const ws = this.ws
    if (ws?.readyState === WebSocket.OPEN) {
      const [width, quality] = TIERS[this.tier]
      ws.send(JSON.stringify({
        type: 'stats_client', tier: tierLabel(this.tier), dropped: this.dropped, kbps: this.stats.kbps,
        width, quality, hz: this.hz / this.stride,
      }))
    }
    this.emitStats()
  }

  private emitStats() {
    this.stats.dropped = this.dropped
    this.stats.net = !this.stats.connected ? 'lost'
      : this.lastTrouble > 0 && performance.now() - this.lastTrouble < WEAK_HOLD_MS ? 'weak' : 'good'
    this.o.onStats?.({ ...this.stats })
  }
}

export async function openCamera(facing: 'user' | 'environment' = 'user', deviceId?: string, width = 1280, height = 720) {
  if (!navigator.mediaDevices?.getUserMedia) {
    throw new Error('Trình duyệt không hỗ trợ camera hoặc trang không chạy qua HTTPS')
  }
  return navigator.mediaDevices.getUserMedia({
    audio: false,
    video: deviceId
      ? { deviceId: { exact: deviceId }, width: { ideal: width }, height: { ideal: height } }
      : { facingMode: facing, width: { ideal: width }, height: { ideal: height } },
  })
}

export function snapshot(stream: MediaStream): Promise<Blob> {
  const v = document.createElement('video')
  v.muted = true
  v.playsInline = true
  v.setAttribute('playsinline', '')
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
