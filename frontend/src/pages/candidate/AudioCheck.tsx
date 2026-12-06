// Kiểm tra & hiệu chỉnh micro trong bước kiểm tra thiết bị:
//   1) 3 s im lặng → noise_db (trung vị dBFS các đoạn 200 ms)
//   2) thí sinh đọc nhỏ câu mẫu → speech_db (trung vị dBFS các đoạn 200 ms có tiếng)
//   3) POST /api/attempts/{id}/audio-profile
import { useEffect, useRef, useState } from 'react'
import { api } from '../../lib/api'
import { candidateSession } from '../../lib/candidateSession'
import type { MicState } from '../../lib/mic'

export interface AudioProfileInfo { noise_db: number; speech_db: number; loud_db?: number; speech_loud_db?: number; calibrated: boolean }

export const SAMPLE_SENTENCE = 'Tôi xin cam đoan tự làm bài thi này một cách trung thực, không sử dụng tài liệu và không nhờ người khác giúp đỡ.'

const SILENCE_MS = 3000
const SPEECH_MS = 7000
const MIN_VOICED = 5 // ≥ 1 s có tiếng (5 đoạn 200 ms)

type Phase = 'idle' | 'silence' | 'speech' | 'saving' | 'done'

/** Thanh mức âm thanh: −90 … 0 dBFS. */
export function LevelBar({ db, marks }: { db: number; marks?: { db: number; color: string; title: string }[] }) {
  const pct = (v: number) => `${Math.max(0, Math.min(100, ((v + 90) / 90) * 100))}%`
  const color = db > -20 ? 'var(--danger)' : db > -45 ? '#e08a00' : '#1f9d55'
  return (
    <div className="level-bar" title={`${db.toFixed(0)} dBFS`}>
      <div className="level-fill" style={{ width: pct(db), background: color }} />
      {marks?.map((m) => <div key={m.title} className="level-mark" title={m.title} style={{ left: pct(m.db), background: m.color }} />)}
    </div>
  )
}

/** Theo dõi trạng thái micro của phiên thí sinh + mức âm thanh (dBFS). */
export function useMic(onBlock?: (db: number) => void) {
  const [state, setState] = useState<MicState | undefined>(candidateSession.micState)
  const [db, setDb] = useState(-100)
  const cb = useRef(onBlock)
  cb.current = onBlock
  useEffect(() => candidateSession.onMicState(setState), [])
  useEffect(() => {
    const mic = candidateSession.mic
    if (!mic || !state?.active) return
    let last = 0
    return mic.onLevel((l) => {
      cb.current?.(l.db)
      if (l.at - last > 100) { last = l.at; setDb(l.db) } // vẽ lại ~10 lần/s
    })
  }, [state?.active, state?.label])
  return { state, db }
}

const median = (a: number[]) => {
  const s = [...a].sort((x, y) => x - y)
  return s.length ? (s.length % 2 ? s[(s.length - 1) / 2] : (s[s.length / 2 - 1] + s[s.length / 2]) / 2) : -100
}

