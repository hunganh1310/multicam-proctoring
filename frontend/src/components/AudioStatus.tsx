// Giám thị: mức âm thanh micro của thí sinh, trạng thái tạm dừng và nút "Mở lại bài thi".
import { useState } from 'react'
import { api, EVENT_LABELS } from '../lib/api'

export interface AudioLive {
  db?: number | null; speech?: boolean | null; vad_ratio?: number | null; noise_db?: number | null; speech_db?: number | null
  loud_db?: number | null; speech_loud_db?: number | null; receiving?: boolean; kbps?: number | null; vad?: string
}
export interface PauseLive { paused?: boolean; pause_count?: number; pause_reason?: string | null; pause_manual?: boolean; paused_total_s?: number }

const fmtDb = (v?: number | null) => (v == null ? '–' : `${v.toFixed(0)} dB`)

/** Một dòng: micro (dB, giọng nói, ngưỡng). */
export function AudioLine({ audio, compact }: { audio?: AudioLive; compact?: boolean }) {
  if (!audio) return null
  if (!audio.receiving) return <span className="badge high">Không nhận âm thanh micro</span>
  const loud = audio.db != null && audio.loud_db != null && audio.db > audio.loud_db
  const voiceLoud = audio.speech && audio.db != null && audio.speech_loud_db != null && audio.db > audio.speech_loud_db
  return (
    <span className="row" style={{ gap: 6, display: 'inline-flex' }}>
      <span title="Mức âm thanh (dBFS RMS)">Micro {fmtDb(audio.db)}</span>
      {audio.speech === true && <span className={'badge ' + (voiceLoud ? 'medium' : 'low')}>{voiceLoud ? 'Nói to' : 'Có giọng nói'}</span>}
      {audio.speech === false && !compact && <span className="muted">im lặng</span>}
      {loud && <span className="badge high">Ồn</span>}
      {!compact && (
        <span className="muted">
          nền {fmtDb(audio.noise_db)} · giọng {fmtDb(audio.speech_db)} · ngưỡng ồn {fmtDb(audio.loud_db)}
          {audio.kbps != null && <> · {audio.kbps} kbps</>}{audio.vad && <> · VAD {audio.vad}</>}
        </span>
      )}
    </span>
  )
}

/** Huy hiệu tạm dừng + nút mở lại (gọi POST /api/attempts/{id}/resume). */
export function PauseControl({ attemptId, st, onDone }: { attemptId: number; st?: PauseLive; onDone?: () => void }) {
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  if (!st) return null
  async function resume(e: React.MouseEvent) {
    e.stopPropagation()
    setBusy(true); setErr('')
    try {
      await api(`/api/attempts/${attemptId}/resume`, { method: 'POST' })
      onDone?.()
    } catch (x: any) {
      setErr(x.code === 'NOT_PAUSED' ? 'Bài thi không còn tạm dừng' : x.code === 'NOT_IN_PROGRESS' ? 'Lượt thi không còn đang thi' : x.message)
    } finally { setBusy(false) }
  }
  return (
    <span className="row" style={{ gap: 6, display: 'inline-flex' }} onClick={(e) => e.stopPropagation()}>
      {st.paused && (
        <span className="badge paused">
          Tạm dừng{st.pause_reason ? ` – ${EVENT_LABELS[st.pause_reason] ?? st.pause_reason}` : ''}{st.pause_manual ? ' (chờ giám thị)' : ''}
        </span>
      )}
      {(st.pause_count ?? 0) > 0 && <span className="muted">đã dừng {st.pause_count} lần{st.paused_total_s ? `, ${Math.round(st.paused_total_s)} s` : ''}</span>}
      {st.paused && <button className={st.pause_manual ? 'small' : 'small ghost'} disabled={busy} onClick={resume}>Mở lại bài thi</button>}
      {err && <span className="error">{err}</span>}
    </span>
  )
}
