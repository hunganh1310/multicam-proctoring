import { useCallback, useEffect, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { api, attemptStatus, camLabel, EVENT_LABELS, evidenceUrl, fmtTime } from '../../lib/api'
import { useProctorSocket } from '../../lib/proctorSocket'
import { ImageView } from '../../components/VideoView'
import { SyncStats } from '../../components/SyncStats'
import { AudioLine } from '../../components/AudioStatus'
import { PauseButtons, PauseStatus, usePauseActions } from '../../components/PauseControl'
import { pauseFromMessage, PauseLive } from '../../lib/pause'
import { AlertLevel, raiseLevel, StatusLight } from '../../components/StatusLight'

interface Attempt extends PauseLive { id: number; username: string; full_name: string; status: string; alert_level: AlertLevel; n_open_events: number; verified: boolean; score: number | null; terminated?: boolean }
const LEVEL_ORDER: Record<AlertLevel, number> = { red: 0, yellow: 1, green: 2 }
interface AlertMsg { attempt_id: number; event_id: number; event_type: string; label: string; severity: string; multi_view: boolean; tier: string; alert_ts: number; evidence_image?: string; cameras: string[] }

/** Nút tạm dừng/tiếp tục trong ô thí sinh; bấm trong khung này không mở trang chi tiết. */
function TilePause({ attemptId, st, onChange }: { attemptId: number; st: PauseLive; onChange: (st: PauseLive | null) => void }) {
  const actions = usePauseActions(attemptId, onChange)
  return (
    <div style={{ marginTop: 6, cursor: 'default' }} onClick={(e) => e.stopPropagation()}>
      <div className="row" style={{ gap: 6 }}><PauseButtons st={st} actions={actions} small /></div>
      <PauseStatus st={st} actions={actions} />
    </div>
  )
}

export default function Monitor() {
  const { id } = useParams()
  const examId = Number(id)
  const nav = useNavigate()
  const [attempts, setAttempts] = useState<Attempt[]>([])
  const [alerts, setAlerts] = useState<AlertMsg[]>([])
  const [status, setStatus] = useState<Record<number, any>>({})
  const [title, setTitle] = useState('')

  // Thí sinh có đèn đỏ lên đầu, rồi vàng, rồi xanh
  const load = useCallback(() => api<Attempt[]>(`/api/exams/${examId}/attempts`)
    .then((arr) => setAttempts([...arr].sort((a, b) => LEVEL_ORDER[a.alert_level] - LEVEL_ORDER[b.alert_level])))
    .catch(() => undefined), [examId]) // mất mạng: lần tải sau sẽ thử lại
  useEffect(() => {
    load()
    api(`/api/exams/${examId}`).then((e) => setTitle(e.title))
    const t = window.setInterval(load, 5000)
    return () => window.clearInterval(t)
  }, [examId, load])

  const patchPause = useCallback((attemptId: number, p: PauseLive) => {
    setStatus((s) => (s[attemptId] ? { ...s, [attemptId]: { ...s[attemptId], ...p } } : s))
    setAttempts((arr) => arr.map((x) => (x.id === attemptId ? { ...x, ...p } : x)))
  }, [])

  const onMessage = useCallback((m: any) => {
    if (m.exam_id !== examId) return
    if (m.type === 'alert') {
      setAlerts((a) => [m, ...a].slice(0, 200))
      setAttempts((arr) => arr.map((x) => (x.id === m.attempt_id ? { ...x, alert_level: raiseLevel(x.alert_level, m.severity), n_open_events: x.n_open_events + 1 } : x)))
    } else if (m.type === 'status') {
      setStatus((s) => ({ ...s, [m.attempt_id]: m }))
    } else if (m.type === 'pause' || m.type === 'resume') {
      patchPause(m.attempt_id, pauseFromMessage(m))
    } else if (m.type === 'attempt' || m.type === 'review') {
      load()
    }
  }, [examId, load, patchPause])

  const active = attempts.filter((a) => a.status !== 'submitted').map((a) => a.id)
  const { frames, connected } = useProctorSocket(active, [], onMessage)
  // Mất WS thì `status` là số liệu cũ: dùng danh sách lượt thi vẫn được tải lại mỗi 5 s
  const pauseOf = (a: Attempt): PauseLive => (connected && status[a.id]?.paused !== undefined ? status[a.id] : a)
  const waiting = attempts.filter((a) => a.status === 'in_progress' && pauseOf(a).paused && pauseOf(a).pause_manual)

  return (
    <div className="grid" style={{ gridTemplateColumns: 'minmax(0,1fr) 320px' }}>
      <div>
        <div className="row" style={{ marginBottom: 12 }}>
          <h1 style={{ marginRight: 'auto' }}>Giám sát: {title}</h1>
          <span className={'badge ' + (connected ? 'ok' : '')}>{connected ? 'Trực tuyến' : 'Mất kết nối'}</span>
          <Link to={`/proctor/exam/${examId}`}>Cấu hình</Link>
        </div>
        {waiting.length > 0 && (
          <div className="waiting-banner" role="status">
            <b>{waiting.length} thí sinh đang tạm dừng, chờ giám thị cho tiếp tục:</b> {waiting.map((a) => a.full_name || a.username).join(', ')}
          </div>
        )}
        <div className="grid grid-tiles">
          {attempts.map((a) => {
            const st = status[a.id]
            const pause = a.status === 'in_progress' ? pauseOf(a) : undefined
            return (
              <div key={a.id} className={'panel tile' + (pause?.paused ? (pause.pause_manual ? ' paused' : ' paused-auto') : '')} onClick={() => nav(`/proctor/attempt/${a.id}`)}>
                <div className="row" style={{ marginBottom: 6 }}>
                  <b>{a.full_name || a.username}</b>
                  <span className={a.terminated ? 'badge high' : 'muted'}>{attemptStatus(a)}</span>
                  <span className="spacer" />
                  <StatusLight level={a.alert_level} />
                </div>
                <div className="cams">
                  <ImageView src={frames[a.id]?.main} label="Chính" />
                  <ImageView src={frames[a.id]?.side} label="Phụ" />
                </div>
                <div className="row muted" style={{ marginTop: 6 }}>
                  {a.n_open_events > 0 && <span className="badge high">{a.n_open_events} chưa duyệt</span>}
                  {!a.verified && <span className="badge">Chưa xác thực</span>}
                  {st && Object.keys(st.live ?? {}).map((k) => <span key={k} className="badge medium">{EVENT_LABELS[k] ?? k}</span>)}
                  {st && <span>{st.fps?.main ?? 0}/{st.fps?.side ?? 0} fps</span>}
                </div>
                {pause && st?.audio && <div style={{ marginTop: 4, fontSize: 13 }}><AudioLine audio={st.audio} compact /></div>}
                {pause && <TilePause attemptId={a.id} st={pause} onChange={(p) => (p ? patchPause(a.id, p) : void load())} />}
                {st && <SyncStats st={st} compact />}
              </div>
            )
          })}
          {!attempts.length && <p className="muted">Chưa có thí sinh nào vào phòng.</p>}
        </div>
      </div>
      <div className="panel alert-feed">
        <h2>Cảnh báo thời gian thực</h2>
        {alerts.map((m, i) => {
          const a = attempts.find((x) => x.id === m.attempt_id)
          return (
            <div key={i} className="alert-item" onClick={() => nav(`/proctor/attempt/${m.attempt_id}`)} style={{ cursor: 'pointer' }}>
              <div className="row">
                <span className={'badge ' + m.severity}>{EVENT_LABELS[m.event_type] ?? m.label}</span>
                {m.multi_view && <span className="badge multi">2 góc</span>}
                {m.cameras?.includes('mic') && <span className="muted">{camLabel(m.cameras)}</span>}
                <span className="spacer" /><span className="muted">{fmtTime(m.alert_ts)}</span>
              </div>
              <div>{a?.full_name || a?.username || `#${m.attempt_id}`}</div>
              {m.evidence_image && <img src={evidenceUrl(m.evidence_image)} style={{ width: '100%', borderRadius: 6, marginTop: 4 }} alt="" />}
            </div>
          )
        })}
        {!alerts.length && <p className="muted">Chưa có cảnh báo.</p>}
      </div>
    </div>
  )
}
