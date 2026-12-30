// Tên cảnh báo kèm chấm màu theo mức độ; mức cũng có dạng chữ cho trình đọc màn hình.
import { EVENT_LABELS } from '../lib/api'

export const SEVERITY_LABEL: Record<string, string> = { high: 'cao', medium: 'trung bình', low: 'thấp' }

export function EventName({ e, count }: { e: { type: string; label: string; severity: string }; count?: number }) {
  const severity = SEVERITY_LABEL[e.severity] ?? e.severity
  return (
    <span className="event-name" title={`Mức ${severity}`}>
      <span className={'dot ' + e.severity} aria-hidden="true" />
      <span>{EVENT_LABELS[e.type] ?? e.label}{count !== undefined && count > 1 && ` ×${count}`}<span className="sr-only"> (mức {severity})</span></span>
    </span>
  )
}
