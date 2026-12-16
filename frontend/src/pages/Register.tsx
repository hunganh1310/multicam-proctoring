// Thí sinh tự đăng ký tài khoản (giám thị do quản trị tạo). Đăng ký xong được đăng nhập luôn.
import { FormEvent, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { api, ApiError, setSession, User } from '../lib/api'

const USERNAME_RE = /^[a-z0-9._-]{3,32}$/

export default function Register() {
  const nav = useNavigate()
  const [f, setF] = useState({ full_name: '', username: '', password: '', password2: '' })
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState(false)
  const set = (k: keyof typeof f) => (e: React.ChangeEvent<HTMLInputElement>) =>
    setF({ ...f, [k]: k === 'username' ? e.target.value.trim().toLowerCase() : e.target.value })

  const problem =
    !f.full_name.trim() ? 'Nhập họ tên' :
    !USERNAME_RE.test(f.username) ? 'Tên đăng nhập 3–32 ký tự: chữ thường không dấu, số, dấu . _ -' :
    f.password.length < 6 ? 'Mật khẩu tối thiểu 6 ký tự' :
    f.password !== f.password2 ? 'Mật khẩu nhập lại không khớp' : ''

  async function submit(e: FormEvent) {
    e.preventDefault()
    if (problem) { setErr(problem); return }
    setBusy(true); setErr('')
    try {
      const r = await api<{ token: string; user: User }>('/api/auth/register', {
        method: 'POST', json: { full_name: f.full_name.trim(), username: f.username, password: f.password },
      })
      setSession(r)
      nav('/candidate')
    } catch (ex: any) {
      if (ex instanceof ApiError && ex.status === 409) setErr('Tên đăng nhập đã có người dùng, hãy chọn tên khác')
      else if (ex instanceof ApiError && ex.status === 403) setErr('Hệ thống hiện không cho phép tự đăng ký. Liên hệ giám thị để được cấp tài khoản.')
      else setErr(ex.message)
    } finally { setBusy(false) }
  }

  return (
    <div className="container" style={{ maxWidth: 420, paddingTop: '10vh' }}>
      <div className="panel">
        <h1>Đăng ký tài khoản thí sinh</h1>
        <p className="muted">Sau khi đăng ký, giám thị cần thêm bạn vào ca thi thì bạn mới thấy bài thi.</p>
        <form onSubmit={submit}>
          <div className="field"><label>Họ và tên</label><input value={f.full_name} onChange={set('full_name')} autoFocus autoComplete="name" /></div>
          <div className="field"><label>Tên đăng nhập</label>
            <input value={f.username} onChange={set('username')} autoComplete="username" placeholder="vd. nguyenvana" spellCheck={false} />
          </div>
          <div className="field"><label>Mật khẩu</label><input type="password" value={f.password} onChange={set('password')} autoComplete="new-password" /></div>
          <div className="field"><label>Nhập lại mật khẩu</label><input type="password" value={f.password2} onChange={set('password2')} autoComplete="new-password" /></div>
          {err && <p className="error">{err}</p>}
          <button disabled={busy} style={{ width: '100%' }}>{busy ? 'Đang tạo tài khoản…' : 'Đăng ký'}</button>
        </form>
        <p className="muted" style={{ marginTop: 12, textAlign: 'center' }}>Đã có tài khoản? <Link to="/login">Đăng nhập</Link></p>
      </div>
    </div>
  )
}
