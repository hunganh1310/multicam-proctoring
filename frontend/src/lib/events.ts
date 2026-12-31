// Danh sách sự kiện cho giám thị: mới nhất lên đầu, gộp các cảnh báo cùng loại xảy ra liên tiếp.

export interface ProctorEvent {
  id: number; attempt_id: number; type: string; label: string; severity: string; alert_ts: number
  cameras: string[]; confirmed_multi_view: boolean; evidence_image: string | null; status?: string
}

/** Các cảnh báo trùng (xem groupEvents). `items` mới trước cũ sau, không bao giờ rỗng. */
export interface EventGroup<T extends ProctorEvent> { key: string; items: T[] }

const GROUP_GAP_S = 60
const GROUP_SPAN_S = 300

/** Gộp cảnh báo cùng thí sinh, loại, camera và trạng thái duyệt, cách nhau ≤ GROUP_GAP_S, cả nhóm dài ≤ GROUP_SPAN_S.
 *  Xét từ cũ tới mới nên cảnh báo mới không làm các nhóm cũ bị chia lại. */
export function groupEvents<T extends ProctorEvent>(events: T[]): EventGroup<T>[] {
  const groups: EventGroup<T>[] = []
  const open = new Map<string, EventGroup<T>>()
  for (const e of [...events].sort((a, b) => a.alert_ts - b.alert_ts || a.id - b.id)) {
    // Vi phạm có thể thấy ở một hoặc hai góc: vẫn là một. Mất camera nào thì là việc riêng của camera đó.
    const k = [e.attempt_id, e.type, e.status ?? 'open', e.type === 'CAMERA_LOST' ? e.cameras.join() : ''].join(':')
    const g = open.get(k)
    if (g && e.alert_ts - g.items[0].alert_ts <= GROUP_GAP_S && e.alert_ts - g.items[g.items.length - 1].alert_ts <= GROUP_SPAN_S) {
      g.items.unshift(e)
      continue
    }
    const fresh = { key: String(e.id), items: [e] } // khoá = cảnh báo cũ nhất, không đổi khi nhóm có thêm cảnh báo
    open.set(k, fresh)
    groups.push(fresh)
  }
  return groups.sort((a, b) => b.items[0].alert_ts - a.items[0].alert_ts || b.items[0].id - a.items[0].id)
}

/** Thông điệp WS `alert` → cùng dạng với sự kiện từ API. */
export const eventFromAlert = (m: any): ProctorEvent => ({
  id: m.event_id, attempt_id: m.attempt_id, type: m.event_type, label: m.label, severity: m.severity, alert_ts: m.alert_ts,
  cameras: m.cameras ?? [], confirmed_multi_view: !!m.multi_view, evidence_image: m.evidence_image ?? null,
})
