import QRCode from 'qrcode'
import { useEffect, useState } from 'react'
import { useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { api, uploadBlob } from '../../lib/api'
import { candidateSession } from '../../lib/candidateSession'
import { snapshot, StreamerStats } from '../../lib/streamer'
import { VideoView } from '../../components/VideoView'

interface Info {
  attempt_id: number; exam_title: string; duration_min: number; require_side_camera: boolean; status: string
  verified: boolean; verify_score: number | null; desk_line: number; phone_url: string; cameras: { main: boolean; side: boolean }
}

export default function PreCheck() {
  const { id } = useParams()
  const attemptId = Number(id)
  const [qs] = useSearchParams()
  const nav = useNavigate()
  const [info, setInfo] = useState<Info>()
  const [stream, setStream] = useState<MediaStream>()
  const [devices, setDevices] = useState<MediaDeviceInfo[]>([])
  const [deviceId, setDeviceId] = useState<string>()
  const [qr, setQr] = useState('')
  const [msg, setMsg] = useState('')
  const [err, setErr] = useState('')
  const [stats, setStats] = useState<StreamerStats>()
  const [busy, setBusy] = useState(false)

  const refresh = () => api<Info>(`/api/attempts/${attemptId}/info`).then(setInfo).catch((e) => setErr(e.message))

  useEffect(() => {
    refresh()
    const t = window.setInterval(refresh, 2000)
    return () => window.clearInterval(t)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [attemptId])

  useEffect(() => {
    candidateSession.ensure(attemptId, deviceId).then(async (s) => {
      setStream(s)
      const all = await navigator.mediaDevices.enumerateDevices()
      setDevices(all.filter((d) => d.kind === 'videoinput'))
    }).catch((e) => setErr('Không mở được webcam: ' + e.message))
    return candidateSession.onStats(setStats)
  }, [attemptId, deviceId])

  useEffect(() => {
    if (info?.phone_url) QRCode.toDataURL(info.phone_url, { width: 220, margin: 1 }).then(setQr)
  }, [info?.phone_url])

  useEffect(() => {
    if (qs.get('resume') && info?.status === 'in_progress' && info.cameras.main && (!info.require_side_camera || info.cameras.side)) {
      nav(`/candidate/attempt/${attemptId}/exam`)
    }
  }, [info, qs, nav, attemptId])

  async function verify() {
    if (!stream) return
    setBusy(true); setMsg(''); setErr('')
    try {
      const r = await uploadBlob(`/api/attempts/${attemptId}/verify-face`, await snapshot(stream))
      if (r.ok) setMsg(r.message + (r.similarity != null ? ` (độ tương đồng ${r.similarity})` : ''))
      else setErr(r.message + (r.similarity != null ? ` (độ tương đồng ${r.similarity})` : ''))
      refresh()
    } catch (e: any) { setErr(e.message) } finally { setBusy(false) }
  }

  async function start() {
    setBusy(true); setErr('')
    try {
      await document.documentElement.requestFullscreen?.().catch(() => undefined)
      await api(`/api/attempts/${attemptId}/start`, { method: 'POST' })
      nav(`/candidate/attempt/${attemptId}/exam`)
    } catch (e: any) { setErr(e.message) } finally { setBusy(false) }
  }

  const sideOk = info?.cameras.side || info?.require_side_camera === false
  const ready = info?.verified && info?.cameras.main && sideOk

  return (
    <div>
      <h1>{info?.exam_title} – Kiểm tra trước giờ thi</h1>
      <div className="steps">
        <span className={'step ' + (info?.cameras.main ? 'done' : '')}>1. Webcam</span>
        <span className={'step ' + (info?.verified ? 'done' : '')}>2. Xác thực khuôn mặt</span>
        <span className={'step ' + (info?.cameras.side ? 'done' : '')}>3. Camera điện thoại{info?.require_side_camera === false ? ' (tùy chọn)' : ''}</span>
      </div>
      <div className="grid grid-2">
        <div className="panel">
          <h2>Webcam chính diện</h2>
          <VideoView stream={stream} label="Webcam" mirror />
          <div className="row" style={{ marginTop: 8 }}>
            {devices.length > 1 && (
              <select value={deviceId} onChange={(e) => setDeviceId(e.target.value)} style={{ maxWidth: 260 }}>
                {devices.map((d) => <option key={d.deviceId} value={d.deviceId}>{d.label || d.deviceId.slice(0, 8)}</option>)}
              </select>
            )}
            <span className="muted">{stats ? `${stats.connected ? 'Đã kết nối' : 'Đang kết nối…'} · ${stats.fps} fps · lệch đồng hồ ${stats.offsetMs} ms · RTT ${stats.rttMs} ms` : ''}</span>
          </div>
          <div className="row" style={{ marginTop: 12 }}>
            <button onClick={verify} disabled={busy || !stream}>Chụp & xác thực khuôn mặt</button>
            {info?.verified && <span className="badge ok">Đã xác thực</span>}
          </div>
          <p className="muted">Ngồi chính diện, đủ sáng, không đeo khẩu trang/kính râm.</p>
          {msg && <p className="success">{msg}</p>}
        </div>
        <div className="panel">
          <h2>Camera phụ (điện thoại)</h2>
          <p className="muted">Mở camera điện thoại, quét mã QR (điện thoại cùng mạng Wi-Fi với máy tính). Đặt điện thoại ở bên hông/phía sau, thấy được mặt bàn, hai tay và màn hình.</p>
          <div className="row">
            {qr && <img src={qr} alt="QR" width={220} height={220} style={{ background: '#fff', borderRadius: 8 }} />}
            <div>
              <p>Trạng thái: {info?.cameras.side ? <span className="badge ok">Đã kết nối</span> : <span className="badge">Chưa kết nối</span>}</p>
              <p className="muted" style={{ wordBreak: 'break-all' }}>{info?.phone_url}</p>
              <p className="muted">Lần đầu mở, trình duyệt điện thoại sẽ cảnh báo chứng chỉ tự ký – chọn "Nâng cao → Tiếp tục".</p>
            </div>
          </div>
        </div>
      </div>
      {err && <p className="error">{err}</p>}
      <div className="panel row">
        <span>Thời gian làm bài: <b>{info?.duration_min} phút</b>. Khi bắt đầu, bài thi chuyển sang chế độ toàn màn hình; rời tab sẽ bị ghi nhận.</span>
        <span className="spacer" />
        <button onClick={start} disabled={!ready || busy}>{info?.status === 'in_progress' ? 'Quay lại bài thi' : 'Bắt đầu làm bài'}</button>
      </div>
    </div>
  )
}
