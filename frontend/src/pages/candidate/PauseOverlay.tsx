// Lớp phủ che đề khi bài thi tạm dừng hoặc mất hẳn mạng: lý do, việc cần làm, mở lại thiết bị ngay tại chỗ.
import { useEffect, useRef } from 'react'
import { loadCameraPrefs, SIDE_PLACEMENT } from '../../lib/cameraPrefs'
import { candidateSession } from '../../lib/candidateSession'
import { Devices, pausedDevices } from '../../lib/pause'
import type { MicState } from '../../lib/mic'
import PhoneQr from '../../components/PhoneQr'
import { useSideCamera } from '../../components/UsbSideCamera'

export interface PauseInfo { reasons: string[]; manual: boolean; count: number; message?: string }

const TITLES: Record<string, string> = {
  PROCTOR: 'Giám thị đã tạm dừng bài thi',
  CAMERA_MAIN_LOST: 'Bài thi tạm dừng: mất hình webcam',
  CAMERA_SIDE_LOST: 'Bài thi tạm dừng: mất hình camera phụ',
  MIC_LOST: 'Bài thi tạm dừng: mất tiếng micro',
  LOUD_NOISE: 'Bài thi tạm dừng: tiếng ồn lớn',
}
/** Dùng khi chưa có `message` của server (trạng thái lấy từ `info`). */
const GUIDES: Record<string, string> = {
  PROCTOR: 'Hãy ngồi tại chỗ, giữ nguyên camera và micro.',
  CAMERA_MAIN_LOST: 'Hãy kiểm tra webcam và kết nối mạng.',
  CAMERA_SIDE_LOST: 'Hãy kiểm tra camera phụ, mở lại trang camera nếu cần.',
  MIC_LOST: 'Hãy kiểm tra micro và quyền dùng micro.',
  LOUD_NOISE: 'Hãy giữ yên lặng.',
}

interface Props {
  attemptId: number
  /** null = chưa biết có bị dừng hay không, chỉ mất mạng */
  paused: PauseInfo | null
  offline: boolean
  devices?: Devices
  phoneUrl?: string
  mic?: MicState
  webcam: { open: boolean; error: string; reopen: () => void }
}

export default function PauseOverlay({ attemptId, paused, offline, devices, phoneUrl, mic, webcam }: Props) {
  const side = useSideCamera()
  const box = useRef<HTMLDivElement>(null)
  useEffect(() => box.current?.focus(), []) // phần còn lại của trang đang `inert`
  const rows = paused ? pausedDevices(paused.reasons, devices) : []
  const ready = !offline && rows.length > 0 && rows.every((r) => r.ok)

  function fix(key: string) {
    if (key === 'main') {
      return webcam.open ? <p className="muted">Webcam vẫn đang mở, đang nối lại với máy chủ…</p> : (
        <>
          {webcam.error && <p className="error">{webcam.error}</p>}
          <button className="small ghost" onClick={webcam.reopen}>Thử mở lại webcam</button>
        </>
      )
    }
    if (key === 'mic') {
      if (!webcam.open) return <p className="muted">Micro sẽ được nối lại cùng webcam.</p>
      if (mic?.active) return <p className="muted">{mic.muted ? 'Micro đang bị tắt tiếng, hãy bật lại.' : 'Micro vẫn đang mở, đang nối lại với máy chủ…'}</p>
      return (
        <>
          {mic?.error && <p className="error">{mic.error}</p>}
          <button className="small ghost" onClick={() => void candidateSession.ensureMic()}>Thử mở lại micro</button>
        </>
      )
    }
    if (loadCameraPrefs(attemptId).source === 'usb') {
      return side.stream ? <p className="muted">Webcam USB vẫn đang mở, đang nối lại với máy chủ…</p> : (
        <>
          <p className={side.error ? 'error' : 'muted'}>{side.error ?? 'Hãy cắm lại webcam USB.'}</p>
          <button className="small ghost" onClick={() => void candidateSession.ensureSide(attemptId, side.deviceId)}>Thử mở lại webcam USB</button>
        </>
      )
    }
    return (
      <PhoneQr url={phoneUrl}>
        <p>Trên điện thoại, mở lại trang camera hoặc quét lại mã QR này. {SIDE_PLACEMENT} Cắm sạc và không tắt màn hình.</p>
      </PhoneQr>
    )
  }

  return (
    <div className="pause-overlay">
      <div ref={box} className="pause-box" tabIndex={-1} role="alertdialog" aria-modal="true" aria-labelledby="pause-title" aria-live="assertive">
        <h1 id="pause-title">{paused ? TITLES[paused.reasons[0]] ?? 'Bài thi tạm dừng' : 'Mất kết nối máy chủ'}</h1>
        {offline && (
          <p>
            <b>Mất kết nối máy chủ, đang thử lại…</b> Hãy kiểm tra mạng của máy tính. Các đáp án bạn đã chọn vẫn được giữ và sẽ tự gửi khi có mạng.
          </p>
        )}
        {paused && (
          <p>{paused.message || [...paused.reasons.map((r) => GUIDES[r] ?? ''),
            'Đồng hồ làm bài đang dừng,', paused.manual ? 'vui lòng chờ giám thị cho tiếp tục.' : 'bài thi sẽ tự tiếp tục sau khoảng 5 giây yên lặng.'].join(' ')}</p>
        )}
        {rows.map((r) => (
          <div key={r.key} className="pause-device">
            <div className="row">
              <b>{r.label}</b>
              <span className={'badge ' + (r.ok ? 'ok' : r.ok === false ? 'high' : '')}>{r.ok ? 'Đã có tín hiệu' : r.ok === false ? 'Mất tín hiệu' : 'Đang kiểm tra…'}</span>
            </div>
            {r.ok === false && fix(r.key)}
          </div>
        ))}
        {ready && paused?.manual && <p><b>Thiết bị đã hoạt động lại. Vui lòng chờ giám thị cho tiếp tục.</b></p>}
        {paused && <p className="muted">Lần tạm dừng thứ {paused.count}. Bạn không bị mất thời gian làm bài, các đáp án đã chọn vẫn được giữ.</p>}
      </div>
    </div>
  )
}
