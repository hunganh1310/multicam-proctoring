// Camera phụ là webcam USB cắm vào máy tính: chọn thiết bị, xem hình, đặt đường mép bàn.
import { useEffect, useRef, useState } from 'react'
import { api } from '../lib/api'
import { listCameras } from '../lib/cameraPrefs'
import { candidateSession, SideState } from '../lib/candidateSession'

export function useSideCamera(): SideState {
  const [s, setS] = useState<SideState>(candidateSession.sideState)
  useEffect(() => {
    setS(candidateSession.sideState)
    return candidateSession.onSideState(setS)
  }, [])
  return s
}

export default function UsbSideCamera({ attemptId, mainId, deskLine }: { attemptId: number; mainId?: string; deskLine: number }) {
  const side = useSideCamera()
  const [devices, setDevices] = useState<MediaDeviceInfo[]>([])
  const [desk, setDesk] = useState(deskLine)
  const [saved, setSaved] = useState('')
  const videoRef = useRef<HTMLVideoElement>(null)
  const boxRef = useRef<HTMLDivElement>(null)

  // Danh sách webcam, cập nhật khi cắm/rút. Không cho chọn trùng webcam chính diện.
  useEffect(() => {
    let off = false
    const load = () => listCameras().then((d) => { if (!off) setDevices(d) }).catch(() => undefined)
    void load()
    navigator.mediaDevices.addEventListener('devicechange', load)
    return () => { off = true; navigator.mediaDevices.removeEventListener('devicechange', load) }
  }, [mainId, side.stream])
  const options = devices.filter((d) => d.deviceId && d.deviceId !== mainId)

  useEffect(() => {
    const v = videoRef.current
    if (v && side.stream) { v.srcObject = side.stream; void v.play().catch(() => undefined) }
  }, [side.stream])

  function pickLine(e: React.PointerEvent) {
    const r = boxRef.current!.getBoundingClientRect()
    setDesk(Math.min(0.95, Math.max(0.1, (e.clientY - r.top) / r.height)))
    setSaved('')
  }

  async function saveDesk() {
    try {
      await api(`/api/attempts/${attemptId}/desk-line`, { method: 'PUT', json: { desk_line: desk } })
      setSaved('Đã lưu mép bàn')
    } catch (e: any) { setSaved('Lưu thất bại: ' + e.message) }
  }

  const selected = side.deviceId ?? ''
  return (
    <div>
      <p className="muted">Cắm webcam thứ hai vào cổng USB của máy tính. Đặt webcam ở bên hông/phía sau, thấy được mặt bàn, hai tay và màn hình; không rút dây trong suốt buổi thi.</p>
      <div className="row">
        <select aria-label="Webcam USB làm camera phụ" value={options.some((d) => d.deviceId === selected) ? selected : ''} disabled={!mainId}
          onChange={(e) => { if (e.target.value) void candidateSession.ensureSide(attemptId, e.target.value) }} style={{ maxWidth: 300 }}>
          <option value="">{options.length ? '– Chọn webcam USB –' : 'Chưa thấy webcam thứ hai'}</option>
          {options.map((d) => <option key={d.deviceId} value={d.deviceId}>{d.label || d.deviceId.slice(0, 8)}</option>)}
        </select>
        {side.stats?.connected ? <span className="badge ok">Đang gửi hình</span> : side.stream && <span className="badge">Đang kết nối…</span>}
      </div>
      {side.stream && (
        <>
          <div ref={boxRef} style={{ position: 'relative', marginTop: 8, cursor: 'crosshair' }} onPointerDown={pickLine}>
            <video ref={videoRef} muted playsInline style={{ width: '100%', display: 'block', borderRadius: 8, background: '#000' }} />
            <div className="desk-line" style={{ top: `${desk * 100}%` }} />
          </div>
          <p className="muted">Bấm vào ảnh để đặt <b>đường mép bàn</b> (tay xuống dưới đường này bị coi là dưới gầm bàn).</p>
          <div className="row">
            <button onClick={saveDesk}>Lưu mép bàn</button>
            {saved && <span className="muted">{saved}</span>}
          </div>
          {side.stats && <p className="muted">{side.stats.fps} fps · chất lượng {side.stats.tier} · {side.stats.kbps} kbps</p>}
        </>
      )}
      {(side.error || side.stats?.lastError) && <p className="error">{side.error || side.stats?.lastError}</p>}
      {side.error && side.deviceId && <button className="ghost" onClick={() => void candidateSession.ensureSide(attemptId, side.deviceId)}>Thử mở lại</button>}
    </div>
  )
}
