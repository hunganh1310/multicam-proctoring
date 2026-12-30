import { useEffect, useRef, useState } from 'react'
import { useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { api, ApiError, uploadBlob } from '../../lib/api'
import { listCameras, loadCameraPrefs, saveCameraPrefs, SIDE_PLACEMENT, SideSource, streamDeviceId } from '../../lib/cameraPrefs'
import { candidateSession } from '../../lib/candidateSession'
import { snapshot, StreamerStats } from '../../lib/streamer'
import PhoneQr from '../../components/PhoneQr'
import UsbSideCamera from '../../components/UsbSideCamera'
import { NetBadge } from '../../components/NetBadge'
import { VideoView } from '../../components/VideoView'
import { Notice } from '../../components/Notice'
import Consent from './Consent'
import Terminated from './Terminated'
import AudioCheck, { AudioProfileInfo, useMic } from './AudioCheck'

interface Info {
  attempt_id: number; exam_title: string; duration_min: number; require_side_camera: boolean; status: string
  verified: boolean; verify_score: number | null; phone_url: string; cameras: { main: boolean; side: boolean }
  consent_at: string | null; capture_hz?: number; seb_enforce?: boolean
  audio_profile?: AudioProfileInfo
  paused?: boolean; terminated?: boolean; terminate_reason?: string | null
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

  // Đang làm bài mà vào lại: sang phòng thi khi đủ camera, hoặc ngay khi bài đang tạm dừng (lớp phủ ở đó hướng dẫn nối lại thiết bị)
  useEffect(() => {
    if (info?.status !== 'in_progress') return
    if (info.paused || (qs.get('resume') && info.cameras.main && (!info.require_side_camera || info.cameras.side))) {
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
      } else if (e.code === 'TERMINATED') void refresh()
      else if (e.code !== 'SEB_REQUIRED') setErr(e.message)
    } finally { setBusy(false) }
  }

  if (!info) return <p className="muted">{err || 'Đang tải…'}</p>
  if (info.terminated) return <Terminated reason={info.terminate_reason} />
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
  const missing = [
    !info.cameras.main && 'webcam', !info.verified && 'xác thực khuôn mặt', !sideOk && 'camera phụ',
    !micOk ? 'micro' : !calibrated && 'hiệu chỉnh âm thanh',
  ].filter(Boolean)
  const steps: [string, boolean][] = [
    ['Webcam', info.cameras.main], ['Xác thực khuôn mặt', info.verified],
    ['Camera phụ' + (info.require_side_camera ? '' : ' (tùy chọn)'), info.cameras.side], ['Micro', micOk && calibrated],
  ]

  return (
    <div>
      <p className="muted" style={{ margin: 0 }}>{info.exam_title}</p>
      <h1>Kiểm tra trước giờ thi</h1>
      <ol className="steps">
        {steps.map(([name, done], i) => (
          <li key={i} className={done ? 'done' : undefined}>
            <span className="mark" aria-hidden="true">{done ? '✓' : i + 1}</span>{name}{done && <span className="sr-only"> (đã xong)</span>}
          </li>
        ))}
      </ol>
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
            {stats && (stats.connected
              ? <NetBadge net={stats.net} title={`${stats.fps} fps · ${stats.tier} · ${stats.kbps} kbps · RTT ${stats.rttMs} ms`} />
              : <span className="muted">Đang kết nối…</span>)}
          </div>
          <div className="row" style={{ marginTop: 12 }}>
            <button className={info.verified ? 'ghost' : undefined} onClick={verify} disabled={busy || !stream}>{info.verified ? 'Xác thực lại' : 'Chụp và xác thực khuôn mặt'}</button>
            {info.verified && <span className="badge ok">Đã xác thực</span>}
          </div>
          <p className="muted" style={{ marginTop: 10 }}>Ngồi chính diện, đủ sáng, không đeo khẩu trang/kính râm.</p>
          <Notice ok={msg} />
        </div>
        <div className="panel">
          <h2>Camera phụ</h2>
          <div className="row" role="radiogroup" aria-label="Loại camera phụ" style={{ gap: 4, marginBottom: 8 }}>
            <label className="option"><input type="radio" name="side-source" checked={source === 'phone'} onChange={() => changeSource('phone')} /> Điện thoại (quét QR)</label>
            <label className="option"><input type="radio" name="side-source" checked={source === 'usb'} onChange={() => changeSource('usb')} /> Webcam USB cắm vào máy tính</label>
          </div>
          {source === 'usb' ? <UsbSideCamera attemptId={attemptId} mainId={streamDeviceId(stream)} /> : (<>
          <p className="muted">Mở camera điện thoại, quét mã QR (điện thoại cần kết nối Internet: Wi-Fi hoặc 4G). {SIDE_PLACEMENT} Cắm sạc, không tắt màn hình và giữ trang camera luôn mở.</p>
          <PhoneQr url={info.phone_url}>
            <p>Trạng thái: {info.cameras.side ? <span className="badge ok">Đã kết nối</span> : <span className="badge">Chưa kết nối</span>}</p>
          </PhoneQr>
          </>)}
        </div>
      </div>
      <AudioCheck attemptId={attemptId} profile={audioProfile} onSaved={setProfile} />
      <Notice error={err} />
      <div className="panel row">
        <div style={{ flex: '1 1 320px' }}>
          Thời gian làm bài: <b>{info.duration_min} phút</b>. Khi bắt đầu, bài thi chuyển sang chế độ toàn màn hình; rời tab sẽ bị ghi nhận.
          <div className="muted" aria-live="polite">{missing.length ? `Còn thiếu: ${missing.join(', ')}.` : 'Mọi thứ đã sẵn sàng.'}</div>
        </div>
        <button onClick={start} disabled={missing.length > 0 || busy}>{info?.status === 'in_progress' ? 'Quay lại bài thi' : 'Bắt đầu làm bài'}</button>
      </div>
    </div>
  )
}
