import { useCallback, useEffect, useRef, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { api, ApiError } from '../../lib/api'
import { loadCameraPrefs } from '../../lib/cameraPrefs'
import { candidateSession } from '../../lib/candidateSession'
import { useSideCamera } from '../../components/UsbSideCamera'
import { VideoView } from '../../components/VideoView'
import { LevelBar, useMic } from './AudioCheck'

interface Q { id: number; text: string; options: string[] }
interface PauseInfo { reason: string; manual: boolean; count: number; message?: string }

const PAUSE_REASONS: Record<string, string> = {
  LOUD_NOISE: 'Phát hiện tiếng ồn lớn quanh bạn.',
}

const isPaused = (e: unknown) => e instanceof ApiError && e.status === 409 && e.code === 'PAUSED'

export default function ExamRoom() {
  const { id } = useParams()
  const attemptId = Number(id)
  const nav = useNavigate()
  const [qs, setQs] = useState<Q[]>([])
  const loadedRef = useRef(false)
  const reloadTimer = useRef<number>()
  const [answers, setAnswers] = useState<Record<number, number | null>>({})
  const [remaining, setRemaining] = useState(0)
  const [warning, setWarning] = useState('')
  const [result, setResult] = useState<any>()
  const [err, setErr] = useState('')
  const [stream, setStream] = useState<MediaStream>()
  const [paused, setPausedState] = useState<PauseInfo | null>(null)
  const pausedRef = useRef<PauseInfo | null>(null)
  const submitted = useRef(false)
  /** Đáp án chưa lưu được (bị 409 PAUSED / lỗi mạng) → gửi lại khi tiếp tục. */
  const pending = useRef<Record<number, number>>({})
  const { state: mic, db } = useMic()
  const side = useSideCamera()

  const setPaused = useCallback((p: PauseInfo | null) => { pausedRef.current = p; setPausedState(p) }, [])

  const loadPaper = useCallback(async () => {
    try {
      const p = await api(`/api/attempts/${attemptId}/paper`)
      setQs(p.questions)
      // Giữ các lựa chọn chưa lưu được của thí sinh đè lên đáp án từ server
      setAnswers({ ...p.answers, ...pending.current })
      setRemaining(Math.floor(p.remaining_s))
      loadedRef.current = true
      setErr((m) => (m.startsWith('Webcam') ? m : ''))
      return true
    } catch (e: any) {
      if (isPaused(e)) { await syncInfo(); return false }
      setErr(e.message)
      // Mất mạng / máy chủ đang khởi động lại: tự tải lại đề thay vì bắt thí sinh tải lại trang
      if (!(e instanceof ApiError) || e.status === 0 || e.status >= 500) {
        window.clearTimeout(reloadTimer.current)
        reloadTimer.current = window.setTimeout(() => { void loadPaper() }, 3000)
      }
      return false
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [attemptId])

  /** Đồng bộ trạng thái dừng + thời gian còn lại từ server. */
  const syncInfo = useCallback(async () => {
    try {
      const i = await api(`/api/attempts/${attemptId}/info`)
      if (typeof i.remaining_s === 'number') setRemaining(Math.max(0, Math.floor(i.remaining_s)))
      if (i.paused) {
        setPaused({ reason: i.pause_reason ?? 'LOUD_NOISE', manual: !!i.pause_manual, count: i.pause_count ?? 0, message: pausedRef.current?.message })
      } else if (pausedRef.current) {
        await onResumedRef.current()
      }
      return i
    } catch { return null }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [attemptId])

  async function flushPending() {
    for (const [qid, choice] of Object.entries(pending.current)) {
      if (pausedRef.current) return
      try {
        await api(`/api/attempts/${attemptId}/answers`, { method: 'PUT', json: { question_id: Number(qid), choice } })
        if (pending.current[Number(qid)] === choice) delete pending.current[Number(qid)]
      } catch (e: any) {
        if (isPaused(e)) { void syncInfo(); return }
      }
    }
  }

  async function onResumed() {
    setPaused(null)
    if (!loadedRef.current) { await loadPaper() } else {
      try {
        const i = await api(`/api/attempts/${attemptId}/info`)
        if (typeof i.remaining_s === 'number') setRemaining(Math.max(0, Math.floor(i.remaining_s)))
      } catch { /* giữ đồng hồ hiện tại */ }
    }
    await flushPending()
  }
  const onResumedRef = useRef(onResumed)
  onResumedRef.current = onResumed

  useEffect(() => {
    void loadPaper()
    candidateSession.ensure(attemptId).then((s) => {
      setStream(s)
      // Tải lại trang giữa giờ thi: mở lại webcam USB nếu đang dùng làm camera phụ
      if (loadCameraPrefs(attemptId).source === 'usb') void candidateSession.ensureSide(attemptId)
    }).catch((e) => setErr('Webcam: ' + e.message))
    const off = candidateSession.onMessage((m) => {
      if (m.type === 'warning') {
        setWarning(m.message)
        window.setTimeout(() => setWarning(''), 5000)
      } else if (m.type === 'pause') {
        setPaused({ reason: m.reason ?? 'LOUD_NOISE', manual: !!m.manual_resume, count: m.pause_count ?? 0, message: m.message })
      } else if (m.type === 'resume') {
        void onResumedRef.current()
      }
    })
    return () => { off(); window.clearTimeout(reloadTimer.current) }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [attemptId])

  // Đang dừng: hỏi lại server định kỳ (dự phòng khi lỡ thông điệp resume do mất kết nối WS)
  useEffect(() => {
    if (!paused) return
    const t = window.setInterval(() => { void syncInfo() }, 4000)
    return () => window.clearInterval(t)
  }, [paused, syncInfo])

  // Đồng hồ đếm ngược (đứng yên khi tạm dừng); hết giờ thì tự nộp bài. Đồng bộ lại với server mỗi 60 s.
  useEffect(() => {
    let n = 0
    const t = window.setInterval(() => {
      if (++n % 60 === 0 && !pausedRef.current) void syncInfo()
      // Chưa tải xong đề thì `remaining` vẫn là 0 ban đầu, KHÔNG phải hết giờ -> không được tự nộp bài
      if (pausedRef.current || !loadedRef.current) return
      setRemaining((r) => {
        if (r <= 1 && !submitted.current) { void submit(true) }
        return Math.max(0, r - 1)
      })
    }, 1000)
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
    pending.current[qid] = choice
    if (pausedRef.current) return
    try {
      await api(`/api/attempts/${attemptId}/answers`, { method: 'PUT', json: { question_id: qid, choice } })
      if (pending.current[qid] === choice) delete pending.current[qid]
    } catch (e: any) {
      if (isPaused(e)) void syncInfo()
      else setErr(e.message)
    }
  }

  async function submit(auto = false) {
    if (submitted.current) return
    if (!auto && !confirm('Nộp bài? Bạn sẽ không thể sửa đáp án.')) return
    submitted.current = true
    try {
      if (!pausedRef.current) await flushPending()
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
  const nPending = Object.keys(pending.current).length

  return (
    <div className="grid" style={{ gridTemplateColumns: 'minmax(0, 1fr) 260px' }}>
      <div className="panel">
        {paused ? (
          <p className="muted">Đề thi được ẩn trong lúc tạm dừng.</p>
        ) : (
          qs.map((q, i) => (
            <div key={q.id} className="question">
              <b>Câu {i + 1}.</b> {q.text}
              {q.options.map((o, j) => (
                <label key={j} className="option">
                  <input type="radio" name={`q${q.id}`} checked={answers[q.id] === j} onChange={() => choose(q.id, j)} />
                  <span>{String.fromCharCode(65 + j)}. {o}</span>
                </label>
              ))}
            </div>
          ))
        )}
        {err && <p className="error">{err}</p>}
      </div>
      <div>
        <div className="panel" style={{ position: 'sticky', top: 16 }}>
          <div className="muted">Thời gian còn lại{paused ? ' (đang dừng)' : ''}</div>
          <div className="timer" style={{ color: loadedRef.current && remaining < 60 ? 'var(--danger)' : undefined }}>{loadedRef.current ? `${mm}:${ss}` : '--:--'}</div>
          <p className="muted">Đã trả lời {done}/{qs.length}{nPending > 0 ? ` · ${nPending} chưa lưu` : ''}</p>
          <VideoView stream={stream} label="Bạn" mirror />
          {side.stream && <div style={{ marginTop: 8 }}><VideoView stream={side.stream} label="Camera phụ" /></div>}
          {side.error && <p className="error" style={{ fontSize: 13 }}>{side.error}</p>}
          <div className="row" style={{ marginTop: 8 }}>
            <span className="muted" style={{ fontSize: 12 }}>Micro</span>
            <div style={{ flex: 1 }}><LevelBar db={mic?.active ? db : -100} /></div>
          </div>
          {mic?.error && <p className="error" style={{ fontSize: 13 }}>{mic.error}</p>}
          {mic?.active && mic.muted && <p className="error" style={{ fontSize: 13 }}>Micro đang bị tắt tiếng – hãy bật lại.</p>}
          <button className="danger" style={{ width: '100%', marginTop: 12 }} onClick={() => submit(false)}>Nộp bài</button>
        </div>
      </div>
      {warning && <div className="toast">{warning}</div>}
      {paused && (
        <div className="pause-overlay" role="alertdialog" aria-live="assertive">
          <div className="pause-box">
            <h1>Bài thi tạm dừng</h1>
            <p>{paused.message || PAUSE_REASONS[paused.reason] || 'Bài thi đã bị tạm dừng.'}</p>
            <p>Hãy giữ <b>yên lặng</b>, ngồi tại chỗ và nhìn vào màn hình. Đồng hồ làm bài đang dừng – bạn không bị mất thời gian.</p>
            {paused.manual
              ? <p><b>Bài thi đã bị tạm dừng nhiều lần: vui lòng chờ giám thị mở lại.</b></p>
              : <p>Bài thi sẽ tự tiếp tục sau khoảng 5 giây yên lặng.</p>}
            <p className="muted">Lần tạm dừng thứ {paused.count}. Các đáp án bạn đã chọn vẫn được giữ.</p>
          </div>
        </div>
      )}
    </div>
  )
}
