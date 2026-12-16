import { FormEvent, useEffect, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { api } from '../../lib/api'

interface Exam { id: number; title: string; duration_min: number; n_questions: number; n_candidates: number; require_side_camera: boolean; created_at: string }

export default function ProctorHome() {
  const nav = useNavigate()
  const [exams, setExams] = useState<Exam[]>([])
  const [title, setTitle] = useState('')
  const [sys, setSys] = useState<any>()
  const [err, setErr] = useState('')

  useEffect(() => {
    api<Exam[]>('/api/exams').then(setExams).catch((e) => setErr(e.message))
    api('/api/system/info').then(setSys).catch(() => undefined)
  }, [])

  const [duration, setDuration] = useState(30)
  const [busy, setBusy] = useState(false)

  async function create(ev: FormEvent) {
    ev.preventDefault() // nút submit hoặc nhấn Enter trong ô tên đều tạo ca thi
    if (!title.trim()) { setErr('Nhập tên ca thi trước khi tạo'); return }
    if (!(duration >= 1)) { setErr('Thời lượng phải từ 1 phút'); return }
    setBusy(true); setErr('')
    try {
      const e = await api<Exam>('/api/exams', { method: 'POST', json: { title: title.trim(), duration_min: duration } })
      nav(`/proctor/exam/${e.id}`)
    } catch (ex: any) { setErr('Không tạo được ca thi: ' + ex.message) } finally { setBusy(false) }
  }

  return (
    <div>
      {sys && !sys.models_ready && (
        <div className="panel error">Mô hình CV chưa sẵn sàng{sys.models_error ? `: ${sys.models_error}` : ' (đang nạp…)'}. Chạy <code>python scripts/download_models.py</code>.</div>
      )}
      <div className="panel">
        <h1>Ca thi</h1>
        <form className="row" onSubmit={create} style={{ marginBottom: 12 }}>
          <input placeholder="Tên ca thi mới, vd. Giữa kỳ Toán rời rạc" value={title} onChange={(e) => setTitle(e.target.value)} style={{ flex: 1, minWidth: 200 }} />
          <label className="row" style={{ margin: 0, gap: 6 }}>
            <input type="number" min={1} value={duration} onChange={(e) => setDuration(Number(e.target.value))} style={{ width: 80 }} /> phút
          </label>
          <button type="submit" disabled={busy}>{busy ? 'Đang tạo…' : '+ Tạo ca thi'}</button>
        </form>
        {err && <p className="error">{err}</p>}
        <table>
          <thead><tr><th>Tên</th><th>Thời lượng</th><th>Câu hỏi</th><th>Thí sinh</th><th>Camera phụ</th><th></th></tr></thead>
          <tbody>
            {exams.map((e) => (
              <tr key={e.id}>
                <td><Link to={`/proctor/exam/${e.id}`}><b>{e.title}</b></Link></td>
                <td>{e.duration_min} phút</td><td>{e.n_questions}</td><td>{e.n_candidates}</td>
                <td>{e.require_side_camera ? 'Bắt buộc' : 'Tùy chọn'}</td>
                <td className="row"><Link to={`/proctor/exam/${e.id}`}>Sửa</Link><Link to={`/proctor/exam/${e.id}/monitor`}><button className="small">Giám sát</button></Link></td>
              </tr>
            ))}
            {!exams.length && <tr><td colSpan={6} className="muted">Chưa có ca thi.</td></tr>}
          </tbody>
        </table>
      </div>
    </div>
  )
}
