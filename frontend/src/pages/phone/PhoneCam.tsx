// Trang dành cho điện thoại (camera phụ) – mở bằng cách quét mã QR, xác thực bằng phone token (không cần SEB).
// Chạy trên Safari iOS / Chrome Android: video `playsinline`, giữ màn hình sáng bằng Wake Lock (nếu có),
// cảnh báo khi trang bị ẩn (chuyển ứng dụng/khoá màn hình làm trình duyệt dừng camera) và tự mở lại camera.
import { useEffect, useRef, useState } from 'react'
import { useParams, useSearchParams } from 'react-router-dom'
import { wsUrl } from '../../lib/api'
import { SIDE_PLACEMENT } from '../../lib/cameraPrefs'
import { CameraStreamer, openCamera, StreamerStats } from '../../lib/streamer'

export default function PhoneCam() {
  const { attemptId } = useParams()
  const [qs] = useSearchParams()
  const t = qs.get('t') ?? ''
  const videoRef = useRef<HTMLVideoElement>(null)
  const streamRef = useRef<MediaStream>()
  const [facing, setFacing] = useState<'environment' | 'user'>('environment')
  const [restart, setRestart] = useState(0)
  const [stats, setStats] = useState<StreamerStats>()
  const [err, setErr] = useState('')
  const [hiddenNote, setHiddenNote] = useState('')
  const [wakeOk, setWakeOk] = useState<boolean | null>(null)
  // Server đóng WS với mã 4409 (bài thi đã kết thúc: nộp bài hoặc bị giám thị dừng) / 4410 (đã chuyển sang nguồn camera phụ khác) / 4401 (mã sai, hết hạn) / 4400: dừng hẳn, không mở lại camera
  const [ended, setEnded] = useState<number | null>(null)
  const endedRef = useRef<number | null>(null)

  // Camera + streamer (mở lại khi đổi camera hoặc sau khi trình duyệt dừng camera lúc chạy nền)
  useEffect(() => {
    if (endedRef.current) return
    let cancelled = false
    let streamer: CameraStreamer | undefined
    setErr('')
    openCamera(facing).then((s) => {
      if (cancelled) { s.getTracks().forEach((tr) => tr.stop()); return }
      streamRef.current = s
      const v = videoRef.current
      if (v) { v.srcObject = s; void v.play().catch(() => undefined) }
      s.getVideoTracks().forEach((tr) => {
        tr.onended = () => {
          if (cancelled || endedRef.current) return
          setErr('Camera đã bị dừng. Đang mở lại…')
          if (document.visibilityState === 'visible') window.setTimeout(() => !cancelled && setRestart((r) => r + 1), 800)
        }
      })
      streamer = new CameraStreamer(s, {
        url: wsUrl(`/ws/cam/${attemptId}/side?token=${encodeURIComponent(t)}`),
        video: v ?? undefined,
        onStats: (st) => {
          setStats(st)
          if (st.closeCode && !cancelled) {
            endedRef.current = st.closeCode
            setEnded(st.closeCode)
            streamer?.stop()
            streamRef.current?.getTracks().forEach((tr) => tr.stop())
          }
        },
      })
      streamer.start()
    }).catch((e) => {
      if (!cancelled) setErr('Không mở được camera: ' + e.message + '. Hãy mở trang bằng HTTPS và cho phép quyền camera.')
    })
    return () => {
      cancelled = true
      streamer?.stop()
      streamRef.current?.getTracks().forEach((tr) => tr.stop())
      streamRef.current = undefined
    }
  }, [attemptId, t, facing, restart])

  // Giữ màn hình sáng + theo dõi chuyển nền
  useEffect(() => {
    let wake: any
    let hiddenAt = 0
    let disposed = false
    const wl = (navigator as any).wakeLock
    const acquire = async () => {
      if (!wl || document.visibilityState !== 'visible') { if (!wl) setWakeOk(false); return }
      if (wake && !wake.released) return
      try {
        wake = await wl.request('screen')
        if (disposed) { wake.release?.(); return }
        setWakeOk(true)
      } catch {
        setWakeOk(false)
      }
    }
    void acquire()
    const onVis = () => {
      if (document.visibilityState === 'hidden') {
        hiddenAt = Date.now()
        return
      }
      if (hiddenAt) {
        const secs = Math.round((Date.now() - hiddenAt) / 1000)
        setHiddenNote(`Trang camera vừa bị ẩn khoảng ${secs} giây: trong thời gian đó điện thoại KHÔNG gửi hình và giám thị sẽ thấy mất camera phụ. Đừng chuyển ứng dụng, mở thông báo hay khoá màn hình.`)
        hiddenAt = 0
      }
      if (endedRef.current) return
      void acquire() // Wake Lock tự nhả khi trang ẩn
      const s = streamRef.current
      if (!s || s.getVideoTracks().some((tr) => tr.readyState === 'ended')) setRestart((r) => r + 1)
      else void videoRef.current?.play().catch(() => undefined)
    }
    document.addEventListener('visibilitychange', onVis)
    window.addEventListener('pageshow', onVis)
    return () => {
      disposed = true
      document.removeEventListener('visibilitychange', onVis)
      window.removeEventListener('pageshow', onVis)
      wake?.release?.().catch?.(() => undefined)
    }
  }, [])

  if (ended) {
    return (
      <main className="phone-page">
        <h1>Camera phụ</h1>
        {ended === 4409 ? (
          <p>Bài thi đã kết thúc. Camera điện thoại đã dừng, bạn có thể đóng trang này.</p>
        ) : ended === 4410 ? (
          <>
            <p>Camera phụ đã được chuyển sang thiết bị khác (webcam USB hoặc điện thoại khác). Trang này đã ngừng gửi hình.</p>
            <button onClick={() => window.location.reload()}>Dùng lại điện thoại này làm camera phụ</button>
          </>
        ) : ended === 4401 ? (
          <div className="error">Mã kết nối camera không đúng hoặc đã hết hạn. Hãy quét lại mã QR đang hiển thị trên máy tính.</div>
        ) : (
          <div className="error">Liên kết camera không hợp lệ cho lượt thi này. Hãy quét lại mã QR trên máy tính.</div>
        )}
        <p className="muted">Lượt thi #{attemptId}</p>
      </main>
    )
  }

  return (
    <main className="phone-page">
      <div className="row">
        <h1>Camera phụ</h1>
        <span className="spacer" />
        <span className="muted">Lượt thi #{attemptId}</span>
      </div>
      <div role="alert">
        {hiddenNote && (
          <div className="phone-warn">{hiddenNote}<button className="ghost small" onClick={() => setHiddenNote('')}>Đã hiểu</button></div>
        )}
      </div>
      <video ref={videoRef} aria-label="Hình từ camera điện thoại" muted playsInline autoPlay />
      <div className="row" style={{ gap: 8, flexWrap: 'nowrap' }} aria-live="polite">
        <span className={'dot ' + (stats?.connected ? 'on' : 'wait')} aria-hidden="true" />
        {!stats?.connected ? 'Đang kết nối…' : stats.net === 'weak' ? 'Đang gửi hình, mạng yếu: hãy lại gần bộ phát Wi-Fi hoặc chuyển sang 4G' : 'Đang gửi hình'}
      </div>
      <p>{SIDE_PLACEMENT}</p>
      <div>
        <button className="ghost" onClick={() => setFacing(facing === 'environment' ? 'user' : 'environment')}>Đổi camera</button>
      </div>
      <div role="alert">{(err || stats?.lastError) && <div className="error">{err || stats?.lastError}</div>}</div>
      <p className="muted">
        Giữ trang này luôn mở trên màn hình, cắm sạc điện thoại và không chuyển sang ứng dụng khác trong suốt buổi thi.
        {wakeOk === false && ' Trình duyệt này không tự giữ màn hình sáng được: hãy tắt “Tự động khoá” trong cài đặt màn hình của điện thoại.'}
      </p>
    </main>
  )
}
