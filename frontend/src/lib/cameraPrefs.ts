// Lựa chọn camera của thí sinh cho từng lượt thi, lưu ở localStorage để tải lại trang (hoặc mở lại SEB)
// vẫn mở đúng thiết bị: webcam chính không bị mở nhầm sang webcam USB đang làm camera phụ.

/** Hướng dẫn đặt camera phụ, dùng chung cho điện thoại và webcam USB. */
export const SIDE_PLACEMENT = 'Đặt ở bên cạnh bạn, thấy rõ đầu, thân và hai tay.'

export type SideSource = 'phone' | 'usb'
export interface CameraPrefs { mainId?: string; source?: SideSource; sideId?: string }

const key = (attemptId: number) => `cam-prefs:${attemptId}`

export function loadCameraPrefs(attemptId: number): CameraPrefs {
  try { return JSON.parse(localStorage.getItem(key(attemptId)) ?? '{}') ?? {} } catch { return {} }
}

export function saveCameraPrefs(attemptId: number, patch: CameraPrefs) {
  try { localStorage.setItem(key(attemptId), JSON.stringify({ ...loadCameraPrefs(attemptId), ...patch })) } catch { /* không có localStorage: bỏ qua */ }
}

export const streamDeviceId = (s?: MediaStream) => s?.getVideoTracks()[0]?.getSettings().deviceId

export async function listCameras(): Promise<MediaDeviceInfo[]> {
  const all = await navigator.mediaDevices.enumerateDevices()
  return all.filter((d) => d.kind === 'videoinput')
}

export function cameraErrorMessage(e: any): string {
  switch (e?.name) {
    case 'NotAllowedError': return 'Trình duyệt chưa được cấp quyền camera.'
    case 'NotFoundError':
    case 'OverconstrainedError': return 'Không tìm thấy webcam này – hãy kiểm tra dây USB.'
    case 'NotReadableError': return 'Webcam đang được ứng dụng khác sử dụng, hoặc cổng/hub USB không đủ băng thông – hãy đóng ứng dụng khác hoặc cắm webcam sang cổng USB khác.'
    default: return e?.message ?? String(e)
  }
}
