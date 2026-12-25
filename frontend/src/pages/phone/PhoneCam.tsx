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
      <div className="phone-page">
        <b>Camera phụ – lượt thi #{attemptId}</b>
        {ended === 4409 ? (
          <div style={{ fontSize: 15 }}>Bài thi đã kết thúc. Camera điện thoại đã dừng, bạn có thể đóng trang này.</div>
        ) : ended === 4410 ? (
          <>
            <div style={{ fontSize: 15 }}>Camera phụ đã được chuyển sang thiết bị khác (webcam USB hoặc điện thoại khác). Trang này đã ngừng gửi hình.</div>
            <button onClick={() => window.location.reload()}>Dùng lại điện thoại này làm camera phụ</button>
          </>
        ) : ended === 4401 ? (
          <div className="error">Mã kết nối camera không đúng hoặc đã hết hạn. Hãy quét lại mã QR đang hiển thị trên máy tính.</div>
        ) : (
          <div className="error">Liên kết camera không hợp lệ cho lượt thi này. Hãy quét lại mã QR trên máy tính.</div>
        )}
      </div>
    )
  }

  return (
    <div className="phone-page">
      <b>Camera phụ – lượt thi #{attemptId}</b>
      {hiddenNote && (
        <div className="phone-warn" onClick={() => setHiddenNote('')}>{hiddenNote} <u>Đã hiểu</u></div>
      )}
      <video ref={videoRef} muted playsInline autoPlay />
      <div style={{ fontSize: 13 }}>
        <span className={'dot ' + (stats?.connected ? 'on' : 'wait')} />
        {stats?.connected ? 'Đang gửi hình' : 'Đang kết nối…'} · {stats?.fps ?? 0} fps · {stats?.tier ?? ''} · {stats?.kbps ?? 0} kbps · lệch đồng hồ {stats?.offsetMs ?? 0} ms
      </div>
      <div style={{ fontSize: 15 }}>{SIDE_PLACEMENT}</div>
      <div>
        <button className="ghost" onClick={() => setFacing(facing === 'environment' ? 'user' : 'environment')}>Đổi camera</button>
      </div>
      {(err || stats?.lastError) && <div className="error">{err || stats?.lastError}</div>}
      <div style={{ fontSize: 12, opacity: 0.7 }}>
        Giữ trang này luôn mở trên màn hình, cắm sạc điện thoại và không chuyển sang ứng dụng khác trong suốt buổi thi.
        {wakeOk === false && ' Trình duyệt này không tự giữ màn hình sáng được: hãy tắt "Tự động khoá" trong cài đặt màn hình của điện thoại.'}
      </div>
    </div>
  )
}
