// Phát đoạn bằng chứng lưu dưới dạng chuỗi JPEG + manifest.json (chạy được trên mọi trình duyệt),
// kèm đoạn âm thanh WAV cùng khoảng thời gian nếu có. Khi âm thanh đang phát, khung hình bám theo
// thời điểm của âm thanh (WAV bắt đầu ≈ khung đầu của clip) để nghe/xem đồng bộ.
import { useEffect, useRef, useState } from 'react'
import { evidenceUrl } from '../lib/api'

export function ClipPlayer({ clip, audio }: { clip: string; audio?: string | null }) {
  const [frames, setFrames] = useState<{ file: string; ts: number }[]>([])
  const [fps, setFps] = useState(5)
  const [i, setI] = useState(0)
  const [playing, setPlaying] = useState(true)
  const [err, setErr] = useState('')
  const [attempt, setAttempt] = useState(0) // tăng để tải lại sau khi lỗi
  const aRef = useRef<HTMLAudioElement>(null)

  useEffect(() => {
    let off = false
    setFrames([]); setErr('')
    fetch(evidenceUrl(clip)).then((r) => {
      if (!r.ok) throw new Error(r.status === 404 ? 'Đoạn video không còn trên máy chủ.' : r.status === 401 ? 'Phiên đăng nhập đã hết hạn, hãy đăng nhập lại.' : 'Không tải được đoạn video.')
      return r.json()
    }).then((m) => {
      if (off) return
      if (!m.frames?.length) throw new Error('Đoạn video không có hình.')
      setFrames(m.frames); setFps(m.fps); setI(0)
    }).catch((e) => {
      // TypeError = fetch không tới được máy chủ, SyntaxError = manifest hỏng: thông báo gốc là tiếng Anh
      if (!off) setErr(e instanceof TypeError || e instanceof SyntaxError ? 'Không tải được đoạn video. Kiểm tra mạng rồi thử lại.' : e.message)
    })
    return () => { off = true }
  }, [clip, attempt])

  const rel = (k: number) => (frames.length ? frames[k].ts - frames[0].ts : 0)
  const frameAt = (sec: number) => {
    let k = 0
    while (k + 1 < frames.length && rel(k + 1) <= sec) k++
    return k
  }

  useEffect(() => {
    if (!playing || !frames.length) return
    const t = window.setInterval(() => {
      const a = aRef.current
      if (a && !a.paused && !a.ended) setI(frameAt(a.currentTime))
      else setI((x) => (x + 1) % frames.length)
    }, 1000 / fps)
    return () => window.clearInterval(t)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [playing, frames, fps])

  function toggle() {
    const a = aRef.current
    if (playing) { setPlaying(false); a?.pause(); return }
    setPlaying(true)
    if (a) {
      a.currentTime = Math.max(0, rel(i))
      void a.play().catch(() => undefined)
    }
  }

  function seek(k: number) {
    setPlaying(false)
    setI(k)
    const a = aRef.current
    if (a) { a.pause(); a.currentTime = Math.max(0, rel(k)) }
  }

  if (err) {
    return (
      <div className="row" role="alert">
        <span className="error">{err}</span>
        <button className="small ghost" onClick={() => setAttempt((n) => n + 1)}>Thử lại</button>
      </div>
    )
  }
  if (!frames.length) return <p className="muted">Đang chuẩn bị đoạn video…</p>
  return (
    <div>
      <img src={evidenceUrl(`${clip}/${frames[i].file}`)} className="evidence-img" alt={`Đoạn video bằng chứng, khung ${i + 1}/${frames.length}`} />
      <div className="row">
        <button className="small ghost" onClick={toggle}>{playing ? 'Tạm dừng' : 'Phát'}</button>
        <input type="range" aria-label="Vị trí trong đoạn video" aria-valuetext={`${rel(i).toFixed(0)} giây`} min={0} max={frames.length - 1} value={i} onChange={(e) => seek(Number(e.target.value))} style={{ flex: 1, width: 'auto', minWidth: 80 }} />
        <a href={evidenceUrl(`${clip}/clip.mp4`)} className="muted">Tải MP4</a>
      </div>
      {audio && (
        <div className="row" style={{ marginTop: 4 }}>
          <span className="muted" style={{ fontSize: 12 }}>Âm thanh</span>
          <audio ref={aRef} aria-label="Âm thanh bằng chứng" controls preload="metadata" src={evidenceUrl(audio)} style={{ flex: 1, height: 32 }}
            onPlay={(e) => {
              const a = e.currentTarget
              if (Math.abs(a.currentTime - rel(i)) > 0.3 && !playing) a.currentTime = Math.max(0, rel(i))
              setPlaying(true)
            }}
            onPause={() => setPlaying(false)} onEnded={() => setPlaying(false)} />
          <a href={evidenceUrl(audio)} className="muted">Tải WAV</a>
        </div>
      )}
    </div>
  )
}
