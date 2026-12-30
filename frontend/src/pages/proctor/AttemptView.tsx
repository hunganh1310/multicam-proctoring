import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link, useParams, useSearchParams } from 'react-router-dom'
import { api, attemptStatus, camLabel, EVENT_LABELS, evidenceUrl, fmtScore, fmtTime, sideLabel } from '../../lib/api'
import { groupEvents } from '../../lib/events'
import { useProctorSocket } from '../../lib/proctorSocket'
import { EventName, SEVERITY_LABEL } from '../../components/EventName'
import { Notice } from '../../components/Notice'
import { ClipPlayer } from '../../components/ClipPlayer'
import { LiveImage } from '../../components/LiveImage'
import { NetBadge, worstNet } from '../../components/NetBadge'
import { SyncStats } from '../../components/SyncStats'
import { AudioLine } from '../../components/AudioStatus'
import { PauseButtons, PauseStatus, usePauseActions } from '../../components/PauseControl'
import { pauseFromMessage, PauseLive } from '../../lib/pause'
import { AlertLevel, StatusLight } from '../../components/StatusLight'

interface Ev {
  id: number; attempt_id: number; type: string; label: string; severity: string; score: number; start_ts: number; end_ts: number | null; alert_ts: number
  cameras: string[]; confirmed_multi_view: boolean; details: any; evidence_image: string | null; evidence_clip: string | null; evidence_audio?: string | null; status: string; review_note: string
}
interface Detail extends PauseLive {
  id: number; exam_id: number; exam_title: string; username: string; full_name: string; status: string; verified: boolean; verify_score: number | null
  alert_level: AlertLevel; score: number | null; started_at: string | null; submitted_at: string | null; events: Ev[]
  terminated?: boolean; terminate_reason?: string | null
}

const STATUS_LABEL: Record<string, string> = { open: 'Chưa duyệt', confirmed: 'Gian lận', dismissed: 'Bác bỏ' }

