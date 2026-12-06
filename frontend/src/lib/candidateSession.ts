// Giữ webcam + micro + streamer của thí sinh xuyên suốt từ trang kiểm tra sang phòng thi.
// Micro mở riêng (getUserMedia audio) để lỗi micro không chặn webcam và báo lỗi được rõ ràng.
import { api, ApiError, token, wsUrl } from './api'
import { MicCapture, micErrorMessage, MicState, openMicrophone } from './mic'
import { CameraStreamer, FatalStreamError, openCamera, StreamerStats } from './streamer'

type Listener = (m: any) => void

/**
 * URL WS camera chính: lấy vé dùng một lần (qua kiểm tra SEB) cho MỖI lần kết nối/kết nối lại.
 * Chỉ khi backend cũ không có endpoint vé (404) mới dùng `?token=<JWT>` (chạy được khi SEB_ENFORCE=false).
 */
async function mainCameraUrl(attemptId: number): Promise<string> {
  try {
    const r = await api<{ ticket: string; expires_in: number }>(`/api/candidate/attempts/${attemptId}/ws-ticket`, { method: 'POST' })
    return wsUrl(`/ws/cam/${attemptId}/main?ticket=${encodeURIComponent(r.ticket)}`)
  } catch (e) {
    if (e instanceof ApiError) {
      if (e.status === 404) return wsUrl(`/ws/cam/${attemptId}/main?token=${encodeURIComponent(token())}`)
      if (e.status === 409) throw new FatalStreamError('Bạn đã nộp bài, không gửi camera nữa')
      if (e.status === 401 || e.status === 403) {
        throw new FatalStreamError(e.code === 'SEB_REQUIRED' ? 'Cần mở bài thi bằng Safe Exam Browser' : e.message)
      }
    }
    throw e
  }
}

class CandidateSession {
  attemptId?: number
  stream?: MediaStream
  streamer?: CameraStreamer
  stats?: StreamerStats
  mic?: MicCapture
  micState?: MicState
  private micListeners = new Set<(s: MicState | undefined) => void>()
  private micPending?: Promise<MicCapture | undefined>
  private deviceId?: string
  private listeners = new Set<Listener>()
  private statListeners = new Set<(s: StreamerStats) => void>()

  private pending?: { key: string; promise: Promise<MediaStream> }
  private seq = 0

  ensure(attemptId: number, deviceId?: string): Promise<MediaStream> {
    const sameDevice = deviceId === undefined || deviceId === this.deviceId
    if (this.attemptId === attemptId && this.stream?.active && this.streamer && sameDevice) {
      return Promise.resolve(this.stream)
    }
    const key = `${attemptId}|${deviceId ?? ''}`
    if (this.pending && (this.pending.key === key || (deviceId === undefined && this.pending.key.startsWith(`${attemptId}|`)))) {
      return this.pending.promise // đang mở camera cho cùng lượt thi (vd React StrictMode gọi effect 2 lần)
    }
    const promise = this.open(attemptId, deviceId)
    const entry = { key, promise }
    this.pending = entry
    const clear = () => { if (this.pending === entry) this.pending = undefined }
    promise.then(clear, clear)
    return promise
  }

  private async open(attemptId: number, deviceId?: string) {
    this.stop()
    const seq = ++this.seq
    this.attemptId = attemptId
    this.deviceId = deviceId
    const stream = await openCamera('user', deviceId)
    if (seq !== this.seq) { // đã bị stop()/mở lại trong lúc chờ quyền camera
      stream.getTracks().forEach((t) => t.stop())
      throw new Error('Phiên camera đã bị huỷ')
    }
    this.stream = stream
    this.streamer = new CameraStreamer(stream, {
      url: () => mainCameraUrl(attemptId),
      onMessage: (m) => this.listeners.forEach((l) => l(m)),
      onStats: (s) => { this.stats = s; this.statListeners.forEach((l) => l(s)) },
    })
    this.streamer.start()
    if (this.mic?.state.active) this.mic.setSink(this.streamer)
    else void this.ensureMic()
    return stream
  }

  /** Mở micro (nếu chưa) và nối vào streamer camera chính. Lỗi → micState.error (không ném). */
  ensureMic(): Promise<MicCapture | undefined> {
    if (this.mic?.state.active) { this.mic.setSink(this.streamer ?? null); return Promise.resolve(this.mic) }
    if (this.micPending) return this.micPending
    const seq = this.seq
    const p = (async () => {
      this.mic?.stop()
      this.mic = undefined
      this.setMicState({ active: false, muted: false, sent: 0, dropped: 0 })
      let mic: MicCapture | undefined
      try {
        const ms = await openMicrophone()
        if (seq !== this.seq) { ms.getTracks().forEach((t) => t.stop()); return undefined }
        mic = new MicCapture(ms)
        mic.onState((st) => { if (this.mic === mic) this.setMicState(st) })
        this.mic = mic
        await mic.start()
        if (seq !== this.seq || this.mic !== mic) { mic.stop(); return undefined }
        mic.setSink(this.streamer ?? null)
        this.setMicState({ ...mic.state })
        return mic
      } catch (e: any) {
        mic?.stop()
        if (this.mic === mic) this.mic = undefined
        this.setMicState({ active: false, muted: false, sent: 0, dropped: 0, error: micErrorMessage(e) })
        return undefined
      }
    })()
    this.micPending = p
    const clear = () => { if (this.micPending === p) this.micPending = undefined }
    p.then(clear, clear)
    return p
  }

  private setMicState(s: MicState | undefined) {
    this.micState = s
    this.micListeners.forEach((l) => l(s))
  }

  onMicState(l: (s: MicState | undefined) => void) { this.micListeners.add(l); return () => { this.micListeners.delete(l) } }

  onMessage(l: Listener) { this.listeners.add(l); return () => { this.listeners.delete(l) } }
  onStats(l: (s: StreamerStats) => void) { this.statListeners.add(l); return () => { this.statListeners.delete(l) } }

  stop() {
    this.seq++
    this.pending = undefined
    this.streamer?.stop()
    this.mic?.stop()
    this.mic = undefined
    this.micPending = undefined
    this.setMicState(undefined)
    this.stream?.getTracks().forEach((t) => t.stop())
    this.streamer = undefined
    this.stream = undefined
    this.attemptId = undefined
    this.deviceId = undefined
    this.stats = undefined
  }
}

export const candidateSession = new CandidateSession()
