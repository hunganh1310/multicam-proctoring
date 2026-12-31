// Hình trực tiếp của một camera cho giám thị. Khung mới gán thẳng vào thẻ <img>, không vẽ lại trang.
import { useEffect, useRef, useState } from 'react'
import { LiveCam, LiveFrames } from '../lib/proctorSocket'
import { NetState } from './NetBadge'

export function LiveImage({ frames, attemptId, cam, label, net }: { frames: LiveFrames; attemptId: number; cam: LiveCam; label: string; net?: NetState }) {
  const ref = useRef<HTMLImageElement>(null)
  const [has, setHas] = useState(false)
  useEffect(() => {
    setHas(false)
    return frames.subscribe(attemptId, cam, (url) => {
      if (ref.current) ref.current.src = url
      setHas(true)
    })
  }, [frames, attemptId, cam])
  const lost = net === 'lost'
  return (
    <div className="video-box">
      <img ref={ref} alt={label} style={{ visibility: has ? undefined : 'hidden', opacity: lost ? 0.35 : undefined }} />
      {(!has || lost) && <div className="overlay">{lost ? 'Mất tín hiệu' : 'Chưa có hình'}</div>}
      <span className="tag">{label}</span>
    </div>
  )
}
