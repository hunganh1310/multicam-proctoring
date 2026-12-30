// Giữ webcam + micro + streamer (và webcam USB làm camera phụ, nếu chọn) của thí sinh xuyên suốt từ trang kiểm tra sang phòng thi.
// Micro mở riêng (getUserMedia audio) để lỗi micro không chặn webcam và báo lỗi được rõ ràng.
import { api, ApiError, token, wsUrl } from './api'
import { cameraErrorMessage, loadCameraPrefs, saveCameraPrefs, streamDeviceId } from './cameraPrefs'
import { MicCapture, micErrorMessage, MicState, openMicrophone } from './mic'
import { CameraStreamer, FatalStreamError, openCamera, StreamerStats } from './streamer'

type Listener = (m: any) => void
const TICKET_TIMEOUT_MS = 8000

/** Camera phụ là webcam USB, chạy ngay trong trang thi. */
export interface SideState { stream?: MediaStream; deviceId?: string; stats?: StreamerStats; error?: string }

/**
 * URL WS camera chính / camera phụ USB: lấy vé dùng một lần (qua kiểm tra SEB) cho MỖI lần kết nối/kết nối lại.
 * Chỉ khi backend cũ không có endpoint vé (404) mới dùng `?token=<JWT>` (chạy được khi SEB_ENFORCE=false).
 */
