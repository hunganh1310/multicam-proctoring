// Trạng thái tạm dừng bài thi dùng chung cho giám thị và thí sinh (xem "Tạm dừng / tiếp tục" trong protocol.md).

/** Thiết bị đang có tín hiệu; `side` = null khi ca thi không bắt buộc camera phụ và chưa từng nối. */
export type Devices = Partial<Record<'main' | 'side' | 'mic', boolean | null>>

export interface PauseLive {
  paused?: boolean; pause_count?: number; pause_reason?: string | null; pause_reasons?: string[]
  pause_manual?: boolean; paused_total_s?: number; devices?: Devices
}

export const PAUSE_LABELS: Record<string, string> = {
  PROCTOR: 'Giám thị tạm dừng',
  CAMERA_MAIN_LOST: 'Mất hình webcam',
  CAMERA_SIDE_LOST: 'Mất hình camera phụ',
  MIC_LOST: 'Mất tiếng micro',
  LOUD_NOISE: 'Tiếng ồn lớn',
}

const DEVICE_LIST = [
  { key: 'main', label: 'Webcam', reason: 'CAMERA_MAIN_LOST' },
  { key: 'side', label: 'Camera phụ', reason: 'CAMERA_SIDE_LOST' },
  { key: 'mic', label: 'Micro', reason: 'MIC_LOST' },
] as const

/** Mọi lý do của lần dừng hiện tại (API lượt thi chỉ có `pause_reason`, status/WS/info có đủ danh sách). */
export const pauseReasons = (st: PauseLive): string[] =>
  st.pause_reasons?.length ? st.pause_reasons : st.pause_reason ? [st.pause_reason] : []

/** Thông điệp WS `pause` / `resume` → các trường tạm dừng của status. */
export function pauseFromMessage(m: any): PauseLive {
  const paused = m.type === 'pause'
  return {
    paused, pause_count: m.pause_count, paused_total_s: m.paused_total_s,
    pause_reason: paused ? m.reason : null, pause_reasons: paused ? m.reasons ?? [m.reason] : [],
    pause_manual: paused && !!m.manual_resume,
  }
}

/** Thiết bị cần để ý trong lần dừng này: đang mất, hoặc đã mất làm bài thi dừng. `ok` undefined = chưa biết. */
export const pausedDevices = (reasons: string[], devices?: Devices) =>
  DEVICE_LIST.filter((d) => devices?.[d.key] === false || reasons.includes(d.reason))
    .map((d) => ({ key: d.key, label: d.label, ok: devices?.[d.key] ?? undefined }))
