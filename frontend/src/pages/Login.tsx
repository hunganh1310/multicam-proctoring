import { FormEvent, useEffect, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { api, ApiError, setSession, User } from '../lib/api'

export default function Login() {
  const nav = useNavigate()
  const [username, setU] = useState('')
  const [password, setP] = useState('')
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState(false)
  const [lockUntil, setLockUntil] = useState(0) // bị giới hạn đăng nhập (429) tới thời điểm này
  const [now, setNow] = useState(Date.now())
  const waitS = Math.max(0, Math.ceil((lockUntil - now) / 1000))
  const [canRegister, setCanRegister] = useState(false)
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
      } else setErr(e.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="container" style={{ maxWidth: 400, paddingTop: '12vh' }}>
      <div className="panel">
        <h1>Đăng nhập</h1>
        <p className="muted">Hệ thống thi trực tuyến giám sát bằng nhiều camera</p>
        <form onSubmit={submit}>
          <div className="field"><label>Tên đăng nhập</label><input value={username} onChange={(e) => setU(e.target.value)} autoFocus /></div>
          <div className="field"><label>Mật khẩu</label><input type="password" value={password} onChange={(e) => setP(e.target.value)} /></div>
          {err && <p className="error">{err}{waitS > 0 && <> Vui lòng thử lại sau <b>{waitS}</b> giây.</>}</p>}
          <button disabled={busy || !username || waitS > 0} style={{ width: '100%' }}>Đăng nhập</button>
        </form>
        {canRegister && <p className="muted" style={{ marginTop: 12, textAlign: 'center' }}>Thí sinh chưa có tài khoản? <Link to="/register">Đăng ký</Link></p>}
      </div>
    </div>
  )
}