async function cameraUrl(attemptId: number, camera: 'main' | 'side'): Promise<string> {
  const abort = new AbortController()
  const timer = window.setTimeout(() => abort.abort(), TICKET_TIMEOUT_MS) // mạng chết: đừng treo việc nối lại
  try {
    const r = await api<{ ticket: string; expires_in: number }>(`/api/candidate/attempts/${attemptId}/ws-ticket`, { method: 'POST', signal: abort.signal })
    return wsUrl(`/ws/cam/${attemptId}/${camera}?ticket=${encodeURIComponent(r.ticket)}`)
  } catch (e) {
    if (e instanceof ApiError) {
      if (e.status === 404 && camera === 'main') return wsUrl(`/ws/cam/${attemptId}/main?token=${encodeURIComponent(token())}`)
      if (e.status === 409) throw new FatalStreamError('Bài thi đã kết thúc, không gửi camera nữa', 4409)
      if (e.status === 401 || e.status === 403) {
        throw new FatalStreamError(e.code === 'SEB_REQUIRED' ? 'Cần mở bài thi bằng Safe Exam Browser' : e.message)
      }
    }
    throw e
  } finally {
    window.clearTimeout(timer)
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
    this.stopMain() // giữ camera phụ USB khi chỉ đổi webcam chính
    if (this.sideAttemptId !== undefined && this.sideAttemptId !== attemptId) this.stopSide()
    const seq = ++this.seq
    this.attemptId = attemptId
    this.deviceId = deviceId
    const prefs = loadCameraPrefs(attemptId)
    const wanted = deviceId ?? prefs.mainId
    let stream: MediaStream
    try {
      stream = await openCamera('user', wanted)
    } catch (e: any) {
      // Webcam đã lưu không còn: dùng webcam mặc định (thí sinh tự chọn thiết bị thì báo lỗi)
      if (deviceId || !wanted || !['NotFoundError', 'OverconstrainedError'].includes(e?.name)) throw e
      stream = await openCamera('user')
      if (prefs.source === 'usb' && streamDeviceId(stream) === prefs.sideId) { // không lấy nhầm webcam USB đang làm camera phụ
        stream.getTracks().forEach((t) => t.stop())
        throw e
      }
    }
    if (seq !== this.seq) { // đã bị stop()/mở lại trong lúc chờ quyền camera
      stream.getTracks().forEach((t) => t.stop())
      throw new Error('Phiên camera đã bị huỷ')
    }
    this.stream = stream
    saveCameraPrefs(attemptId, { mainId: streamDeviceId(stream) })
    this.streamer = new CameraStreamer(stream, {
      url: () => cameraUrl(attemptId, 'main'),
      onMessage: (m) => this.listeners.forEach((l) => l(m)),
      onStats: (s) => { this.stats = s; this.statListeners.forEach((l) => l(s)) },
    })
    this.streamer.start()
    if (this.mic?.state.active) this.mic.setSink(this.streamer)
    else void this.ensureMic()
    return stream
  }

  // ------------------------------------------------------------ camera phụ USB
  sideState: SideState = {}
  private sideListeners = new Set<(s: SideState) => void>()
  private sideAttemptId?: number
  private sideStreamer?: CameraStreamer
  private sideSeq = 0

  private setSide(s: SideState) { this.sideState = s; this.sideListeners.forEach((l) => l(s)) }
  onSideState(l: (s: SideState) => void) { this.sideListeners.add(l); return () => { this.sideListeners.delete(l) } }

  /**
   * Mở webcam USB làm camera phụ (gọi sau khi webcam chính đã mở). Không truyền deviceId → dùng webcam đã lưu.
   * Lỗi → sideState.error (không ném). Rút dây → ngừng gửi (server ghi nhận mất camera), cắm lại → tự mở lại.
   */
  async ensureSide(attemptId: number, deviceId = loadCameraPrefs(attemptId).sideId): Promise<void> {
    if (!deviceId) return
    if (this.sideAttemptId === attemptId && this.sideState.deviceId === deviceId && !this.sideState.error) return
    this.releaseSide()
    const seq = this.sideSeq
    if (deviceId === streamDeviceId(this.stream)) {
      this.setSide({ error: 'Webcam này đang là webcam chính diện – hãy chọn webcam khác làm camera phụ.' })
      return
    }
    this.sideAttemptId = attemptId
    this.setSide({ deviceId })
    navigator.mediaDevices?.addEventListener('devicechange', this.onDeviceChange)
    saveCameraPrefs(attemptId, { source: 'usb', sideId: deviceId })
    let stream: MediaStream
    try {
      // 640x480 là đủ (ảnh gửi đi tối đa 512 px) và nhẹ cho hub USB khi chạy 2 webcam cùng lúc
      stream = await openCamera('user', deviceId, 640, 480)
    } catch (e) {
      if (seq === this.sideSeq) this.setSide({ deviceId, error: 'Không mở được webcam USB: ' + cameraErrorMessage(e) })
      return
    }
    if (seq !== this.sideSeq) { stream.getTracks().forEach((t) => t.stop()); return }
    stream.getVideoTracks()[0].onended = () => {
      if (seq !== this.sideSeq) return
      this.releaseSide() // không gửi lặp lại khung hình cuối
      this.setSide({ deviceId, error: 'Webcam USB (camera phụ) đã bị ngắt. Hãy cắm lại ngay, hệ thống sẽ tự kết nối.' })
    }
    this.setSide({ deviceId, stream })
    this.sideStreamer = new CameraStreamer(stream, {
      url: () => cameraUrl(attemptId, 'side'),
      onStats: (stats) => {
        if (seq !== this.sideSeq) return
        if (stats.closeCode) { // bài thi đã kết thúc, hoặc điện thoại vừa thay làm camera phụ
          this.stopSide()
          this.setSide({ error: stats.lastError })
        } else this.setSide({ ...this.sideState, stats })
      },
    })
    this.sideStreamer.start()
  }

  private onDeviceChange = () => {
    if (this.sideAttemptId !== undefined && this.sideState.error) void this.ensureSide(this.sideAttemptId, this.sideState.deviceId)
  }

  private releaseSide() {
    this.sideSeq++
    this.sideStreamer?.stop()
    this.sideStreamer = undefined
    this.sideState.stream?.getTracks().forEach((t) => t.stop())
  }

  stopSide() {
    this.releaseSide()
    this.sideAttemptId = undefined
    navigator.mediaDevices?.removeEventListener('devicechange', this.onDeviceChange)
    this.setSide({})
  }

  // ------------------------------------------------------------ micro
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
    this.stopMain()
    this.stopSide()
  }

  private stopMain() {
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