export default function AttemptView() {
  const { id } = useParams()
  const attemptId = Number(id)
  const [params, setParams] = useSearchParams() // ?event=<id>&filter=open: tải lại trang hoặc gửi link vẫn đúng chỗ
  const [d, setD] = useState<Detail>()
  const [loadErr, setLoadErr] = useState('')
  const [sel, setSel] = useState<Ev>()
  const [live, setLive] = useState<any>()
  /** Ghi chú đang viết dở của từng sự kiện: chọn sự kiện khác rồi quay lại vẫn còn */
  const [drafts, setDrafts] = useState<Record<number, string>>({})
  const filter = params.get('filter') === 'open' ? 'open' : 'all'
  const setParam = (key: string, value: string | null) => setParams((p) => { if (value) p.set(key, value); else p.delete(key); return p }, { replace: true })
  const firstEvent = useRef(Number(params.get('event')))
  /** Đoạn video chỉ tải khi giám thị bấm phát (mỗi đoạn vài chục ảnh) */
  const [playing, setPlaying] = useState(false)
  /** Nhóm sự kiện đang mở rộng trong nhật ký */
  const [expanded, setExpanded] = useState<Set<string>>(new Set())
  /** Các cảnh báo trùng sẽ được duyệt cùng, chốt lúc giám thị đánh dấu (cảnh báo tới sau không tự thêm vào) */
  const [bulk, setBulk] = useState<number[]>()
  const [saving, setSaving] = useState(false)
  const [reviewErr, setReviewErr] = useState('')

  const load = useCallback(() => api<Detail>(`/api/attempts/${attemptId}`).then((x) => {
    setD(x); setLoadErr('')
    setSel((s) => (s ? x.events.find((e) => e.id === s.id) ?? s
      : x.events.find((e) => e.id === firstEvent.current) ?? [...x.events].sort((a, b) => b.alert_ts - a.alert_ts)[0]))
  }).catch((e) => setLoadErr(e.message)), [attemptId]) // chỉ hiện lỗi khi chưa có gì để xem; mất mạng thì tải lại khi WS nối lại
  const loadLive = useCallback(() => api(`/api/attempts/${attemptId}/live`).then((x) => setLive(x?.online ? x : undefined)).catch(() => undefined), [attemptId])
  // Nhiều thông điệp tới dồn dập (sau khi mạng thông lại) chỉ tải lại một lần
  const reloadTimer = useRef<number>()
  const loadSoon = useCallback(() => {
    window.clearTimeout(reloadTimer.current)
    reloadTimer.current = window.setTimeout(load, 300)
  }, [load])
  useEffect(() => () => window.clearTimeout(reloadTimer.current), [])
  const patchPause = useCallback((p: PauseLive) => {
    setLive((cur: any) => cur && { ...cur, ...p })
    setD((cur) => cur && { ...cur, ...p })
  }, [])
  // Một bộ trạng thái nút cho cả hai chỗ trên trang (khung Trực tiếp và khung Bằng chứng)
  const pauseActions = usePauseActions(attemptId, (p) => { if (p) patchPause(p); else { void load(); void loadLive() } })

  const onMessage = useCallback((m: any) => {
    if (m.attempt_id !== attemptId) return
    if (m.type === 'status') setLive(m)
    else if (m.type === 'pause' || m.type === 'resume') {
      patchPause(pauseFromMessage(m))
    }
    else if (['alert', 'alert_end', 'evidence', 'review', 'attempt'].includes(m.type)) loadSoon()
  }, [attemptId, loadSoon, patchPause])
  const { frames, connected } = useProctorSocket([attemptId], [attemptId], onMessage)
  // Lúc mở trang và mỗi lần WS nối lại (có thể đã lỡ thông điệp)
  useEffect(() => { void load(); void loadLive() }, [load, loadLive, connected])

  useEffect(() => { setPlaying(false); setReviewErr(''); setBulk(undefined) }, [sel?.id])
  const note = sel ? drafts[sel.id] ?? sel.review_note ?? '' : ''

  const groups = useMemo(() => groupEvents((d?.events ?? []).filter((e) => filter === 'all' || e.status === 'open')), [d, filter])
  // Các cảnh báo trùng với sự kiện đang chọn mà chưa duyệt
  const siblings = useMemo(() => (groups.find((g) => g.items.some((e) => e.id === sel?.id))?.items ?? [])
    .filter((e) => e.id !== sel?.id && e.status === 'open'), [groups, sel?.id])

  async function review(status: string) {
    if (!sel || saving) return
    setReviewErr('')
    setSaving(true)
    try {
      for (const id of [sel.id, ...(bulk ?? [])]) {
        await api(`/api/events/${id}`, { method: 'PATCH', json: { status, note } })
      }
      setBulk(undefined)
      setDrafts(({ [sel.id]: _saved, ...rest }) => rest)
    } catch (e: any) { setReviewErr(e.message) }
    await load()
    setSaving(false)
  }

  if (!d) {
    return loadErr ? (
      <div className="row" role="alert">
        <span className="error">Không tải được lượt thi: {loadErr}</span>
        <button className="small ghost" onClick={() => void load()}>Thử lại</button>
      </div>
    ) : <p className="muted">Đang tải…</p>
  }
  const pause: PauseLive | undefined = d.status !== 'in_progress' ? undefined : live?.paused !== undefined ? live : d
  const net = live && connected ? worstNet(live.net) : undefined
  const pick = (e: Ev) => { setSel(e); setParam('event', String(e.id)) }
  const row = (e: Ev, extra?: JSX.Element, child = false) => (
    <div key={e.id} className={'log-row' + (e.status === 'dismissed' ? ' dismissed' : '') + (child ? ' child' : '')}>
      <button className="log-main" aria-current={sel?.id === e.id ? 'true' : undefined} onClick={() => pick(e)}>
        <span className="muted num">{fmtTime(e.alert_ts)}</span>
        <EventName e={e} />
        {e.status !== 'open' && <span className="muted">{STATUS_LABEL[e.status]}</span>}
      </button>
      {extra}
    </div>
  )
  return (
    <div>
      <Link className="muted" to={`/proctor/exam/${d.exam_id}/monitor`}><span aria-hidden="true">← </span>{d.exam_title}</Link>
      <div className="page-head">
        <h1>{d.full_name || d.username}</h1>
        <span className={d.terminated ? 'badge high' : 'muted'}>{attemptStatus(d)}</span>
        {(d.terminate_reason || d.score != null) && (
          <span className="muted">{[d.terminate_reason && `Lý do: ${d.terminate_reason}`, d.score != null && `điểm ${fmtScore(d.score)}`].filter(Boolean).join(' · ')}</span>
        )}
        <span className="spacer" />
        {!connected && <span className="badge high" role="status">Mất kết nối, đang nối lại…</span>}
        <StatusLight level={d.alert_level} />
      </div>

      <div className="with-side">
        <div>
          {d.status !== 'submitted' && (
            <div className="panel">
              <div className="panel-head">
                <h2>Trực tiếp</h2>
                {net && <NetBadge net={net} />}
                {Object.keys(live?.live ?? {}).map((k) => <span key={k} className="badge medium">{EVENT_LABELS[k] ?? k}</span>)}
                <span className="spacer" />
                {pause && <PauseButtons st={pause} actions={pauseActions} />}
              </div>
              <div className="pair">
                <LiveImage frames={frames} attemptId={attemptId} cam="main" label="Webcam" net={connected ? live?.net?.main?.state : undefined} />
                <LiveImage frames={frames} attemptId={attemptId} cam="side" label={sideLabel(live?.side_source)} net={connected ? live?.net?.side?.state : undefined} />
              </div>
              {pause ? <PauseStatus st={pause} actions={pauseActions} /> : pauseActions.err && <p className="error">{pauseActions.err}</p>}
              {live && (
                <details className="tech">
                  <summary>Chi tiết kỹ thuật</summary>
                  <div className="muted num">
                    FPS {live.fps?.main}/{live.fps?.side} · hình tới sau {live.net?.main?.delay_ms ?? '–'}/{live.net?.side?.delay_ms ?? '–'} ms · độ trễ xử lý {live.latency_ms} ms
                    {live.baseline?.yaw != null && <> · tư thế chuẩn yaw {live.baseline.yaw.toFixed(0)}° pitch {live.baseline.pitch.toFixed(0)}°</>}
                    <SyncStats st={live} />
                    <div style={{ marginTop: 4 }}><AudioLine audio={live.audio} /></div>
                    <div style={{ marginTop: 4 }}>Xác thực khuôn mặt: {d.verified ? 'đạt' : 'chưa'}{d.verify_score != null ? ` (cosine ${d.verify_score})` : ''}</div>
                  </div>
                </details>
              )}
            </div>
          )}

          <div className="panel">
            <h2>Bằng chứng</h2>
            {sel ? (
              <>
                <div className="row" style={{ marginBottom: 10 }}>
                  <EventName e={sel} />
                  {sel.confirmed_multi_view && <span className="badge multi">Xác nhận 2 góc</span>}
                  <span className="muted num">
                    {fmtTime(sel.start_ts)}{sel.end_ts && sel.end_ts - sel.start_ts >= 1 ? `, kéo dài ${Math.round(sel.end_ts - sel.start_ts)} s` : ''}
                    {sel.cameras.length > 0 && ` · ${camLabel(sel.cameras)}`} · mức {SEVERITY_LABEL[sel.severity] ?? sel.severity} · {STATUS_LABEL[sel.status].toLowerCase()}
                  </span>
                </div>
                {playing && sel.evidence_clip ? <ClipPlayer key={sel.id} clip={sel.evidence_clip} audio={sel.evidence_audio} /> : (
                  <>
                    {sel.evidence_image ? <img src={evidenceUrl(sel.evidence_image)} className="evidence-img" alt={`Ảnh bằng chứng: ${EVENT_LABELS[sel.type] ?? sel.label}`} /> : <p className="muted">Không có ảnh.</p>}
                    {sel.evidence_clip ? <button className="ghost small" onClick={() => setPlaying(true)}><span aria-hidden="true">▶</span> Xem đoạn video{sel.evidence_audio ? ' và âm thanh' : ''}</button> : sel.evidence_audio && (
                      <div className="row" style={{ marginTop: 4 }}>
                        <span className="muted" style={{ fontSize: 12 }}>Âm thanh</span>
                        <audio key={sel.evidence_audio} aria-label="Âm thanh bằng chứng" controls preload="none" src={evidenceUrl(sel.evidence_audio)} style={{ flex: 1, height: 32 }} />
                        <a href={evidenceUrl(sel.evidence_audio)} className="muted">Tải WAV</a>
                      </div>
                    )}
                  </>
                )}
                <div className="field" style={{ marginTop: 12 }}><textarea name="note" aria-label="Ghi chú của giám thị" placeholder="Ghi chú của giám thị…" value={note} onChange={(e) => setDrafts((all) => ({ ...all, [sel.id]: e.target.value }))} /></div>
                <div className="row">
                  <button className="danger" disabled={saving} onClick={() => review('confirmed')}>Xác nhận gian lận</button>
                  <button className="ghost" disabled={saving} onClick={() => review('dismissed')}>Bác bỏ</button>
                  {(bulk || siblings.length > 0) && (
                    <label className="option" style={{ margin: 0 }}>
                      <input type="checkbox" checked={!!bulk} disabled={saving} onChange={(e) => setBulk(e.target.checked ? siblings.map((s) => s.id) : undefined)} /> Áp dụng cho cả {bulk?.length ?? siblings.length} cảnh báo trùng
                    </label>
                  )}
                </div>
                <Notice error={reviewErr} />
              </>
            ) : <p className="muted">Chưa có sự kiện nào.</p>}
          </div>
        </div>

        <aside className="panel log-panel">
          <div className="panel-head">
            <h2>Nhật ký <span className="muted num">{d.events.length}</span></h2>
            <span className="spacer" />
            <select aria-label="Lọc sự kiện" value={filter} onChange={(e) => setParam('filter', e.target.value === 'open' ? 'open' : null)} style={{ width: 'auto' }}>
              <option value="all">Tất cả</option><option value="open">Chưa duyệt</option>
            </select>
          </div>
          <div className="log-list">
            {groups.map((g) => {
              if (g.items.length === 1) return row(g.items[0])
              const isOpen = expanded.has(g.key)
              const toggle = () => setExpanded((cur) => { const n = new Set(cur); if (!n.delete(g.key)) n.add(g.key); return n })
              return (
                <div key={g.key}>
                  {row(g.items[0], (
                    <button className="link num" aria-expanded={isOpen} aria-label={`${g.items.length} cảnh báo trùng`} onClick={toggle}>×{g.items.length} {isOpen ? '▴' : '▾'}</button>
                  ))}
                  {isOpen && g.items.slice(1).map((e) => row(e, undefined, true))}
                </div>
              )
            })}
            {!groups.length && <p className="muted">Chưa có sự kiện nào.</p>}
          </div>
        </aside>
      </div>
    </div>
  )
}
