import { memo, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { api, attemptStatus, EVENT_LABELS, evidenceUrl, fmtTime } from '../../lib/api'
import { eventFromAlert, EventGroup, groupEvents, ProctorEvent } from '../../lib/events'
import { LiveFrames, useProctorSocket } from '../../lib/proctorSocket'
import { EventName } from '../../components/EventName'
import { LiveImage } from '../../components/LiveImage'
import { NetBadge, worstNet } from '../../components/NetBadge'
import { PauseButtons, PauseStatus, usePauseActions } from '../../components/PauseControl'
import { pauseFromMessage, PauseLive } from '../../lib/pause'
import { AlertLevel, raiseLevel, StatusLight } from '../../components/StatusLight'

interface Attempt extends PauseLive { id: number; username: string; full_name: string; status: string; alert_level: AlertLevel; n_open_events: number; terminated?: boolean }
const LEVEL_ORDER: Record<AlertLevel, number> = { red: 0, yellow: 1, green: 2 }
const MAX_EVENTS = 200

/** Nút tạm dừng/tiếp tục trong ô thí sinh, nằm trên lớp link phủ toàn ô nên bấm không mở trang chi tiết. */
function TilePause({ attemptId, st, onChange }: { attemptId: number; st: PauseLive; onChange: (id: number, st: PauseLive | null) => void }) {
  const actions = usePauseActions(attemptId, (p) => onChange(attemptId, p))
  return (
    <div className={'tile-actions' + (st.paused ? ' full' : '')}>
      <div className="row" style={{ gap: 6 }}><PauseButtons st={st} actions={actions} small /></div>
      {(st.paused || actions.err) && <PauseStatus st={st} actions={actions} />}
    </div>
  )
}

/** Ô một thí sinh: tên, đèn, 2 hình, chất lượng mạng, hành vi đang thấy, nút tạm dừng. Số liệu kỹ thuật ở trang chi tiết. */
const Tile = memo(function Tile({ a, st, stale, frames, onPause }: {
  a: Attempt; st: any; stale: boolean; frames: LiveFrames; onPause: (id: number, p: PauseLive | null) => void
}) {
  // Mất WS thì `status` là số liệu cũ: dùng danh sách lượt thi vẫn được tải lại mỗi 5 s
  const pause: PauseLive | undefined = a.status !== 'in_progress' ? undefined : !stale && st?.paused !== undefined ? st : a
  const net = stale ? undefined : worstNet(st?.net)
  const live = pause && !stale ? Object.keys(st?.live ?? {}) : []
  return (
    <div className={'panel tile' + (pause?.paused ? (pause.pause_manual ? ' paused' : ' paused-auto') : '')}>
      <div className="row" style={{ marginBottom: 10 }}>
        <Link className="tile-name" to={`/proctor/attempt/${a.id}`}>{a.full_name || a.username}</Link>
        {a.status !== 'in_progress' && <span className={a.terminated ? 'badge high' : 'muted'}>{attemptStatus(a)}</span>}
        <span className="spacer" />
        <StatusLight level={a.alert_level} />
      </div>
      {a.status !== 'submitted' && (
        <div className="pair">
          <LiveImage frames={frames} attemptId={a.id} cam="main" label="Webcam" net={stale ? undefined : st?.net?.main?.state} />
          <LiveImage frames={frames} attemptId={a.id} cam="side" label="Camera phụ" net={stale ? undefined : st?.net?.side?.state} />
        </div>
      )}
      <div className="row tile-info">
        {net && net !== 'good' && <NetBadge net={net} />}
        {pause && !stale && st?.devices?.mic === false && net !== 'lost' && <span className="badge high">Mất micro</span>}
        {live.map((k) => <span key={k} className="badge medium">{EVENT_LABELS[k] ?? k}</span>)}
        <span className="spacer" />
        {a.n_open_events > 0 && <span className="muted num">{a.n_open_events} chưa duyệt</span>}
      </div>
      {pause && <TilePause attemptId={a.id} st={pause} onChange={onPause} />}
    </div>
  )
})

/** Một dòng cảnh báo (đã gộp); ảnh chỉ tải khi giám thị bấm xem. */
const AlertRow = memo(function AlertRow({ g, name }: { g: EventGroup<ProctorEvent>; name: string }) {
  const [showImg, setShowImg] = useState(false)
  const e = g.items[0]
  return (
    <div className="alert-item">
      <div className="row">
        <EventName e={e} count={g.items.length} />
        <span className="spacer" /><span className="muted num">{fmtTime(e.alert_ts)}</span>
      </div>
      <div className="row">
        <Link to={`/proctor/attempt/${e.attempt_id}?event=${e.id}`}>{name}</Link>
        <span className="spacer" />
        {e.evidence_image && <button className="link" aria-expanded={showImg} onClick={() => setShowImg(!showImg)}>{showImg ? 'Ẩn ảnh' : 'Xem ảnh'}</button>}
      </div>
      {showImg && e.evidence_image && <img src={evidenceUrl(e.evidence_image)} className="evidence-img" alt={`Ảnh bằng chứng: ${EVENT_LABELS[e.type] ?? e.label}, ${name}`} />}
    </div>
  )
})

export default function Monitor() {
  const { id } = useParams()
  const examId = Number(id)
  const [attempts, setAttempts] = useState<Attempt[]>([])
  const [events, setEvents] = useState<ProctorEvent[]>([])
  const [status, setStatus] = useState<Record<number, any>>({})
  const [title, setTitle] = useState('')
  /** Đã tải được lần nào chưa: để không báo "chưa có" khi thật ra chưa biết */
  const [listState, setListState] = useState<'loading' | 'failed' | 'ready'>('loading')
  const [eventsReady, setEventsReady] = useState(false)

  // Thí sinh có đèn đỏ lên đầu, rồi vàng, rồi xanh
  const load = useCallback(() => api<Attempt[]>(`/api/exams/${examId}/attempts`)
    .then((arr) => { setAttempts([...arr].sort((a, b) => LEVEL_ORDER[a.alert_level] - LEVEL_ORDER[b.alert_level])); setListState('ready') })
    .catch(() => setListState((s) => (s === 'ready' ? s : 'failed'))), [examId]) // mất mạng: lần tải sau sẽ thử lại
  /** Lúc nhận mỗi cảnh báo qua WS */
  const arrived = useRef(new Map<number, number>())
  const loadEvents = useCallback(() => {
    const sentAt = performance.now()
    return api<ProctorEvent[]>(`/api/exams/${examId}/events?limit=${MAX_EVENTS}`)
    .then((arr) => {
      const ids = new Set(arr.map((e) => e.id))
      // Cảnh báo tới qua WS trong lúc chờ trả lời có thể chưa nằm trong danh sách từ API: giữ lại
      setEvents((cur) => [...cur.filter((e) => !ids.has(e.id) && (arrived.current.get(e.id) ?? 0) >= sentAt), ...arr])
      setEventsReady(true)
      return true
    })
    .catch(() => false)
  }, [examId])
  useEffect(() => {
    void load()
    api(`/api/exams/${examId}`).then((e) => setTitle(e.title)).catch(() => undefined)
    const t = window.setInterval(load, 5000)
    return () => window.clearInterval(t)
  }, [examId, load])

  const onPause = useCallback((attemptId: number, p: PauseLive | null) => {
    if (!p) { void load(); return }
    setStatus((s) => (s[attemptId] ? { ...s, [attemptId]: { ...s[attemptId], ...p } } : s))
    setAttempts((arr) => arr.map((x) => (x.id === attemptId ? { ...x, ...p } : x)))
  }, [load])

  const onMessage = useCallback((m: any) => {
    if (m.exam_id !== examId) return
    if (m.type === 'alert') {
      arrived.current.set(m.event_id, performance.now())
      setEvents((cur) => (cur.some((e) => e.id === m.event_id) ? cur : [eventFromAlert(m), ...cur].slice(0, MAX_EVENTS)))
      setAttempts((arr) => arr.map((x) => (x.id === m.attempt_id ? { ...x, alert_level: raiseLevel(x.alert_level, m.severity), n_open_events: x.n_open_events + 1 } : x)))
    } else if (m.type === 'status') {
      setStatus((s) => ({ ...s, [m.attempt_id]: m }))
    } else if (m.type === 'pause' || m.type === 'resume') {
      onPause(m.attempt_id, pauseFromMessage(m))
    } else if (m.type === 'attempt' || m.type === 'review') {
      void load()
      if (m.type === 'review') setEvents((cur) => (m.status === 'dismissed' ? cur.filter((e) => e.id !== m.event_id) : cur.map((e) => (e.id === m.event_id ? { ...e, status: m.status } : e))))
    }
  }, [examId, load, onPause])

  const active = useMemo(() => attempts.filter((a) => a.status !== 'submitted').map((a) => a.id).sort((a, b) => a - b), [attempts])
  const { frames, connected } = useProctorSocket(active, [], onMessage)
  // Lúc mở trang và mỗi lần nối lại: lấy các cảnh báo đã lỡ
  useEffect(() => {
    let retry: number | undefined
    let stopped = false
    const run = async () => { if (!await loadEvents() && !stopped) retry = window.setTimeout(run, 3000) }
    void run()
    return () => { stopped = true; window.clearTimeout(retry) }
  }, [loadEvents, connected])

  const groups = useMemo(() => groupEvents(events), [events])
  const names = useMemo(() => new Map(attempts.map((a) => [a.id, a.full_name || a.username])), [attempts])
  const pauseOf = (a: Attempt): PauseLive => (connected && status[a.id]?.paused !== undefined ? status[a.id] : a)
  const waiting = attempts.filter((a) => a.status === 'in_progress' && pauseOf(a).paused && pauseOf(a).pause_manual)

  return (
    <div className="with-side">
      <div>
        <div className="page-head">
          <h1>{title || 'Giám sát'}</h1>
          <span className="spacer" />
          {!connected && <span className="badge high" role="status">Mất kết nối, đang nối lại…</span>}
          <Link className="btn ghost small" to={`/proctor/exam/${examId}`}>Cấu hình</Link>
        </div>
        {waiting.length > 0 && (
          <div className="banner" role="status">
            <b>{waiting.length} thí sinh đang tạm dừng, chờ giám thị cho tiếp tục:</b> {waiting.map((a) => a.full_name || a.username).join(', ')}
          </div>
        )}
        <div className="grid grid-tiles">
          {attempts.map((a) => <Tile key={a.id} a={a} st={status[a.id]} stale={!connected} frames={frames} onPause={onPause} />)}
          {!attempts.length && <p className="muted">{listState === 'ready' ? 'Chưa có thí sinh nào vào phòng.' : listState === 'failed' ? 'Không tải được danh sách thí sinh, đang thử lại…' : 'Đang tải…'}</p>}
        </div>
      </div>
      <aside className="panel log-panel">
        <h2>Cảnh báo</h2>
        <div className="log-list">
          {groups.map((g) => <AlertRow key={g.key} g={g} name={names.get(g.items[0].attempt_id) ?? `#${g.items[0].attempt_id}`} />)}
          {!groups.length && <p className="muted">{eventsReady ? 'Chưa có cảnh báo.' : 'Đang tải…'}</p>}
        </div>
      </aside>
    </div>
  )
}
