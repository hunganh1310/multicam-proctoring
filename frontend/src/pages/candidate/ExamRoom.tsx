import { useEffect, useRef, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { api } from '../../lib/api'
import { candidateSession } from '../../lib/candidateSession'
import { VideoView } from '../../components/VideoView'

interface Q { id: number; text: string; options: string[] }

export default function ExamRoom() {
  const { id } = useParams()
  const attemptId = Number(id)
  const nav = useNavigate()
  const [qs, setQs] = useState<Q[]>([])
  const [answers, setAnswers] = useState<Record<number, number | null>>({})
  const [remaining, setRemaining] = useState(0)
  const [warning, setWarning] = useState('')
  const [result, setResult] = useState<any>()
  const [err, setErr] = useState('')
  const [stream, setStream] = useState<MediaStream>()
  const submitted = useRef(false)

  useEffect(() => {
    api(`/api/attempts/${attemptId}/paper`).then((p) => {
      setQs(p.questions)
      setAnswers(p.answers)
      setRemaining(Math.floor(p.remaining_s))
    }).catch((e) => setErr(e.message))
    candidateSession.ensure(attemptId).then(setStream).catch((e) => setErr('Webcam: ' + e.message))
    const off = candidateSession.onMessage((m) => {
      if (m.type === 'warning') {
        setWarning(m.message)
        window.setTimeout(() => setWarning(''), 5000)
      }
    })
    return () => { off() }
  }, [attemptId])

  // Đồng hồ đếm ngược; hết giờ thì tự nộp bài
  useEffect(() => {
    const t = window.setInterval(() => setRemaining((r) => {
      if (r <= 1 && !submitted.current) { void submit(true) }
      return Math.max(0, r - 1)
    }), 1000)
    return () => window.clearInterval(t)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  // Ghi nhận rời tab / thoát toàn màn hình
  useEffect(() => {
    const report = (type: string) => !submitted.current && api(`/api/attempts/${attemptId}/browser-event`, { method: 'POST', json: { type } }).catch(() => undefined)
    const vis = () => document.visibilityState === 'hidden' && report('TAB_SWITCH')
    const fs = () => !document.fullscreenElement && report('FULLSCREEN_EXIT')
    document.addEventListener('visibilitychange', vis)
    document.addEventListener('fullscreenchange', fs)
    return () => { document.removeEventListener('visibilitychange', vis); document.removeEventListener('fullscreenchange', fs) }
  }, [attemptId])

  async function choose(qid: number, choice: number) {
    setAnswers((a) => ({ ...a, [qid]: choice }))
    try { await api(`/api/attempts/${attemptId}/answers`, { method: 'PUT', json: { question_id: qid, choice } }) } catch (e: any) { setErr(e.message) }
  }

  async function submit(auto = false) {
    if (submitted.current) return
    if (!auto && !confirm('Nộp bài? Bạn sẽ không thể sửa đáp án.')) return
    submitted.current = true
    try {
      const r = await api(`/api/attempts/${attemptId}/submit`, { method: 'POST' })
      setResult(r)
      candidateSession.stop()
      if (document.fullscreenElement) await document.exitFullscreen().catch(() => undefined)
    } catch (e: any) { setErr(e.message); submitted.current = false }
  }

  if (result) {
    return (
      <div className="panel">
        <h1>Đã nộp bài</h1>
        <p>Số câu đúng: {result.correct ?? '–'}/{result.total ?? '–'} · Điểm: <b>{result.score}</b></p>
        <button onClick={() => nav('/candidate')}>Về trang chủ</button>
      </div>
    )
  }

  const mm = String(Math.floor(remaining / 60)).padStart(2, '0')
  const ss = String(remaining % 60).padStart(2, '0')
  const done = Object.values(answers).filter((v) => v != null).length

  return (
    <div className="grid" style={{ gridTemplateColumns: 'minmax(0, 1fr) 260px' }}>
      <div className="panel">
        {qs.map((q, i) => (
          <div key={q.id} className="question">
            <b>Câu {i + 1}.</b> {q.text}
            {q.options.map((o, j) => (
              <label key={j} className="option">
                <input type="radio" name={`q${q.id}`} checked={answers[q.id] === j} onChange={() => choose(q.id, j)} />
                <span>{String.fromCharCode(65 + j)}. {o}</span>
              </label>
            ))}
          </div>
        ))}
        {err && <p className="error">{err}</p>}
      </div>
      <div>
        <div className="panel" style={{ position: 'sticky', top: 16 }}>
          <div className="muted">Thời gian còn lại</div>
          <div className="timer" style={{ color: remaining < 60 ? 'var(--danger)' : undefined }}>{mm}:{ss}</div>
          <p className="muted">Đã trả lời {done}/{qs.length}</p>
          <VideoView stream={stream} label="Bạn" mirror />
          <button className="danger" style={{ width: '100%', marginTop: 12 }} onClick={() => submit(false)}>Nộp bài</button>
        </div>
      </div>
      {warning && <div className="toast">{warning}</div>}
    </div>
  )
}
