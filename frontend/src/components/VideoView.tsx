import { useEffect, useRef } from 'react'

export function VideoView({ stream, label, mirror }: { stream?: MediaStream; label?: string; mirror?: boolean }) {
  const ref = useRef<HTMLVideoElement>(null)
  useEffect(() => {
    if (ref.current && stream) {
      ref.current.srcObject = stream
      void ref.current.play().catch(() => undefined)
    }
  }, [stream])
  return (
    <div className="video-box">
      {stream ? <video ref={ref} muted playsInline style={mirror ? { transform: 'scaleX(-1)' } : undefined} /> : <div className="empty">Chưa có hình</div>}
      {label && <span className="tag">{label}</span>}
    </div>
  )
}

export function ImageView({ src, label }: { src?: string; label?: string }) {
  return (
    <div className="video-box">
      {src ? <img src={src} alt={label} /> : <div className="empty">Không có tín hiệu</div>}
      {label && <span className="tag">{label}</span>}
    </div>
  )
}
