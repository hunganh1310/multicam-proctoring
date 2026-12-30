// Thí sinh tự đăng ký tài khoản (giám thị do quản trị tạo). Đăng ký xong được đăng nhập luôn.
import { FormEvent, useEffect, useRef, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { canAutoFocus, Field } from '../components/Field'
import { Notice } from '../components/Notice'
import { api, ApiError, setSession, User } from '../lib/api'
import { cleanUsername, fullNameProblem, passwordProblem, usernameProblem } from '../lib/candidateRules'

export default function Register() {
  const nav = useNavigate()
  const [f, setF] = useState({ full_name: '', username: '', password: '', password2: '' })
  const [tries, setTries] = useState(0) // đã bấm đăng ký ít nhất một lần thì mới hiện lỗi từng ô
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState(false)
  const formRef = useRef<HTMLFormElement>(null)
  const set = (k: keyof typeof f) => (e: React.ChangeEvent<HTMLInputElement>) =>
    setF({ ...f, [k]: k === 'username' ? cleanUsername(e.target.value) : e.target.value })

  const problems = {
    full_name: fullNameProblem(f.full_name), username: usernameProblem(f.username), password: passwordProblem(f.password),
    password2: f.password !== f.password2 ? 'Mật khẩu nhập lại không khớp' : '',
  }
  const show = tries > 0 ? problems : undefined
  useEffect(() => { if (tries) formRef.current?.querySelector<HTMLInputElement>('[aria-invalid="true"]')?.focus() }, [tries])

  async function submit(e: FormEvent) {
    e.preventDefault()
    setTries((n) => n + 1); setErr('')
    if (Object.values(problems).some(Boolean)) return
    setBusy(true)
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
    <main className="auth">
      <div>
        <h1>Đăng ký thí sinh</h1>
        <p className="muted">Sau khi đăng ký, giám thị cần thêm bạn vào ca thi thì bạn mới thấy bài thi.</p>
        <form ref={formRef} onSubmit={submit} noValidate>
          <Field label="Họ và tên" error={show?.full_name}>
            <input name="name" value={f.full_name} onChange={set('full_name')} autoFocus={canAutoFocus()} autoComplete="name" />
          </Field>
          <Field label="Tên đăng nhập" error={show?.username} hint="3–32 ký tự: chữ thường không dấu, số, dấu . _ -">
            <input name="username" value={f.username} onChange={set('username')} autoComplete="username" autoCapitalize="none" placeholder="vd. nguyenvana…" spellCheck={false} />
          </Field>
          <Field label="Mật khẩu" error={show?.password} hint="Từ 6 ký tự">
            <input name="new-password" type="password" value={f.password} onChange={set('password')} autoComplete="new-password" />
          </Field>
          <Field label="Nhập lại mật khẩu" error={show?.password2}>
            <input name="new-password-2" type="password" value={f.password2} onChange={set('password2')} autoComplete="new-password" />
          </Field>
          <Notice error={err} />
          <button className="wide" disabled={busy}>{busy ? 'Đang tạo tài khoản…' : 'Đăng ký'}</button>
        </form>
        <p className="muted" style={{ marginTop: 16 }}>Đã có tài khoản? <Link to="/login">Đăng nhập</Link></p>
      </div>
    </main>
  )
}
