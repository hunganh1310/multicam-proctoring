// Phát đoạn bằng chứng lưu dưới dạng chuỗi JPEG + manifest.json (chạy được trên mọi trình duyệt).
import { useEffect, useState } from 'react'
import { evidenceUrl } from '../lib/api'

export function ClipPlayer({ clip }: { clip: string }) {
  const [frames, setFrames] = useState<{ file: string; ts: number }[]>([])
  const [fps, setFps] = useState(5)
  const [i, setI] = useState(0)
  const [playing, setPlaying] = useState(true)

  useEffect(() => {
    fetch(evidenceUrl(clip)).then((r) => r.json()).then((m) => { setFrames(m.frames); setFps(m.fps); setI(0) }).catch(() => setFrames([]))
  }, [clip])

  useEffect(() => {
    if (!playing || !frames.length) return
    const t = window.setInterval(() => setI((x) => (x + 1) % frames.length), 1000 / fps)
    return () => window.clearInterval(t)
  }, [playing, frames, fps])

  if (!frames.length) return <p className="muted">Đang chuẩn bị đoạn video…</p>
  return (
    <div>
      <img src={evidenceUrl(`${clip}/${frames[i].file}`)} style={{ width: '100%', borderRadius: 8, background: '#000' }} alt="clip" />
      <div className="row">
        <button className="small" onClick={() => setPlaying(!playing)}>{playing ? 'Tạm dừng' : 'Phát'}</button>
        <input type="range" min={0} max={frames.length - 1} value={i} onChange={(e) => { setPlaying(false); setI(Number(e.target.value)) }} style={{ flex: 1 }} />
        <a href={evidenceUrl(`${clip}/clip.mp4`)} className="muted">Tải mp4</a>
      </div>
    </div>
  )
}
