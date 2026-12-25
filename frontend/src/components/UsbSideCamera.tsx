// Camera phụ là webcam USB cắm vào máy tính: chọn thiết bị, xem hình.
import { useEffect, useState } from 'react'
import { listCameras, SIDE_PLACEMENT } from '../lib/cameraPrefs'
import { candidateSession, SideState } from '../lib/candidateSession'
import { VideoView } from './VideoView'

export function useSideCamera(): SideState {
  const [s, setS] = useState<SideState>(candidateSession.sideState)
  useEffect(() => {
    setS(candidateSession.sideState)
    return candidateSession.onSideState(setS)
  }, [])
  return s
}

export default function UsbSideCamera({ attemptId, mainId }: { attemptId: number; mainId?: string }) {
  const side = useSideCamera()
  const [devices, setDevices] = useState<MediaDeviceInfo[]>([])

  // Danh sách webcam, cập nhật khi cắm/rút. Không cho chọn trùng webcam chính diện.
  useEffect(() => {
    let off = false
    const load = () => listCameras().then((d) => { if (!off) setDevices(d) }).catch(() => undefined)
    void load()
    navigator.mediaDevices.addEventListener('devicechange', load)
    return () => { off = true; navigator.mediaDevices.removeEventListener('devicechange', load) }
  }, [mainId, side.stream])
  const options = devices.filter((d) => d.deviceId && d.deviceId !== mainId)

  const selected = side.deviceId ?? ''
  return (
    <div>
      <p className="muted">Cắm webcam thứ hai vào cổng USB của máy tính. {SIDE_PLACEMENT} Không rút dây trong suốt buổi thi.</p>
      <div className="row">
        <select aria-label="Webcam USB làm camera phụ" value={options.some((d) => d.deviceId === selected) ? selected : ''} disabled={!mainId}
          onChange={(e) => { if (e.target.value) void candidateSession.ensureSide(attemptId, e.target.value) }} style={{ maxWidth: 300 }}>
          <option value="">{options.length ? '– Chọn webcam USB –' : 'Chưa thấy webcam thứ hai'}</option>
          {options.map((d) => <option key={d.deviceId} value={d.deviceId}>{d.label || d.deviceId.slice(0, 8)}</option>)}
        </select>
        {side.stats?.connected ? <span className="badge ok">Đang gửi hình</span> : side.stream && <span className="badge">Đang kết nối…</span>}
      </div>
      {side.stream && (
        <div style={{ marginTop: 8 }}>
          <VideoView stream={side.stream} label="Camera phụ" />
          {side.stats && <p className="muted">{side.stats.fps} fps · chất lượng {side.stats.tier} · {side.stats.kbps} kbps</p>}
        </div>
      )}
      {(side.error || side.stats?.lastError) && <p className="error">{side.error || side.stats?.lastError}</p>}
      {side.error && side.deviceId && <button className="ghost" onClick={() => void candidateSession.ensureSide(attemptId, side.deviceId)}>Thử mở lại</button>}
    </div>
  )
}
