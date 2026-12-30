import { FormEvent, useEffect, useRef, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { canAutoFocus, Field } from '../components/Field'
import { Notice } from '../components/Notice'
import { api, ApiError, setSession, User } from '../lib/api'

export default function Login() {
  const nav = useNavigate()
  const [username, setU] = useState('')
  const [password, setP] = useState('')
  const [missing, setMissing] = useState<{ username?: string; password?: string }>({})
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState(false)
  const [lockUntil, setLockUntil] = useState(0) // bị giới hạn đăng nhập (429) tới thời điểm này
  const [now, setNow] = useState(Date.now())
  const waitS = Math.max(0, Math.ceil((lockUntil - now) / 1000))
  const [canRegister, setCanRegister] = useState(false)
  const userRef = useRef<HTMLInputElement>(null)
  const passRef = useRef<HTMLInputElement>(null)
  useEffect(() => { api<{ allow_register?: boolean }>('/api/system/info').then((i) => setCanRegister(!!i.allow_register)).catch(() => undefined) }, [])

  useEffect(() => {
    if (!lockUntil) return
    const t = window.setInterval(() => {
      setNow(Date.now())
      if (Date.now() >= lockUntil) { setLockUntil(0); setErr('') }
    }, 500)
    return () => window.clearInterval(t)
  }, [lockUntil])

  async function submit(e: FormEvent) {
    e.preventDefault()
    const m = { username: username ? undefined : 'Nhập tên đăng nhập', password: password ? undefined : 'Nhập mật khẩu' }
    setMissing(m)
    if (m.username) { userRef.current?.focus(); return }
    if (m.password) { passRef.current?.focus(); return }
    setBusy(true)
    setErr('')
    try {
      const r = await api<{ token: string; user: User }>('/api/auth/login', { method: 'POST', json: { username, password } })
      setSession(r)
      nav(r.user.role === 'proctor' ? '/proctor' : '/candidate')
    } catch (e: any) {
      if (e instanceof ApiError && e.status === 429) {
        const secs = e.retryAfter ?? 60
        setLockUntil(Date.now() + secs * 1000)
        setNow(Date.now())
        setErr('Bạn đã nhập sai quá nhiều lần.')
      } else if (e instanceof ApiError && e.status === 401) {
        setErr('Sai tên đăng nhập hoặc mật khẩu')
        passRef.current?.focus()
      } else setErr(e.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <main className="auth">
      <div>
        <h1>Đăng nhập</h1>
        <p className="muted">Thi trực tuyến có giám sát bằng nhiều camera</p>
        <form onSubmit={submit} noValidate>
          <Field label="Tên đăng nhập" error={missing.username}>
            <input ref={userRef} name="username" autoComplete="username" autoCapitalize="none" spellCheck={false} value={username} onChange={(e) => setU(e.target.value)} autoFocus={canAutoFocus()} />
          </Field>
          <Field label="Mật khẩu" error={missing.password}>
            <input ref={passRef} name="password" type="password" autoComplete="current-password" value={password} onChange={(e) => setP(e.target.value)} />
          </Field>
          <Notice error={err} />
          {waitS > 0 && <p className="error num">Vui lòng thử lại sau <b>{waitS}</b> giây.</p>}
          <button className="wide" disabled={busy || waitS > 0}>{busy ? 'Đang đăng nhập…' : 'Đăng nhập'}</button>
        </form>
        {canRegister && <p className="muted" style={{ marginTop: 16 }}>Thí sinh chưa có tài khoản? <Link to="/register">Đăng ký</Link></p>}
      </div>
    </main>
  )
}
