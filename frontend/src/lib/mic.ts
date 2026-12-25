// Thu micro máy tính → mẫu 8 kHz mono → gói AUD1 theo lưới thời gian (xem audioDsp.ts, protocol.md).
// Ưu tiên AudioWorklet (mã worklet dựng bằng Blob URL nên chạy được ở mọi nơi deploy, kể cả Vercel);
// trình duyệt không có AudioWorklet (hoặc addModule lỗi) → ScriptProcessor (đã lỗi thời nhưng phổ biến).
import { AUDIO_RATE, AudioSink, GridPacketizer, makeDownsampler, rmsDbfs } from './audioDsp'

export interface MicLevel {
  /** dBFS RMS của khối 50 ms gần nhất */
  db: number
  /** thời điểm (Date.now) */
  at: number
}

export interface MicState {
  active: boolean
  /** micro đang bị tắt tiếng (track muted hoặc tín hiệu bằng 0 liên tục) */
  muted: boolean
  error?: string
  label?: string
  mode?: 'worklet' | 'script'
  sent: number
  dropped: number
}

const BLOCK = AUDIO_RATE / 20 // 50 ms
const ZERO_DB = -99 // tín hiệu bằng 0 tuyệt đối (−100 dBFS)
const ZERO_MUTE_MS = 2000

export async function openMicrophone(): Promise<MediaStream> {
  if (!navigator.mediaDevices?.getUserMedia) throw new Error('Trình duyệt không hỗ trợ micro hoặc trang không chạy qua HTTPS')
  return navigator.mediaDevices.getUserMedia({
    video: false,
    audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: false, channelCount: 1 },
  })
}

function workletUrl(): string {
  const src = `
const makeDownsampler = (${makeDownsampler.toString()});
class Pcm8kProcessor extends AudioWorkletProcessor {
  constructor() {
    super();
    this.ds = makeDownsampler(sampleRate, ${AUDIO_RATE});
    this.acc = new Float32Array(2048);
    this.n = 0;
    this.on = true;
    this.zero = new Float32Array(128);
    this.port.onmessage = (e) => { if (e.data === 'stop') this.on = false; };
  }
  process(inputs) {
    const inp = inputs[0];
    let x = this.zero;
    if (inp && inp.length) {
      x = inp[0];
      if (inp.length > 1) { const m = new Float32Array(x.length); for (const c of inp) for (let i = 0; i < m.length; i++) m[i] += c[i] / inp.length; x = m; }
    }
    const y = this.ds(x);
    if (this.n + y.length > this.acc.length) { this.port.postMessage(this.acc.slice(0, this.n)); this.n = 0; }
    this.acc.set(y, this.n); this.n += y.length;
    if (this.n >= 160) { this.port.postMessage(this.acc.slice(0, this.n)); this.n = 0; }
    return this.on;
  }
}
registerProcessor('pcm8k', Pcm8kProcessor);
`
  return URL.createObjectURL(new Blob([src], { type: 'application/javascript' }))
}

export class MicCapture {
  state: MicState = { active: false, muted: false, sent: 0, dropped: 0 }
  private ctx?: AudioContext
  private nodes: AudioNode[] = []
  private packer = new GridPacketizer()
  private sink: AudioSink | null = null
  private block = new Float32Array(BLOCK)
  private blockN = 0
  private zeroSince = 0
  private trackMuted = false
  private levelListeners = new Set<(l: MicLevel) => void>()
  private stateListeners = new Set<(s: MicState) => void>()
  private resumeOnGesture = () => { void this.ctx?.resume().catch(() => undefined) }
  private closed = false
  lastDb = -100

  constructor(public stream: MediaStream) {}

