import QRCode from 'qrcode'
import { useEffect, useRef, useState } from 'react'
import { useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { api, ApiError, uploadBlob } from '../../lib/api'
import { listCameras, loadCameraPrefs, saveCameraPrefs, SideSource, streamDeviceId } from '../../lib/cameraPrefs'
import { candidateSession } from '../../lib/candidateSession'
import { snapshot, StreamerStats } from '../../lib/streamer'
import UsbSideCamera from '../../components/UsbSideCamera'
import { VideoView } from '../../components/VideoView'
import Consent from './Consent'
import AudioCheck, { AudioProfileInfo, useMic } from './AudioCheck'

interface Info {
  attempt_id: number; exam_title: string; duration_min: number; require_side_camera: boolean; status: string
  verified: boolean; verify_score: number | null; desk_line: number; phone_url: string; cameras: { main: boolean; side: boolean }
  consent_at: string | null; capture_hz?: number; seb_enforce?: boolean
  audio_profile?: AudioProfileInfo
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
  const [source, setSource] = useState<SideSource>(() => loadCameraPrefs(attemptId).source ?? 'phone')
  const [qr, setQr] = useState('')
  const [msg, setMsg] = useState('')
  const [err, setErr] = useState('')
  const [stats, setStats] = useState<StreamerStats>()
  const [busy, setBusy] = useState(false)
  // Đồng ý vừa gửi xong: giữ lại để phản hồi /info cũ (gửi trước lúc đồng ý) không kéo về màn hình đồng ý
  const localConsent = useRef<string | null>(null)

  const refresh = () => api<Info>(`/api/attempts/${attemptId}/info`).then((x) => { setInfo({ ...x, consent_at: x.consent_at ?? localConsent.current }); setErr((m) => (m.startsWith('Mất kết nối') ? '' : m)) })
    .catch((e: ApiError) => { if (e.code !== 'SEB_REQUIRED') setErr(e.status === 0 ? 'Mất kết nối máy chủ, đang thử lại…' : e.message) })
  const consented = !!info?.consent_at
  const { state: mic } = useMic()
  // Hồ sơ âm thanh vừa lưu (giữ lại cho tới khi /info phản ánh)
  const [profile, setProfile] = useState<AudioProfileInfo>()

  useEffect(() => {
    refresh()
    const t = window.setInterval(refresh, 2000)
    return () => window.clearInterval(t)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [attemptId])

  // Chỉ bật webcam sau khi thí sinh đã đồng ý ghi hình
  useEffect(() => {
    if (!consented) return
    let cancelled = false
    candidateSession.ensure(attemptId, deviceId).then(async (s) => {
      if (cancelled) return
      setStream(s)
      if (loadCameraPrefs(attemptId).source === 'usb') void candidateSession.ensureSide(attemptId)
      const cams = await listCameras()
      if (!cancelled) setDevices(cams)
    }).catch((e) => { if (!cancelled) setErr('Không mở được webcam: ' + e.message) })
    const off = candidateSession.onStats(setStats)
    return () => { cancelled = true; off() }
  }, [attemptId, deviceId, consented])

  useEffect(() => {
    if (info?.phone_url) QRCode.toDataURL(info.phone_url, { width: 220, margin: 1 }).then(setQr)
  }, [info?.phone_url])

  useEffect(() => {
    if (qs.get('resume') && info?.status === 'in_progress' && info.cameras.main && (!info.require_side_camera || info.cameras.side)) {
      nav(`/candidate/attempt/${attemptId}/exam`)
    }
  }, [info, qs, nav, attemptId])

  // Cắm/rút webcam: cập nhật danh sách chọn
  useEffect(() => {
    const load = () => { if (candidateSession.stream) void listCameras().then(setDevices).catch(() => undefined) }
    navigator.mediaDevices?.addEventListener('devicechange', load)
    return () => navigator.mediaDevices?.removeEventListener('devicechange', load)
  }, [])

  function changeMain(id: string) {
    // Chọn đúng webcam đang làm camera phụ: nhả nó ra để dùng làm webcam chính, camera phụ chọn lại sau
    if (id === candidateSession.sideState.deviceId) {
      candidateSession.stopSide()
      saveCameraPrefs(attemptId, { sideId: undefined })
    }
    setDeviceId(id)
  }

  function changeSource(s: SideSource) {
    setSource(s)
    saveCameraPrefs(attemptId, { source: s })
    if (s === 'phone') candidateSession.stopSide()
    else void candidateSession.ensureSide(attemptId)
  }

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
    } catch (e: any) {
      if (e.code === 'CONSENT_REQUIRED') {
        // Server chưa ghi nhận đồng ý: quay lại màn hình đồng ý (tắt camera cho tới khi đồng ý lại)
        localConsent.current = null
        candidateSession.stop()
        setStream(undefined)
        setInfo((i) => (i ? { ...i, consent_at: null } : i))
      } else if (e.code !== 'SEB_REQUIRED') setErr(e.message)
    } finally { setBusy(false) }
  }

  if (!info) return <p className="muted">{err || 'Đang tải…'}</p>
  if (!consented) {
    return (
      <Consent attemptId={attemptId} examTitle={info.exam_title} requireSide={info.require_side_camera}
        onDone={(at) => { localConsent.current = at; setErr(''); setInfo((i) => (i ? { ...i, consent_at: at } : i)) }}
        onCancel={() => nav('/candidate')} />
    )
  }

  const sideOk = info?.cameras.side || info?.require_side_camera === false
  const micOk = !!mic?.active && !mic.muted && !mic.error
  const audioProfile = profile ?? info?.audio_profile
  const calibrated = !!audioProfile?.calibrated
  const ready = info?.verified && info?.cameras.main && sideOk && micOk && calibrated

  return (
    <div>
      <h1>{info?.exam_title} – Kiểm tra trước giờ thi</h1>
      <div className="steps">
        <span className="step done">Đồng ý ghi hình, thu âm</span>
        <span className={'step ' + (info?.cameras.main ? 'done' : '')}>1. Webcam</span>
        <span className={'step ' + (info?.verified ? 'done' : '')}>2. Xác thực khuôn mặt</span>
        <span className={'step ' + (info?.cameras.side ? 'done' : '')}>3. Camera phụ{info?.require_side_camera === false ? ' (tùy chọn)' : ''}</span>
        <span className={'step ' + (micOk && calibrated ? 'done' : '')}>4. Micro</span>
      </div>
      <div className="grid grid-2">
        <div className="panel">
          <h2>Webcam chính diện</h2>
          <VideoView stream={stream} label="Webcam" mirror />
          <div className="row" style={{ marginTop: 8 }}>
            {devices.length > 1 && (
              <select aria-label="Webcam chính diện" value={streamDeviceId(stream)} onChange={(e) => changeMain(e.target.value)} style={{ maxWidth: 260 }}>
                {devices.map((d) => <option key={d.deviceId} value={d.deviceId}>{d.label || d.deviceId.slice(0, 8)}</option>)}
              </select>
            )}
            <span className="muted">{stats ? `${stats.connected ? 'Đã kết nối' : 'Đang kết nối…'} · ${stats.fps} fps · chất lượng ${stats.tier} · ${stats.kbps} kbps · lệch đồng hồ ${stats.offsetMs} ms · RTT ${stats.rttMs} ms` : ''}</span>
          </div>
          <div className="row" style={{ marginTop: 12 }}>
            <button onClick={verify} disabled={busy || !stream}>Chụp & xác thực khuôn mặt</button>
            {info?.verified && <span className="badge ok">Đã xác thực</span>}
          </div>
          <p className="muted">Ngồi chính diện, đủ sáng, không đeo khẩu trang/kính râm.</p>
          {msg && <p className="success">{msg}</p>}
        </div>
        <div className="panel">
          <h2>Camera phụ</h2>
          <div className="row" role="radiogroup" aria-label="Loại camera phụ">
            <label className="option"><input type="radio" name="side-source" checked={source === 'phone'} onChange={() => changeSource('phone')} /> Điện thoại (quét QR)</label>
            <label className="option"><input type="radio" name="side-source" checked={source === 'usb'} onChange={() => changeSource('usb')} /> Webcam USB cắm vào máy tính</label>
          </div>
          {source === 'usb' ? <UsbSideCamera attemptId={attemptId} mainId={streamDeviceId(stream)} deskLine={info.desk_line} /> : (<>
          <p className="muted">Mở camera điện thoại, quét mã QR (điện thoại cần kết nối Internet: Wi-Fi hoặc 4G). Đặt điện thoại ở bên hông/phía sau, thấy được mặt bàn, hai tay và màn hình; cắm sạc và giữ trang camera luôn mở trên màn hình.</p>
          <div className="row">
            {qr && <img src={qr} alt="QR" width={220} height={220} style={{ background: '#fff', borderRadius: 8 }} />}
            <div>
              <p>Trạng thái: {info?.cameras.side ? <span className="badge ok">Đã kết nối</span> : <span className="badge">Chưa kết nối</span>}</p>
              <p className="muted" style={{ wordBreak: 'break-all' }}>{info?.phone_url}</p>
              {isIpHost(info?.phone_url) && <p className="muted">Lần đầu mở, trình duyệt điện thoại sẽ cảnh báo chứng chỉ tự ký – chọn "Nâng cao → Tiếp tục".</p>}
            </div>
          </div>
          </>)}
        </div>
      </div>
      <AudioCheck attemptId={attemptId} profile={audioProfile} onSaved={setProfile} />
      {err && <p className="error">{err}</p>}
      <div className="panel row">
        <span>Thời gian làm bài: <b>{info?.duration_min} phút</b>. Khi bắt đầu, bài thi chuyển sang chế độ toàn màn hình; rời tab sẽ bị ghi nhận.
          {!micOk && <> <b>Cần micro hoạt động để bắt đầu.</b></>}{micOk && !calibrated && <> <b>Hãy hiệu chỉnh âm thanh trước.</b></>}</span>
        <span className="spacer" />
        <button onClick={start} disabled={!ready || busy}>{info?.status === 'in_progress' ? 'Quay lại bài thi' : 'Bắt đầu làm bài'}</button>
      </div>
    </div>
  )
}

/** Link điện thoại trỏ thẳng tới IP (demo LAN, chứng chỉ tự ký) */
function isIpHost(url?: string) {
  if (!url) return false
  try { return /^\d{1,3}(\.\d{1,3}){3}$/.test(new URL(url).hostname) } catch { return false }
}
