// Gọi REST API kèm JWT; lưu phiên đăng nhập trong localStorage.
export type Role = 'candidate' | 'proctor'
export interface User { id: number; username: string; full_name: string; role: Role; has_face: boolean }
/** Thí sinh trong API quản lý của giám thị (`/api/candidates`). */
export interface Candidate extends User {
  created_at: string // ISO UTC
  n_exams: number; n_attempts: number; in_progress: boolean
}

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

// ---------------------------------------------------------------- địa chỉ backend
// VITE_API_BASE rỗng = cùng origin (dev qua proxy vite, hoặc backend phục vụ dist). Production (Vercel):
// trỏ tới domain API, mọi fetch/ảnh/WebSocket đều dựng từ đây.
export const API_BASE = (import.meta.env.VITE_API_BASE ?? '').trim().replace(/\/+$/, '')

/** URL tuyệt đối (hoặc tương đối nếu cùng origin) cho đường dẫn `/api/...`. */
export const apiUrl = (path: string) => `${API_BASE}${path}`

/** URL WebSocket cho đường dẫn `/ws/...` (http→ws, https→wss). */
export function wsUrl(path: string) {
  if (API_BASE) return API_BASE.replace(/^http(s?):\/\//i, (_m, s) => `ws${s}://`) + path
  const proto = location.protocol === 'https:' ? 'wss' : 'ws'
  return `${proto}://${location.host}${path}`
}

// ---------------------------------------------------------------- Safe Exam Browser
// SEB tự thêm header X-SafeExamBrowser-ConfigKeyHash. Dự phòng: gửi Config Key mà SEB tính cho URL trang
// hiện tại (JS API `SafeExamBrowser.security`) + URL trang; server kiểm sha256(page_url + config_key).
let sebCache: { url: string; key: string } | null = null

/** URL trang hiện tại, bỏ fragment. */
const pageUrl = () => location.href.split('#')[0]

/** Đang chạy trong SEB (có JS API) hay không. */
export const inSeb = () => !!(window as any).SafeExamBrowser?.security

async function sebHeaders(): Promise<Record<string, string>> {
  const sec = (window as any).SafeExamBrowser?.security
  if (!sec) return {}
  const url = pageUrl()
  if (sebCache?.url !== url) {
    // SPA đổi URL bằng history API: yêu cầu SEB tính lại key cho URL mới (nếu bản SEB hỗ trợ).
    if (typeof sec.updateKeys === 'function') {
      await new Promise<void>((resolve) => {
        let done = false
        const finish = () => { if (!done) { done = true; resolve() } }
        try { sec.updateKeys(finish) } catch { finish() }
        window.setTimeout(finish, 800)
      })
    }
    const key = typeof sec.configKey === 'string' ? sec.configKey : ''
    sebCache = key ? { url, key } : null
  }
  return sebCache ? { 'X-SEB-ConfigKey-JS': sebCache.key, 'X-SEB-Page-URL': url } : {}
}

type SebListener = () => void
const sebListeners = new Set<SebListener>()
/** Đăng ký nhận thông báo khi server trả 403 SEB_REQUIRED (App hiển thị trang hướng dẫn). */
export function onSebRequired(l: SebListener) { sebListeners.add(l); return () => { sebListeners.delete(l) } }

// ---------------------------------------------------------------- REST
/** Mã lỗi của server (409) → câu tiếng Việt; `ApiError.code` vẫn giữ mã gốc. */
const CODE_MESSAGES: Record<string, string> = {
  PAUSED: 'Bài thi đang tạm dừng.',
  TERMINATED: 'Bài thi đã bị giám thị dừng.',
  NOT_IN_PROGRESS: 'Thí sinh không còn đang làm bài.',
  ALREADY_PAUSED: 'Bài thi đã được tạm dừng từ trước.',
  NOT_PAUSED: 'Bài thi không còn tạm dừng.',
  ALREADY_ENDED: 'Bài thi đã kết thúc từ trước.',
}

export class ApiError extends Error {
  /** `detail` dạng chuỗi của FastAPI (vd `SEB_REQUIRED`, `CONSENT_REQUIRED`). */
  code: string
  constructor(public status: number, message: string, public retryAfter?: number) {
    super(CODE_MESSAGES[message] ?? message)
    this.code = message
  }
}

export async function api<T = any>(path: string, opts: RequestInit & { json?: unknown } = {}): Promise<T> {
  const res = await apiFetch(path, opts)
  return res.json()
}

/** fetch kèm JWT + header SEB; ném ApiError nếu lỗi. Trả Response để đọc header/blob. */
export async function apiFetch(path: string, opts: RequestInit & { json?: unknown } = {}): Promise<Response> {
  const headers: Record<string, string> = { ...(await sebHeaders()), ...(opts.headers as Record<string, string>) }
  const t = token()
  if (t) headers.Authorization = `Bearer ${t}`
  let body = opts.body
  if (opts.json !== undefined) {
    headers['Content-Type'] = 'application/json'
    body = JSON.stringify(opts.json)
  }
  let res: Response
  try {
    res = await fetch(apiUrl(path), { ...opts, headers, body })
  } catch {
    throw new ApiError(0, 'Không kết nối được máy chủ. Kiểm tra mạng rồi thử lại.')
  }
  if (!res.ok) {
    let msg = res.statusText
    try {
      const j = await res.json()
      if (typeof j.detail === 'string') msg = j.detail
      else if (Array.isArray(j.detail)) msg = j.detail.map((d: any) => d.msg ?? JSON.stringify(d)).join('; ')
      else msg = JSON.stringify(j.detail)
    } catch { /* không phải JSON */ }
    if (res.status === 401) setSession(null)
    const ra = Number(res.headers.get('Retry-After'))
    const err = new ApiError(res.status, msg, Number.isFinite(ra) && ra > 0 ? ra : undefined)
    if (res.status === 403 && msg === 'SEB_REQUIRED') sebListeners.forEach((l) => l())
    throw err
  }
  return res
}

export function uploadBlob<T = any>(path: string, blob: Blob, name = 'image.jpg') {
  const fd = new FormData()
  fd.append('file', blob, name)
  return api<T>(path, { method: 'POST', body: fd })
}

export const evidenceUrl = (rel: string) => apiUrl(`/api/files/evidence/${rel}?token=${encodeURIComponent(token())}`)
export const EVENT_LABELS: Record<string, string> = {
  ABSENT: 'Vắng mặt',
  FACE_HIDDEN: 'Không thấy mặt thí sinh',
  SIDE_NO_VIEW: 'Camera phụ không thấy thí sinh',
  MULTI_PERSON: 'Người thứ hai',
  PHONE: 'Điện thoại',
  BOOK: 'Sách/tài liệu',
  LOOK_AWAY: 'Quay đầu/liếc mắt ra ngoài lâu',
  LOOK_DOWN: 'Nhìn xuống dưới bàn/đùi lâu',
  GAZE_REPEATED: 'Liếc mắt ra ngoài lặp lại',
  IDENTITY_MISMATCH: 'Sai danh tính',
  TAB_SWITCH: 'Rời tab',
  FULLSCREEN_EXIT: 'Thoát toàn màn hình',
  CAMERA_LOST: 'Mất camera',
  LOUD_NOISE: 'Tiếng ồn lớn (tạm dừng bài thi)',
  LOUD_SPEECH: 'Nói to (nhắc chỉ đọc nhỏ)',
  OTHER_VOICE: 'Có giọng nói nhưng thí sinh không mấp máy miệng',
  MIC_LOST: 'Mất tín hiệu micro',
  // Luật đã bỏ: hệ thống không phát nữa, giữ nhãn để hiện các sự kiện cũ còn trong CSDL
  HAND_NEAR_FACE: 'Tay lên tai/miệng',
  HANDS_OFF_DESK: 'Tay dưới gầm bàn',
  HOLDING_OBJECT: 'Cầm vật thể',
}

const ATTEMPT_STATUS: Record<string, string> = {
  not_started: 'Chưa thi', pending: 'Chưa thi', checking: 'Đang kiểm tra', in_progress: 'Đang làm bài', submitted: 'Đã nộp',
}
/** Trạng thái lượt thi; bị giám thị dừng hẳn thì server cũng để `submitted` nên phải xét `terminated` trước. */
export const attemptStatus = (a: { status: string; terminated?: boolean }) =>
  a.terminated ? 'Đã bị dừng thi' : ATTEMPT_STATUS[a.status] ?? a.status

/** Tên hiển thị của camera trong danh sách camera của sự kiện. */
export const CAMERA_LABELS: Record<string, string> = { main: 'webcam', side: 'camera phụ', mic: 'micro' }
/** Tên camera phụ theo nguồn đang dùng (`side_source` trong status); chưa biết → "Camera phụ". */
export const sideLabel = (source?: string | null) => (source === 'usb' ? 'Webcam USB' : source === 'phone' ? 'Điện thoại' : 'Camera phụ')
export const camLabel = (cams: string[]) => cams.map((c) => CAMERA_LABELS[c] ?? c).join(', ')

const scoreFormat = new Intl.NumberFormat('vi-VN', { maximumFractionDigits: 2 })
/** Điểm bài thi theo cách viết tiếng Việt (8,5). */
export const fmtScore = (n: number) => scoreFormat.format(n)

export const fmtTime = (ts: number) => new Date(ts * 1000).toLocaleTimeString('vi-VN')
