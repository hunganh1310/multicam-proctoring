// Gọi REST API kèm JWT; lưu phiên đăng nhập trong localStorage.
export type Role = 'candidate' | 'proctor'
export interface User { id: number; username: string; full_name: string; role: Role; has_face: boolean }

const KEY = 'proctor.session'

export function getSession(): { token: string; user: User } | null {
  try {
    const raw = localStorage.getItem(KEY)
    return raw ? JSON.parse(raw) : null
  } catch {
    return null
  }
}
export function setSession(s: { token: string; user: User } | null) {
  try {
    if (s) localStorage.setItem(KEY, JSON.stringify(s))
    else localStorage.removeItem(KEY)
  } catch { /* chế độ riêng tư */ }
}
export const token = () => getSession()?.token ?? ''

export class ApiError extends Error {
  constructor(public status: number, message: string) { super(message) }
}

export async function api<T = any>(path: string, opts: RequestInit & { json?: unknown } = {}): Promise<T> {
  const headers: Record<string, string> = { ...(opts.headers as Record<string, string>) }
  const t = token()
  if (t) headers.Authorization = `Bearer ${t}`
  let body = opts.body
  if (opts.json !== undefined) {
    headers['Content-Type'] = 'application/json'
    body = JSON.stringify(opts.json)
  }
  const res = await fetch(path, { ...opts, headers, body })
  if (!res.ok) {
    let msg = res.statusText
    try {
      const j = await res.json()
      msg = typeof j.detail === 'string' ? j.detail : JSON.stringify(j.detail)
    } catch { /* không phải JSON */ }
    if (res.status === 401) setSession(null)
    throw new ApiError(res.status, msg)
  }
  return res.json()
}

export function uploadBlob<T = any>(path: string, blob: Blob, name = 'image.jpg') {
  const fd = new FormData()
  fd.append('file', blob, name)
  return api<T>(path, { method: 'POST', body: fd })
}

export const evidenceUrl = (rel: string) => `/api/files/evidence/${rel}?token=${encodeURIComponent(token())}`

export function wsUrl(path: string) {
  const proto = location.protocol === 'https:' ? 'wss' : 'ws'
  return `${proto}://${location.host}${path}`
}

export const EVENT_LABELS: Record<string, string> = {
  ABSENT: 'Vắng mặt',
  MULTI_PERSON: 'Người thứ hai',
  PHONE: 'Điện thoại',
  BOOK: 'Sách/tài liệu',
  LOOK_AWAY: 'Quay đầu/nhìn ra ngoài',
  HAND_NEAR_FACE: 'Tay lên tai/miệng',
  HANDS_OFF_DESK: 'Tay dưới gầm bàn',
  HOLDING_OBJECT: 'Cầm vật thể',
  IDENTITY_MISMATCH: 'Sai danh tính',
  TAB_SWITCH: 'Rời tab',
  FULLSCREEN_EXIT: 'Thoát toàn màn hình',
  CAMERA_LOST: 'Mất camera',
}

export const fmtTime = (ts: number) => new Date(ts * 1000).toLocaleTimeString('vi-VN')
