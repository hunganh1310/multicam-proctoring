// Trang dành cho điện thoại (camera phụ) – mở bằng cách quét mã QR, xác thực bằng phone token.
import { useEffect, useRef, useState } from 'react'
import { useParams, useSearchParams } from 'react-router-dom'
import { wsUrl } from '../../lib/api'
import { CameraStreamer, openCamera, StreamerStats } from '../../lib/streamer'

export default function PhoneCam() {
  const { attemptId } = useParams()
  const [qs] = useSearchParams()
  const t = qs.get('t') ?? ''
  const videoRef = useRef<HTMLVideoElement>(null)
  const boxRef = useRef<HTMLDivElement>(null)
  const streamerRef = useRef<CameraStreamer>()
  const [facing, setFacing] = useState<'environment' | 'user'>('environment')
  const [stats, setStats] = useState<StreamerStats>()
  const [err, setErr] = useState('')
  const [desk, setDesk] = useState(0.62)
  const [saved, setSaved] = useState('')

  useEffect(() => {
    let stream: MediaStream | undefined
    let wake: any
    openCamera(facing).then((s) => {
      stream = s
      if (videoRef.current) { videoRef.current.srcObject = s; void videoRef.current.play() }
      const st = new CameraStreamer(s, {
        url: wsUrl(`/ws/cam/${attemptId}/side?token=${encodeURIComponent(t)}`),
        fps: 8, width: 640, quality: 0.65, onStats: setStats,
      })
      st.start()
      streamerRef.current = st
    }).catch((e) => setErr('Không mở được camera: ' + e.message + '. Hãy mở trang bằng HTTPS và cho phép quyền camera.'))
    // Giữ màn hình không tắt trong khi thi (nếu trình duyệt hỗ trợ)
    ;(navigator as any).wakeLock?.request('screen').then((w: any) => { wake = w }).catch(() => undefined)
    fetch(`/api/phone/${attemptId}/info?t=${encodeURIComponent(t)}`).then((r) => r.ok ? r.json() : null).then((j) => j && setDesk(j.desk_line))
    return () => {
      streamerRef.current?.stop()
      stream?.getTracks().forEach((tr) => tr.stop())
      wake?.release?.()
    }
  }, [attemptId, t, facing])

  function pickLine(e: React.PointerEvent) {
    const r = boxRef.current!.getBoundingClientRect()
    setDesk(Math.min(0.95, Math.max(0.1, (e.clientY - r.top) / r.height)))
    setSaved('')
  }

  async function saveDesk() {
    const r = await fetch(`/api/phone/${attemptId}/desk-line?t=${encodeURIComponent(t)}`, {
      method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ desk_line: desk }),
    })
    setSaved(r.ok ? 'Đã lưu mép bàn' : 'Lưu thất bại')
  }

  return (
    <div className="phone-page">
      <b>Camera phụ – lượt thi #{attemptId}</b>
      <div ref={boxRef} style={{ position: 'relative' }} onPointerDown={pickLine}>
        <video ref={videoRef} muted playsInline />
        <div className="desk-line" style={{ top: `${desk * 100}%` }} />
      </div>
      <div style={{ fontSize: 13 }}>
        {stats?.connected ? '🟢 Đang gửi hình' : '🟡 Đang kết nối…'} · {stats?.fps ?? 0} fps · lệch đồng hồ {stats?.offsetMs ?? 0} ms
      </div>
      <div style={{ fontSize: 13, opacity: 0.8 }}>
        Chạm vào ảnh để đặt <b style={{ color: '#ffd400' }}>đường mép bàn</b> (tay xuống dưới đường này bị coi là dưới gầm bàn).
      </div>
      <div style={{ display: 'flex', gap: 8 }}>
        <button onClick={saveDesk}>Lưu mép bàn</button>
        <button className="ghost" onClick={() => setFacing(facing === 'environment' ? 'user' : 'environment')}>Đổi camera</button>
      </div>
      {saved && <div style={{ fontSize: 13 }}>{saved}</div>}
      {(err || stats?.lastError) && <div className="error">{err || stats?.lastError}</div>}
      <div style={{ fontSize: 12, opacity: 0.6 }}>Giữ màn hình điện thoại luôn bật và không chuyển sang ứng dụng khác trong suốt buổi thi.</div>
    </div>
  )
}
