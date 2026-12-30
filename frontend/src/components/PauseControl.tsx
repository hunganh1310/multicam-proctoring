// Giám thị: tạm dừng / tiếp tục / kết thúc bài thi của một thí sinh. Bấm là gửi ngay, không hỏi lại.
import { useEffect, useRef, useState } from 'react'
import { api } from '../lib/api'
import { PAUSE_LABELS, pausedDevices, PauseLive, pauseReasons } from '../lib/pause'

type Action = 'pause' | 'resume' | 'terminate'
export interface PauseActions { busy: boolean; err: string; run: (action: Action) => void }

/** Sau khi gửi xong vẫn khoá nút một nhịp: cú bấm đúp không rơi vào nút vừa đổi chỗ (Tạm dừng → Tiếp tục). */
const LOCK_AFTER_MS = 600

/** `onChange`: trạng thái mới nhận từ server; null = không biết (lỗi, đã kết thúc), nơi gọi tự tải lại. */
export function usePauseActions(attemptId: number, onChange: (st: PauseLive | null) => void): PauseActions {
  const [busy, setBusy] = useState(false)
  const locked = useRef(false) // khoá ngay trong lúc bấm, không chờ vẽ lại
  const [err, setErr] = useState('')
  useEffect(() => {
    if (!err) return
    const t = window.setTimeout(() => setErr(''), 6000)
    return () => window.clearTimeout(t)
  }, [err])
  async function run(action: Action) {
    if (locked.current) return
    locked.current = true
    setBusy(true); setErr('')
    try {
      const r = await api(`/api/attempts/${attemptId}/${action}`, { method: 'POST' })
      onChange(action === 'terminate' ? null : {
        paused: r.paused, pause_count: r.pause_count, paused_total_s: r.paused_total_s,
        pause_reason: r.pause_reason, pause_reasons: r.pause_reason ? [r.pause_reason] : [], pause_manual: r.paused,
      })
    } catch (e: any) {
      setErr(e.message)
      onChange(null)
    } finally { window.setTimeout(() => { locked.current = false; setBusy(false) }, LOCK_AFTER_MS) }
  }
  return { busy, err, run }
}

/** Các nút, đặt trong một `.row`. "Kết thúc bài thi" chỉ có khi đang dừng và nằm ở đầu kia của hàng. */
export function PauseButtons({ st, actions, small }: { st: PauseLive; actions: PauseActions; small?: boolean }) {
  const { busy, run } = actions
  const cls = small ? ' small' : ''
  const pause = <button className={'ghost' + cls} disabled={busy} onClick={() => run('pause')}>Tạm dừng bài thi</button>
  if (!st.paused) return pause
  return (
    <>
      <button className={cls.trim() || undefined} disabled={busy} onClick={() => run('resume')}>Tiếp tục bài thi</button>
      {!st.pause_manual && pause}
      <button className={'ghost danger' + cls} style={{ marginLeft: 'auto' }} disabled={busy} onClick={() => run('terminate')}>Kết thúc bài thi</button>
    </>
  )
}

/** Lý do dừng, thiết bị đang mất / đã nối lại, số lần dừng. */
export function PauseStatus({ st, actions }: { st: PauseLive; actions: PauseActions }) {
  const reasons = pauseReasons(st)
  return (
    <div className="row pause-status">
      {st.paused && (
        <span className="badge paused">
          Đang tạm dừng: {reasons.map((r) => PAUSE_LABELS[r] ?? r).join(', ') || 'không rõ lý do'}
          {st.pause_manual ? '' : ' (tự tiếp tục khi yên lặng)'}
        </span>
      )}
      {st.paused && pausedDevices(reasons, st.devices).map((d) => d.ok !== undefined && (
        <span key={d.key} className={'badge ' + (d.ok ? 'ok' : 'high')}>{d.label}: {d.ok ? 'có tín hiệu' : 'mất tín hiệu'}</span>
      ))}
      {(st.pause_count ?? 0) > 0 && <span className="muted">đã dừng {st.pause_count} lần{st.paused_total_s ? `, ${Math.round(st.paused_total_s)} s` : ''}</span>}
      {actions.err && <span className="error" role="alert">{actions.err}</span>}
    </div>
  )
}
