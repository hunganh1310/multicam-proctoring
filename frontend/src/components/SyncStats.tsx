// Chỉ số đồng bộ 2 camera + băng thông/bậc chất lượng mỗi camera (từ thông điệp `status` của server).
import { sideLabel } from '../lib/api'
import { TIERS } from '../lib/streamer'

const LOWEST_WIDTH = TIERS[TIERS.length - 1][0]

interface ClientStat { tier?: string | number; dropped?: number; kbps?: number; width?: number; quality?: number; hz?: number }

function isLowest(c: ClientStat, captureHz?: number) {
  if (typeof c.hz === 'number' && captureHz && c.hz < captureHz - 0.01) return true
  if (typeof c.width === 'number') return c.width <= LOWEST_WIDTH
  return typeof c.tier === 'string' && c.tier.startsWith(`${LOWEST_WIDTH}x`)
}

export function SyncStats({ st, compact }: { st: any; compact?: boolean }) {
  if (!st) return null
  const sync = st.sync ?? {}
  const tol: number | undefined = sync.tolerance_ms
  const skew: number | null | undefined = sync.median_skew_ms
  const skewBad = skew != null && tol != null && skew > tol
  const cs: Record<string, ClientStat> = st.client_stats ?? {}
  return (
    <div className="sync-line">
      <span className={'badge ' + (skew == null ? '' : skewBad ? 'high' : 'ok')}
        title={`Trung vị |ts camera phụ − ts webcam| của các cặp khung đã ghép; dung sai ${tol ?? '?'} ms`}>
        Lệch đồng bộ {skew == null ? '–' : `${Math.round(skew)} ms`}{!compact && tol != null ? ` / ${Math.round(tol)}` : ''}
      </span>
      {[['main', 'Webcam'], ['side', sideLabel(st.side_source)]].map(([cam, label]) => {
        const c = cs[cam]
        const kbps = st.kbps?.[cam]
        if (!c && kbps == null) return null
        const low = c ? isLowest(c, sync.capture_hz) : false
        const hzTxt = c?.hz != null && sync.capture_hz && c.hz < sync.capture_hz ? ` · ${c.hz} Hz` : ''
        return (
          <span key={cam} className={'badge ' + (low ? 'warn' : '')}
            title={`${label}: băng thông nhận ở server${c ? ', bậc chất lượng và số mốc chụp client đã bỏ' : ''}`}>
            {compact ? (cam === 'main' ? 'Chính' : 'Phụ') : label}: {kbps != null ? `${Math.round(kbps)} kbps` : '–'}
            {c && <> · {c.tier ?? '?'}{hzTxt} · bỏ {c.dropped ?? 0}</>}
            {low && ' (thấp nhất)'}
          </span>
        )
      })}
    </div>
  )
}
