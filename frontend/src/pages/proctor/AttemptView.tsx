import { useCallback, useEffect, useMemo, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { api, attemptStatus, camLabel, EVENT_LABELS, evidenceUrl, fmtTime, sideLabel } from '../../lib/api'
import { useProctorSocket } from '../../lib/proctorSocket'
import { ClipPlayer } from '../../components/ClipPlayer'
import { ImageView } from '../../components/VideoView'
import { SyncStats } from '../../components/SyncStats'
import { AudioLine } from '../../components/AudioStatus'
import { PauseButtons, PauseStatus, usePauseActions } from '../../components/PauseControl'
import { pauseFromMessage, PauseLive } from '../../lib/pause'
import { AlertLevel, StatusLight } from '../../components/StatusLight'

interface Ev {
  id: number; type: string; label: string; severity: string; score: number; start_ts: number; end_ts: number | null; alert_ts: number
  cameras: string[]; confirmed_multi_view: boolean; details: any; evidence_image: string | null; evidence_clip: string | null; evidence_audio?: string | null; status: string; review_note: string
}
interface Detail extends PauseLive {
  id: number; exam_id: number; exam_title: string; username: string; full_name: string; status: string; verified: boolean; verify_score: number | null
  alert_level: AlertLevel; score: number | null; started_at: string | null; submitted_at: string | null; events: Ev[]
  terminated?: boolean; terminate_reason?: string | null
}

const COLORS: Record<string, string> = { high: '#d92d3a', medium: '#e08a00', low: '#1f5eff' }
const STATUS_LABEL: Record<string, string> = { open: 'Chưa duyệt', confirmed: 'Gian lận', dismissed: 'Bác bỏ' }
const SEVERITY_LABEL: Record<string, string> = { high: 'Cao', medium: 'Trung bình', low: 'Thấp' }

export default function AttemptView() {
  const { id } = useParams()
  const attemptId = Number(id)
  const [d, setD] = useState<Detail>()
  const [sel, setSel] = useState<Ev>()
  const [live, setLive] = useState<any>()
  const [note, setNote] = useState('')
  const [filter, setFilter] = useState<'all' | 'open'>('all')

  const load = useCallback(() => api<Detail>(`/api/attempts/${attemptId}`).then((x) => {
    setD(x)
    setSel((s) => (s ? x.events.find((e) => e.id === s.id) ?? s : x.events[x.events.length - 1]))
  }).catch(() => undefined), [attemptId]) // mất mạng: tải lại khi WS nối lại
  const loadLive = useCallback(() => api(`/api/attempts/${attemptId}/live`).then((x) => setLive(x?.online ? x : undefined)).catch(() => undefined), [attemptId])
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
    else if (['alert', 'alert_end', 'evidence', 'review', 'attempt'].includes(m.type)) load()
  }, [attemptId, load, patchPause])
  const { frames, connected } = useProctorSocket([attemptId], [attemptId], onMessage)
  // Lúc mở trang và mỗi lần WS nối lại (có thể đã lỡ thông điệp)
  useEffect(() => { void load(); void loadLive() }, [load, loadLive, connected])

  useEffect(() => { setNote(sel?.review_note ?? '') }, [sel?.id]) // eslint-disable-line react-hooks/exhaustive-deps

  async function review(status: string) {
    if (!sel) return
    await api(`/api/events/${sel.id}`, { method: 'PATCH', json: { status, note } })
    load()
  }

  const events = useMemo(() => (d?.events ?? []).filter((e) => filter === 'all' || e.status === 'open'), [d, filter])
  const t0 = d?.events.length ? Math.min(...d.events.map((e) => e.start_ts)) : 0
  const t1 = d?.events.length ? Math.max(...d.events.map((e) => e.end_ts ?? e.alert_ts)) : 1
  const span = Math.max(1, t1 - t0)

  if (!d) return <p className="muted">Đang tải…</p>
  const pause: PauseLive | undefined = d.status !== 'in_progress' ? undefined : live?.paused !== undefined ? live : d
  return (
    <div>
      <div className="row" style={{ marginBottom: 12 }}>
        <Link to={`/proctor/exam/${d.exam_id}/monitor`}>← {d.exam_title}</Link>
        <h1 style={{ margin: 0 }}>{d.full_name || d.username}</h1>
        <span className={d.terminated ? 'badge high' : 'muted'}>{attemptStatus(d)}</span>
        <span className="muted">{d.terminate_reason ? `Lý do: ${d.terminate_reason} · ` : ''}{d.score != null ? `điểm ${d.score}` : ''}</span>
        <span className="spacer" />
        <StatusLight level={d.alert_level} />
      </div>

      <div className="grid grid-2">
        <div className="panel">
          <h2>Trực tiếp</h2>
          <div className="grid" style={{ gridTemplateColumns: '1fr 1fr', gap: 8 }}>
            <ImageView src={frames[attemptId]?.main} label="Webcam" />
            <ImageView src={frames[attemptId]?.side} label={sideLabel(live?.side_source)} />
          </div>
          {live && (
            <div className="muted" style={{ marginTop: 8 }}>
              FPS {live.fps?.main}/{live.fps?.side} · độ trễ xử lý {live.latency_ms} ms
              {live.skew?.side?.mean_abs_ms != null && <> · lệch đồng bộ TB {live.skew.side.mean_abs_ms.toFixed(0)} ms</>}
              {live.baseline?.yaw != null && <> · tư thế chuẩn yaw {live.baseline.yaw.toFixed(0)}° pitch {live.baseline.pitch.toFixed(0)}°</>}
              <SyncStats st={live} />
              <div style={{ marginTop: 4 }}><AudioLine audio={live.audio} /></div>
              <div className="row" style={{ marginTop: 4 }}>
                {Object.entries(live.live ?? {}).map(([k, v]) => <span key={k} className="badge medium">{EVENT_LABELS[k] ?? k} ({String(v)})</span>)}
              </div>
            </div>
          )}
          {pause ? (
            <div style={{ marginTop: 10 }}>
              <div className="row"><PauseButtons st={pause} actions={pauseActions} /></div>
              <PauseStatus st={pause} actions={pauseActions} />
            </div>
          ) : pauseActions.err && <p className="error">{pauseActions.err}</p>}
          <p className="muted">Xác thực: {d.verified ? 'đạt' : 'chưa'}{d.verify_score != null ? ` (cosine ${d.verify_score})` : ''}</p>
        </div>

        <div className="panel">
          <h2>Bằng chứng</h2>
          {sel ? (
            <>
              <div className="row" style={{ marginBottom: 8 }}>
                <span className={'badge ' + sel.severity}>{EVENT_LABELS[sel.type] ?? sel.label}</span>
                {sel.confirmed_multi_view && <span className="badge multi">Xác nhận 2 góc</span>}
                <span className="muted">{fmtTime(sel.start_ts)} → {sel.end_ts ? fmtTime(sel.end_ts) : '…'} · camera: {camLabel(sel.cameras) || '–'}</span>
              </div>
              {sel.evidence_clip ? <ClipPlayer key={sel.id} clip={sel.evidence_clip} audio={sel.evidence_audio} /> : (
                <>
                  {sel.evidence_image ? <img src={evidenceUrl(sel.evidence_image)} style={{ width: '100%', borderRadius: 8 }} alt="" /> : <p className="muted">Không có ảnh.</p>}
                  {sel.evidence_audio && (
                    <div className="row" style={{ marginTop: 4 }}>
                      <span className="muted" style={{ fontSize: 12 }}>Âm thanh</span>
                      <audio key={sel.evidence_audio} controls preload="metadata" src={evidenceUrl(sel.evidence_audio)} style={{ flex: 1, height: 32 }} />
                      <a href={evidenceUrl(sel.evidence_audio)} className="muted">Tải WAV</a>
                    </div>
                  )}
                </>
              )}
              <div className="field" style={{ marginTop: 8 }}><textarea placeholder="Ghi chú của giám thị" value={note} onChange={(e) => setNote(e.target.value)} /></div>
              <p className="muted" style={{ margin: '0 0 8px' }}>Trạng thái: {STATUS_LABEL[sel.status]}</p>
              <div className="row">
                <button className="danger" onClick={() => review('confirmed')}>Xác nhận gian lận</button>
                <button className="ghost" onClick={() => review('dismissed')}>Bác bỏ</button>
                {pause && <PauseButtons st={pause} actions={pauseActions} />}
              </div>
              {pause && <PauseStatus st={pause} actions={pauseActions} />}
            </>
          ) : <p className="muted">Chọn một sự kiện.</p>}
        </div>
      </div>

      <div className="panel">
        <div className="row"><h2 style={{ marginRight: 'auto' }}>Dòng thời gian sự kiện ({d.events.length})</h2>
          <select value={filter} onChange={(e) => setFilter(e.target.value as any)} style={{ maxWidth: 160 }}>
            <option value="all">Tất cả</option><option value="open">Chưa duyệt</option>
          </select>
        </div>
        <div className="timeline">
          {d.events.map((e) => (
            <div key={e.id} className="seg" title={`${EVENT_LABELS[e.type] ?? e.type} ${fmtTime(e.start_ts)}`} onClick={() => setSel(e)}
              style={{ left: `${((e.start_ts - t0) / span) * 100}%`, width: `${(((e.end_ts ?? e.alert_ts) - e.start_ts) / span) * 100}%`,
                background: COLORS[e.severity], outline: sel?.id === e.id ? '2px solid var(--text)' : undefined, opacity: e.status === 'dismissed' ? 0.3 : 0.85 }} />
          ))}
        </div>
        <table>
          <thead><tr><th>Thời điểm</th><th>Loại</th><th>Mức</th><th>Camera</th><th>Thời lượng</th><th>Trạng thái</th></tr></thead>
          <tbody>
            {events.map((e) => (
              <tr key={e.id} onClick={() => setSel(e)} style={{ cursor: 'pointer', background: sel?.id === e.id ? 'var(--bg)' : undefined }}>
                <td>{fmtTime(e.alert_ts)}</td>
                <td>{EVENT_LABELS[e.type] ?? e.label} {e.confirmed_multi_view && <span className="badge multi">2 góc</span>}</td>
                <td><span className={'badge ' + e.severity}>{SEVERITY_LABEL[e.severity] ?? e.severity}</span></td>
                <td>{camLabel(e.cameras)}{e.evidence_audio ? ' · có âm thanh' : ''}</td>
                <td>{e.end_ts ? `${(e.end_ts - e.start_ts).toFixed(1)} s` : '…'}</td>
                <td>{STATUS_LABEL[e.status]}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}
