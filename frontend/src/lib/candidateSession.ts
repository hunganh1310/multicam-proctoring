// Giữ webcam + streamer của thí sinh xuyên suốt từ trang kiểm tra sang phòng thi.
import { token, wsUrl } from './api'
import { CameraStreamer, openCamera, StreamerStats } from './streamer'

type Listener = (m: any) => void

class CandidateSession {
  attemptId?: number
  stream?: MediaStream
  streamer?: CameraStreamer
  stats?: StreamerStats
  private listeners = new Set<Listener>()
  private statListeners = new Set<(s: StreamerStats) => void>()

  async ensure(attemptId: number, deviceId?: string) {
    if (this.attemptId === attemptId && this.stream?.active && this.streamer) return this.stream
    this.stop()
    this.attemptId = attemptId
    this.stream = await openCamera('user', deviceId)
    this.streamer = new CameraStreamer(this.stream, {
      url: wsUrl(`/ws/cam/${attemptId}/main?token=${encodeURIComponent(token())}`),
      fps: 8,
      width: 640,
      quality: 0.7,
      onMessage: (m) => this.listeners.forEach((l) => l(m)),
      onStats: (s) => { this.stats = s; this.statListeners.forEach((l) => l(s)) },
    })
    this.streamer.start()
    return this.stream
  }

  onMessage(l: Listener) { this.listeners.add(l); return () => { this.listeners.delete(l) } }
  onStats(l: (s: StreamerStats) => void) { this.statListeners.add(l); return () => { this.statListeners.delete(l) } }

  stop() {
    this.streamer?.stop()
    this.stream?.getTracks().forEach((t) => t.stop())
    this.streamer = undefined
    this.stream = undefined
    this.attemptId = undefined
  }
}

export const candidateSession = new CandidateSession()
