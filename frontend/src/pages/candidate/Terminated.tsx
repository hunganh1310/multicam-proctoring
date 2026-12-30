// Bài thi bị giám thị dừng hẳn: chỉ báo tình trạng và lý do (nếu có), không hiện điểm.
import { useEffect } from 'react'
import { useNavigate } from 'react-router-dom'
import { candidateSession } from '../../lib/candidateSession'

export default function Terminated({ reason }: { reason?: string | null }) {
  const nav = useNavigate()
  useEffect(() => {
    candidateSession.stop()
    if (document.fullscreenElement) void document.exitFullscreen().catch(() => undefined)
  }, [])
  return (
    <div className="panel narrow">
      <h1>Bài thi đã bị giám thị dừng</h1>
      {reason && <p>Lý do: <b>{reason}</b></p>}
      <p>Bạn không thể làm tiếp bài thi này. Camera và micro đã được tắt. Nếu có thắc mắc, hãy liên hệ giám thị hoặc đơn vị tổ chức thi.</p>
      <button onClick={() => nav('/candidate')}>Về trang chủ</button>
    </div>
  )
}
