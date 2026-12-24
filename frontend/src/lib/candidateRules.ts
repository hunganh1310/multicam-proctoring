// Quy tắc tài khoản thí sinh, khớp RegisterIn/CandidateIn/CandidateUpdate ở backend (schemas.py).
// Kiểm tra trước ở client vì lỗi 422 của backend là thông báo tiếng Anh. Mỗi hàm trả '' nếu hợp lệ.
const USERNAME_RE = /^[a-z0-9._-]{3,32}$/

export const cleanUsername = (s: string) => s.trim().toLowerCase()

export const usernameProblem = (s: string) =>
  USERNAME_RE.test(s) ? '' : 'Tên đăng nhập 3–32 ký tự: chữ thường không dấu, số, dấu . _ -'

export const passwordProblem = (s: string) =>
  s.length < 6 ? 'Mật khẩu tối thiểu 6 ký tự' : s.length > 128 ? 'Mật khẩu tối đa 128 ký tự' : ''

export const fullNameProblem = (s: string, required = true) =>
  required && !s.trim() ? 'Nhập họ tên' : s.trim().length > 128 ? 'Họ tên tối đa 128 ký tự' : ''

/** Giám thị tạo thí sinh: họ tên được để trống (giống backend). */
export const newCandidateProblem = (c: { username: string; password: string; full_name: string }) =>
  fullNameProblem(c.full_name, false) || usernameProblem(c.username) || passwordProblem(c.password)
