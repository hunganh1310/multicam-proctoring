// Giám thị: mức âm thanh micro của thí sinh.

export interface AudioLive {
  db?: number | null; speech?: boolean | null; vad_ratio?: number | null; noise_db?: number | null; speech_db?: number | null
  loud_db?: number | null; speech_loud_db?: number | null; receiving?: boolean; kbps?: number | null; vad?: string
}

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
