import { useEffect, useRef, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { api, ApiError, fmtScore } from '../../lib/api'
import { cameraErrorMessage, listCameras, loadCameraPrefs } from '../../lib/cameraPrefs'
import { candidateSession } from '../../lib/candidateSession'
import { Devices, PauseLive, pauseReasons } from '../../lib/pause'
import { useSideCamera } from '../../components/UsbSideCamera'
import { VideoView } from '../../components/VideoView'
import { useConfirm } from '../../components/ConfirmDialog'
import { Notice } from '../../components/Notice'
import { LevelBar, useMic } from './AudioCheck'
import PauseOverlay, { PauseInfo } from './PauseOverlay'
import Terminated from './Terminated'

interface Q { id: number; text: string; options: string[] }
interface Info extends PauseLive { status: string; remaining_s: number; phone_url: string; terminated?: boolean; terminate_reason?: string | null }

const FAST_POLL_MS = 4000 // hỏi `info` khi đang dừng hoặc mất kết nối
const INFO_TIMEOUT_MS = 8000

/** `onActive`: đang làm bài hoặc đang tạm dừng, chưa nộp và chưa bị dừng hẳn → App ẩn các lối rời trang trên thanh đầu trang. */
export default function ExamRoom({ onActive }: { onActive: (active: boolean) => void }) {
  const { id } = useParams()
  const attemptId = Number(id)
  const nav = useNavigate()
  const [qs, setQs] = useState<Q[]>([])
  const loadedRef = useRef(false)
  const [answers, setAnswers] = useState<Record<number, number | null>>({})
  const [remaining, setRemainingState] = useState(0)
  const remainingRef = useRef(0)
  const [toast, setToast] = useState<{ text: string; good?: boolean } | null>(null)
  const [result, setResult] = useState<any>()
  const [terminated, setTerminated] = useState<{ reason: string | null } | null>(null)
  const [err, setErr] = useState('')
  const [stream, setStream] = useState<MediaStream>()
  const [camErr, setCamErr] = useState('')
  const [paused, setPausedState] = useState<PauseInfo | null>(null)
  const pausedRef = useRef<PauseInfo | null>(null)
  const [devices, setDevices] = useState<Devices>()
  const [phoneUrl, setPhoneUrl] = useState<string>()
  /** Gọi API gần nhất bị lỗi mạng / lỗi máy chủ */
  const [netDown, setNetDown] = useState(false)
  /** WS webcam (nơi nhận tin tạm dừng) còn nối không; undefined = chưa biết */
  const [wsUp, setWsUp] = useState<boolean | undefined>(candidateSession.stats?.connected)
  /** Đã nộp / đang nộp / đã bị dừng thi: không gửi gì thêm */
  const submitted = useRef(false)
  /** Đáp án chưa lưu được (bị 409 PAUSED / lỗi mạng) → gửi lại khi tiếp tục. */
  const pending = useRef<Record<number, number>>({})
  const flushing = useRef<Promise<void> | null>(null)
  /** Tăng khi có tin mới hơn mọi `info` đang chờ trả lời (WS pause/resume, 409) → `info` đó phải hỏi lại. */
  const stateVersion = useRef(0)
  const infoRequest = useRef<Promise<Info | null> | null>(null)
  const { state: mic, db } = useMic()
  const side = useSideCamera()
  const [submitting, setSubmitting] = useState(false)
  const { ask, dismiss, dialog } = useConfirm()

  const offline = netDown && wsUp === false // mất hẳn mạng: server cũng sẽ tự tạm dừng vì không còn hình
  const frozen = useRef(false)
  frozen.current = !!paused || offline
  // Bị dừng thì hộp hỏi nộp bài nhường chỗ ngay cho lớp phủ (xem chỗ vẽ `dialog`), coi như bấm Làm tiếp
  useEffect(() => { if (paused || offline) dismiss() }, [paused, offline, dismiss])

  // Các hàm dưới đây chỉ dùng ref, setter và attemptId nên effect giữ bản của lần render nào cũng như nhau.
  function setPaused(p: PauseInfo | null) { pausedRef.current = p; setPausedState(p) }
  function setRemaining(s: number) { remainingRef.current = Math.max(0, Math.floor(s)); setRemainingState(remainingRef.current) }

  function endTerminated(reason: string | null) {
    submitted.current = true
    setTerminated((cur) => (cur?.reason ? cur : { reason })) // màn hình này tự tắt camera/micro và thoát toàn màn hình
  }

  /** Lỗi thể hiện bằng trạng thái trang (tạm dừng, dừng hẳn, mất mạng). Trả false nếu cần hiện dòng lỗi. */
  function handled(e: unknown): boolean {
    if (!(e instanceof ApiError)) return false
    if (e.code === 'PAUSED') { stateVersion.current++; void syncInfo(); return true }
    if (e.code === 'TERMINATED') {
      stateVersion.current++
      void syncInfo().then((i) => { if (!i?.terminated) endTerminated(null) })
      return true
    }
    if (e.status === 0 || e.status >= 500) { setNetDown(true); return true } // hỏi `info` tới khi có mạng rồi làm tiếp
    return false
  }

  async function loadPaper() {
    try {
      const p = await api(`/api/attempts/${attemptId}/paper`)
      setQs(p.questions)
      // Giữ các lựa chọn chưa lưu được của thí sinh đè lên đáp án từ server
      setAnswers({ ...p.answers, ...pending.current })
      setRemaining(p.remaining_s)
      loadedRef.current = true
      setErr('')
    } catch (e: any) { if (!handled(e)) setErr(e.message) }
  }

  /** Đồng bộ trạng thái dừng + thời gian còn lại từ server; null nếu không hỏi được. */
  function syncInfo(): Promise<Info | null> {
    if (infoRequest.current) return infoRequest.current
    const run = async () => {
      for (;;) {
        const version = stateVersion.current
        const abort = new AbortController()
        const timer = window.setTimeout(() => abort.abort(), INFO_TIMEOUT_MS)
        let i: Info
        try {
          i = await api<Info>(`/api/attempts/${attemptId}/info`, { signal: abort.signal })
        } catch (e) {
          handled(e)
          return null
        } finally { window.clearTimeout(timer) }
        if (version !== stateVersion.current) continue
        applyInfo(i)
        return i
      }
    }
    const p = run()
    infoRequest.current = p
    const clear = () => { infoRequest.current = null }
    p.then(clear, clear)
    return p
  }

  function applyInfo(i: Info) {
    setNetDown(false)
    if (i.terminated) { endTerminated(i.terminate_reason ?? null); return }
    if (submitted.current) return
    if (i.status === 'submitted') { void submit(true); return } // đã nộp ở nơi khác: lấy kết quả
    setDevices(i.devices)
    setPhoneUrl(i.phone_url)
    setRemaining(i.remaining_s)
    if (i.paused) {
      const cur = pausedRef.current
      const reasons = pauseReasons(i)
      const same = !!cur && cur.manual === !!i.pause_manual && cur.reasons.join() === reasons.join()
      setPaused({ reasons, manual: !!i.pause_manual, count: i.pause_count ?? 0, message: same ? cur.message : undefined })
    } else if (pausedRef.current) onResumed()
    else if (!loadedRef.current) void loadPaper()
    else void flushPending()
  }

  function flushPending(): Promise<void> {
    if (flushing.current) return flushing.current
    const run = async () => {
      for (const [qid, choice] of Object.entries(pending.current)) {
        if (pausedRef.current) return
        try { await saveAnswer(Number(qid), choice) } catch (e) { if (handled(e)) return }
      }
    }
    const p = run()
    flushing.current = p
    void p.then(() => { flushing.current = null })
    return p
  }

  async function saveAnswer(qid: number, choice: number) {
    await api(`/api/attempts/${attemptId}/answers`, { method: 'PUT', json: { question_id: qid, choice } })
    if (pending.current[qid] === choice) delete pending.current[qid]
  }

  function onResumed() {
    setPaused(null)
    setToast({ text: 'Bài thi được tiếp tục', good: true })
    if (!loadedRef.current) void loadPaper().then(flushPending)
    else void flushPending()
  }

  function openWebcam() {
    setCamErr('')
    candidateSession.ensure(attemptId).then((s) => {
      setStream(s)
      s.getVideoTracks()[0]?.addEventListener('ended', () => setCamErr('Webcam đã bị ngắt. Hãy cắm lại webcam.'))
      // Tải lại trang giữa giờ thi: mở lại webcam USB nếu đang dùng làm camera phụ
      if (loadCameraPrefs(attemptId).source === 'usb') void candidateSession.ensureSide(attemptId)
    }).catch((e) => { setCamErr('Không mở được webcam: ' + cameraErrorMessage(e)); setWsUp(false) })
  }

  useEffect(() => {
    void loadPaper()
    openWebcam()
    const offMessage = candidateSession.onMessage((m) => {
      if (submitted.current) return
      if (m.type === 'warning') setToast({ text: m.message })
      else if (m.type === 'pause') {
        stateVersion.current++
        setPaused({ reasons: m.reasons ?? [m.reason], manual: !!m.manual_resume, count: m.pause_count ?? 0, message: m.message })
        void syncInfo() // trạng thái từng thiết bị
      } else if (m.type === 'resume') {
        stateVersion.current++
        if (pausedRef.current) onResumed()
        void syncInfo() // đồng hồ
      } else if (m.type === 'terminated') endTerminated(m.reason ?? null)
    })
    const offStats = candidateSession.onStats((s) => {
      setWsUp(s.connected)
      // Bài thi đã kết thúc mà không phải do mình nộp: hỏi server vì sao
      if (s.closeCode === 4409 && !submitted.current) { stateVersion.current++; void syncInfo() }
    })
    // Cắm lại đúng webcam chính vừa bị rút: tự mở lại
    const onDeviceChange = () => {
      if (submitted.current || candidateSession.stream?.active) return
      void listCameras().then((cams) => {
        if (cams.some((c) => c.deviceId === loadCameraPrefs(attemptId).mainId)) openWebcam()
      }).catch(() => undefined)
    }
    navigator.mediaDevices?.addEventListener('devicechange', onDeviceChange)
    return () => { offMessage(); offStats(); navigator.mediaDevices?.removeEventListener('devicechange', onDeviceChange) }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [attemptId])

  useEffect(() => {
    if (!toast) return
    const t = window.setTimeout(() => setToast(null), 5000)
    return () => window.clearTimeout(t)
  }, [toast])

  // Đang dừng hoặc mất kết nối: có thể không nhận được tin pause/resume qua WS → hỏi server liên tục
  const over = !!result || !!terminated
  const working = !over && (qs.length > 0 || !!paused || offline) // tải lại trang lúc đang dừng thì chưa có đề nhưng vẫn là đang thi
  useEffect(() => {
    onActive(working)
    return () => onActive(false)
  }, [working, onActive])

  const fastPoll = !over && (!!paused || netDown || wsUp === false)
  useEffect(() => {
    if (!fastPoll) return
    const t = window.setInterval(() => { void syncInfo() }, FAST_POLL_MS)
    return () => window.clearInterval(t)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [fastPoll])

  // Đồng hồ đếm ngược (đứng yên khi tạm dừng / mất mạng), đồng bộ lại với server mỗi 60 s.
  // Hết giờ thì hỏi lại server trước: chỉ tự nộp khi server cũng xác nhận hết giờ và bài không bị tạm dừng.
  useEffect(() => {
    let n = 0
    const t = window.setInterval(() => {
      if (submitted.current) return
      if (++n % 60 === 0) void syncInfo()
      // Chưa tải xong đề thì `remaining` vẫn là 0 ban đầu, KHÔNG phải hết giờ -> không được tự nộp bài
      if (frozen.current || !loadedRef.current) return
      setRemaining(remainingRef.current - 1)
      if (remainingRef.current <= 0) {
        void syncInfo().then((i) => { if (i && !i.paused && i.status === 'in_progress' && i.remaining_s < 1) void submit(true) })
      }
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
    try { await saveAnswer(qid, choice) } catch (e: any) { if (!handled(e)) setErr(e.message) }
  }

  async function submit(auto = false) {
    if (submitted.current) return
    if (!auto) {
      const left = qs.length - Object.values(answers).filter((v) => v != null).length
      const yes = await ask({
        title: 'Nộp bài?', confirm: 'Nộp bài', cancel: 'Làm tiếp',
        body: `${left > 0 ? `Còn ${left} câu chưa trả lời. ` : ''}Sau khi nộp, bạn không sửa đáp án được nữa.`,
      })
      if (!yes) return
    }
    if (submitted.current) return // bị dừng thi hoặc hết giờ trong lúc hộp hỏi đang mở
    submitted.current = true
    setSubmitting(true)
    try {
      if (!pausedRef.current) await flushPending()
      const r = await api(`/api/attempts/${attemptId}/submit`, { method: 'POST' })
      if (r.terminated) { endTerminated(r.terminate_reason ?? null); return }
      setResult(r)
      candidateSession.stop()
      if (document.fullscreenElement) await document.exitFullscreen().catch(() => undefined)
    } catch (e: any) {
      submitted.current = false
      if (!handled(e)) setErr(e.message)
    } finally { setSubmitting(false) }
  }

  if (terminated) return <Terminated reason={terminated.reason} />
  if (result) {
    return (
      <div className="panel narrow">
        <h1>Đã nộp bài</h1>
        <p>{result.correct != null && <>Số câu đúng: {result.correct}/{result.total} · </>}Điểm: <b>{result.score != null ? fmtScore(result.score) : '–'}</b></p>
        <button onClick={() => nav('/candidate')}>Về trang chủ</button>
      </div>
    )
  }

  const mm = String(Math.floor(remaining / 60)).padStart(2, '0')
  const ss = String(remaining % 60).padStart(2, '0')
  const done = Object.values(answers).filter((v) => v != null).length
  const nPending = Object.keys(pending.current).length

  return (
    <>
    {/* Có lớp phủ thì phần dưới không nhận chuột, bàn phím (kể cả nút Nộp bài). React 18 chưa có kiểu cho `inert`. */}
    <div className="exam-room" {...(paused || offline ? { inert: '' } : {})}>
      <div className="panel">
        <h1 className="sr-only">Bài thi</h1>
        {paused || offline ? (
          <p className="muted">Đề thi được ẩn trong lúc tạm dừng.</p>
        ) : !qs.length && !err ? (
          <p className="muted">{netDown ? 'Chưa tải được đề thi, đang thử lại…' : 'Đang tải đề thi…'}</p>
        ) : (
          qs.map((q, i) => (
            <fieldset key={q.id} className="question">
              <legend><b>Câu {i + 1}.</b> {q.text}</legend>
              {q.options.map((o, j) => (
                <label key={j} className="option">
                  <input type="radio" name={`q${q.id}`} checked={answers[q.id] === j} onChange={() => choose(q.id, j)} />
                  <span>{String.fromCharCode(65 + j)}. {o}</span>
                </label>
              ))}
            </fieldset>
          ))
        )}
        <Notice error={err} />
      </div>
        <aside className="panel exam-side" aria-label="Thời gian và thiết bị">
          <div className="muted">Thời gian còn lại{paused ? ' (đang dừng)' : ''}</div>
          <div className={'timer' + (loadedRef.current && remaining < 60 ? ' low' : '')} role="timer">{loadedRef.current ? `${mm}:${ss}` : '--:--'}</div>
          <p className="muted num">Đã trả lời {done}/{qs.length}{nPending > 0 ? ` · ${nPending} chưa lưu` : ''}</p>
          {netDown && <p className="error">Mất kết nối máy chủ, đang thử lại…</p>}
          <VideoView stream={stream} label="Bạn" mirror />
          {camErr && <p className="error" role="alert">{camErr}</p>}
          {side.stream && <div style={{ marginTop: 8 }}><VideoView stream={side.stream} label="Camera phụ" /></div>}
          {side.error && <p className="error" role="alert">{side.error}</p>}
          <div className="row" style={{ marginTop: 8 }}>
            <span className="muted">Micro</span>
            <div style={{ flex: 1 }}><LevelBar db={mic?.active ? db : -100} /></div>
          </div>
          {mic?.error && <p className="error" role="alert">{mic.error}</p>}
          {mic?.active && mic.muted && <p className="error" role="alert">Micro đang bị tắt tiếng – hãy bật lại.</p>}
          <button className="wide" style={{ marginTop: 14 }} disabled={submitting} onClick={() => submit(false)}>{submitting ? 'Đang nộp…' : 'Nộp bài'}</button>
        </aside>
    </div>
      <div role="status">{toast && <div className={'toast' + (toast.good ? ' good' : '')}>{toast.text}</div>}</div>
      {(paused || offline) && (
        <PauseOverlay attemptId={attemptId} paused={paused} offline={offline} devices={devices} phoneUrl={phoneUrl} mic={mic}
          webcam={{ open: !!stream?.active, error: camErr, reopen: openWebcam }} />
      )}
      {!paused && !offline && dialog}
    </>
  )
}