  async start() {
    const track = this.stream.getAudioTracks()[0]
    if (!track) throw new Error('Không có luồng micro')
    this.state.label = track.label
    this.trackMuted = track.muted
    track.onmute = () => { this.trackMuted = true; this.updateMuted() }
    track.onunmute = () => { this.trackMuted = false; this.updateMuted() }
    track.onended = () => {
      this.state.active = false
      this.state.error = 'Micro đã bị ngắt (rút thiết bị hoặc bị ứng dụng khác chiếm). Hãy kiểm tra micro rồi bấm "Thử mở lại micro".'
      this.setSink(null) // đồ thị âm thanh vẫn chạy và chỉ ra im lặng: ngừng gửi để server biết là mất micro
      this.emitState()
    }
    const AC: typeof AudioContext = (window as any).AudioContext || (window as any).webkitAudioContext
    if (!AC) throw new Error('Trình duyệt không hỗ trợ xử lý âm thanh (Web Audio)')
    const ctx = new AC()
    this.ctx = ctx
    const src = ctx.createMediaStreamSource(this.stream)
    const silent = ctx.createGain()
    silent.gain.value = 0 // không phát tiếng mic ra loa; nối tới đích chỉ để đồ thị được xử lý
    silent.connect(ctx.destination)
    let node: AudioNode | undefined
    if (ctx.audioWorklet && typeof AudioWorkletNode !== 'undefined') {
      const url = workletUrl()
      try {
        await ctx.audioWorklet.addModule(url)
        const w = new AudioWorkletNode(ctx, 'pcm8k', { numberOfInputs: 1, numberOfOutputs: 1, outputChannelCount: [1] })
        w.port.onmessage = (e) => this.onSamples(e.data as Float32Array)
        node = w
        this.state.mode = 'worklet'
      } catch {
        node = undefined
      } finally {
        URL.revokeObjectURL(url)
      }
    }
    if (!node) {
      const sp = ctx.createScriptProcessor(2048, 1, 1)
      const ds = makeDownsampler(ctx.sampleRate, AUDIO_RATE)
      sp.onaudioprocess = (e) => this.onSamples(ds(e.inputBuffer.getChannelData(0)))
      node = sp
      this.state.mode = 'script'
    }
    src.connect(node)
    node.connect(silent)
    this.nodes = [src, node, silent]
    if (this.closed) { this.stop(); return }
    // Chính sách tự phát: AudioContext có thể bắt đầu ở trạng thái suspended → resume ở thao tác kế tiếp.
    ctx.onstatechange = () => {
      if (ctx.state !== 'running' && !this.closed) { this.packer.reset(); void ctx.resume().catch(() => undefined) }
    }
    void ctx.resume().catch(() => undefined)
    window.addEventListener('pointerdown', this.resumeOnGesture, true)
    window.addEventListener('keydown', this.resumeOnGesture, true)
    this.state.active = true
    this.state.error = undefined
    this.emitState()
  }

  setSink(s: AudioSink | null) {
    this.sink = s
    this.packer.reset()
  }

  stop() {
    this.closed = true
    window.removeEventListener('pointerdown', this.resumeOnGesture, true)
    window.removeEventListener('keydown', this.resumeOnGesture, true)
    this.nodes.forEach((n) => {
      try { n.disconnect() } catch { /* đã ngắt */ }
      if (n instanceof AudioWorkletNode) n.port.postMessage('stop')
      if ((n as ScriptProcessorNode).onaudioprocess !== undefined) (n as ScriptProcessorNode).onaudioprocess = null
    })
    this.nodes = []
    void this.ctx?.close().catch(() => undefined)
    this.ctx = undefined
    this.stream.getTracks().forEach((t) => t.stop())
    this.state.active = false
    this.levelListeners.clear()
    this.stateListeners.clear()
  }

  onLevel(l: (x: MicLevel) => void) { this.levelListeners.add(l); return () => { this.levelListeners.delete(l) } }
  onState(l: (s: MicState) => void) { this.stateListeners.add(l); return () => { this.stateListeners.delete(l) } }

  private onSamples(y: Float32Array) {
    if (this.closed || !y.length) return
    // Micro bị tắt tiếng ở hệ điều hành/trình duyệt: ngừng gửi để server coi là mất micro. Không xét tín hiệu
    // bằng 0 (state.muted), vì bộ lọc ồn của một số máy cho ra đúng 0 khi phòng yên tĩnh.
    this.packer.push(y, this.trackMuted ? null : this.sink)
    if (this.packer.sent !== this.state.sent || this.packer.dropped !== this.state.dropped) {
      this.state.sent = this.packer.sent
      this.state.dropped = this.packer.dropped
    }
    // mức âm thanh theo khối 50 ms
    let i = 0
    while (i < y.length) {
      const k = Math.min(BLOCK - this.blockN, y.length - i)
      this.block.set(y.subarray(i, i + k), this.blockN)
      this.blockN += k
      i += k
      if (this.blockN === BLOCK) {
        this.blockN = 0
        const db = rmsDbfs(this.block)
        const at = Date.now()
        this.lastDb = db
        if (db <= ZERO_DB) { if (!this.zeroSince) this.zeroSince = at } else this.zeroSince = 0
        this.updateMuted()
        this.levelListeners.forEach((l) => l({ db, at }))
      }
    }
  }

  private updateMuted() {
    const muted = this.trackMuted || (this.zeroSince > 0 && Date.now() - this.zeroSince > ZERO_MUTE_MS)
    if (muted !== this.state.muted) {
      this.state.muted = muted
      this.emitState()
    }
  }

  private emitState() {
    const s = { ...this.state }
    this.stateListeners.forEach((l) => l(s))
  }
}

export function micErrorMessage(e: any): string {
  const name = e?.name ?? ''
  if (name === 'NotAllowedError' || name === 'SecurityError') return 'Quyền dùng micro bị từ chối. Cho phép micro cho trang này (hoặc trong cấu hình Safe Exam Browser) rồi thử lại.'
  if (name === 'NotFoundError' || name === 'OverconstrainedError') return 'Không tìm thấy micro. Hãy cắm/bật micro rồi thử lại.'
  if (name === 'NotReadableError') return 'Micro đang bị ứng dụng khác sử dụng hoặc lỗi phần cứng. Đóng ứng dụng đó rồi thử lại.'
  return 'Không mở được micro: ' + (e?.message ?? String(e))
}