export default function AudioCheck({ attemptId, profile, onSaved }: { attemptId: number; profile?: AudioProfileInfo; onSaved: (p: AudioProfileInfo) => void }) {
  const [phase, setPhase] = useState<Phase>('idle')
  const [err, setErr] = useState('')
  const [note, setNote] = useState('')
  const [left, setLeft] = useState(0)
  const blocks = useRef<number[]>([]) // công suất các khối 50 ms của pha hiện tại
  const phaseRef = useRef<Phase>('idle')
  phaseRef.current = phase
  const { state, db } = useMic((d) => {
    if (phaseRef.current === 'silence' || phaseRef.current === 'speech') blocks.current.push(10 ** (d / 10))
  })
  const timers = useRef<number[]>([])
  useEffect(() => () => timers.current.forEach((t) => { window.clearTimeout(t); window.clearInterval(t) }), [])

  /** dBFS của từng đoạn 200 ms (gộp 4 khối 50 ms theo công suất trung bình). */
  const segments = () => {
    const b = blocks.current
    const out: number[] = []
    for (let i = 0; i + 4 <= b.length; i += 4) {
      const p = (b[i] + b[i + 1] + b[i + 2] + b[i + 3]) / 4
      out.push(p > 0 ? Math.max(-100, 10 * Math.log10(p)) : -100)
    }
    return out
  }

  function countdown(ms: number, then: () => void) {
    const end = Date.now() + ms
    setLeft(Math.ceil(ms / 1000))
    const iv = window.setInterval(() => setLeft(Math.max(0, Math.ceil((end - Date.now()) / 1000))), 250)
    const to = window.setTimeout(() => { window.clearInterval(iv); then() }, ms)
    timers.current.push(iv, to)
  }

  function run() {
    setErr(''); setNote('')
    if (!state?.active) { setErr('Chưa có micro.'); return }
    if (state.muted) { setErr('Micro đang bị tắt tiếng. Bật lại micro rồi thử lại.'); return }
    blocks.current = []
    setPhase('silence')
    countdown(SILENCE_MS, () => {
      const seg = segments()
      const noise = median(seg)
      if (seg.length < 5) { setPhase('idle'); setErr('Không nhận được tín hiệu micro. Kiểm tra micro rồi thử lại.'); return }
      if (noise <= -99) { setPhase('idle'); setErr('Micro đang bị tắt tiếng (tín hiệu bằng 0). Bật micro trong cài đặt âm thanh của máy hoặc phím tắt tiếng rồi thử lại.'); return }
      if (noise > -30) { setPhase('idle'); setErr(`Phòng quá ồn (${noise.toFixed(0)} dBFS). Hãy giữ yên lặng/tắt quạt, nhạc rồi đo lại.`); return }
      blocks.current = []
      setPhase('speech')
      countdown(SPEECH_MS, () => {
        const seg2 = segments()
        const voiced = seg2.filter((d) => d > Math.max(noise + 6, -70))
        if (voiced.length < MIN_VOICED) {
          setPhase('idle')
          setErr('Chưa nghe rõ giọng đọc. Hãy ngồi gần micro hơn và đọc to vừa đủ nghe (như tự đọc câu hỏi) rồi đo lại.')
          return
        }
        void save(noise, median(voiced))
      })
    })
  }

  async function save(noise: number, speech: number) {
    setPhase('saving')
    try {
      const r = await api<{ ok: boolean; clamped: boolean; noise_db: number; speech_db: number; loud_db: number; speech_loud_db: number }>(
        `/api/attempts/${attemptId}/audio-profile`, { method: 'POST', json: { noise_db: Math.round(noise * 10) / 10, speech_db: Math.round(speech * 10) / 10 } })
      setPhase('done')
      setNote(`Tiếng ồn nền ${noise.toFixed(0)} dBFS · giọng đọc ${speech.toFixed(0)} dBFS` + (r.clamped ? ' (máy chủ đã điều chỉnh về khoảng hợp lệ)' : ''))
      onSaved({ noise_db: r.noise_db, speech_db: r.speech_db, loud_db: r.loud_db, speech_loud_db: r.speech_loud_db, calibrated: true })
    } catch (e: any) {
      setPhase('idle')
      if (e.code !== 'SEB_REQUIRED') setErr('Lưu hiệu chỉnh thất bại: ' + e.message)
    }
  }

  const calibrated = !!profile?.calibrated
  const marks = calibrated && profile ? [
    { db: profile.noise_db, color: '#888', title: 'Nền' },
    { db: profile.speech_db, color: '#1f5eff', title: 'Giọng đọc' },
    ...(profile.loud_db != null ? [{ db: profile.loud_db, color: 'var(--danger)', title: 'Ngưỡng ồn (tạm dừng)' }] : []),
  ] : undefined

  return (
    <div className="panel">
      <h2>Micro {calibrated && <span className="badge ok">Đã hiệu chỉnh</span>}</h2>
      {!state && <p className="muted">Đang mở micro…</p>}
      {state?.error && (
        <div>
          <p className="error">{state.error}</p>
          <button className="small" onClick={() => void candidateSession.ensureMic()}>Thử mở lại micro</button>
        </div>
      )}
      {state?.active && (
        <>
          <div className="row">
            <span className="muted" style={{ minWidth: 70 }}>{db <= -99 ? '– dB' : `${db.toFixed(0)} dB`}</span>
            <div style={{ flex: 1 }}><LevelBar db={db} marks={marks} /></div>
          </div>
          <p className="muted" style={{ margin: '4px 0' }}>{state.label || 'Micro mặc định'}</p>
          {state.muted && <p className="error">Micro đang bị tắt tiếng hoặc không có tín hiệu. Bật lại micro (phím tắt tiếng, cài đặt âm thanh của máy).</p>}
          {phase === 'silence' && <p className="info-box">Hãy <b>giữ yên lặng</b> trong {left} giây để đo tiếng ồn nền…</p>}
          {phase === 'speech' && (
            <div className="info-box">
              <p>Đọc <b>nhỏ, rõ</b> câu sau (như khi tự đọc câu hỏi) – còn {left} giây:</p>
              <p className="sample-sentence">“{SAMPLE_SENTENCE}”</p>
            </div>
          )}
          {phase === 'saving' && <p className="muted">Đang lưu…</p>}
          <div className="row" style={{ marginTop: 8 }}>
            <button onClick={run} disabled={phase !== 'idle' && phase !== 'done'}>
              {calibrated || phase === 'done' ? 'Hiệu chỉnh lại' : 'Hiệu chỉnh âm thanh'}
            </button>
            {note && <span className="success">{note}</span>}
          </div>
        </>
      )}
      {err && <p className="error">{err}</p>}
      <p className="muted">Trong giờ thi bạn được đọc nhỏ câu hỏi. Tiếng ồn lớn sẽ tự động tạm dừng bài thi cho tới khi yên lặng trở lại.</p>
    </div>
  )
}
