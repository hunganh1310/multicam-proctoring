import { FormEvent, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api, setSession, User } from '../lib/api'

export default function Login() {
  const nav = useNavigate()
  const [username, setU] = useState('')
  const [password, setP] = useState('')
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState(false)

  async function submit(e: FormEvent) {
    e.preventDefault()
    setBusy(true)
    setErr('')
    try {
      const r = await api<{ token: string; user: User }>('/api/auth/login', { method: 'POST', json: { username, password } })
      setSession(r)
      nav(r.user.role === 'proctor' ? '/proctor' : '/candidate')
    } catch (e: any) {
      setErr(e.message)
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
          {err && <p className="error">{err}</p>}
          <button disabled={busy || !username} style={{ width: '100%' }}>Đăng nhập</button>
        </form>
      </div>
    </div>
  )
}
