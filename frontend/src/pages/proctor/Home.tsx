import { useEffect, useState } from 'react'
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

  async function create() {
    try {
      const e = await api<Exam>('/api/exams', { method: 'POST', json: { title, duration_min: 30 } })
      nav(`/proctor/exam/${e.id}`)
    } catch (ex: any) { setErr(ex.message) }
  }

  return (
    <div>
      {sys && !sys.models_ready && (
        <div className="panel error">Mô hình CV chưa sẵn sàng{sys.models_error ? `: ${sys.models_error}` : ' (đang nạp…)'}. Chạy <code>python scripts/download_models.py</code>.</div>
      )}
      <div className="panel">
        <div className="row"><h1 style={{ marginRight: 'auto' }}>Ca thi</h1>
          <input placeholder="Tên ca thi mới" value={title} onChange={(e) => setTitle(e.target.value)} style={{ maxWidth: 280 }} />
          <button onClick={create} disabled={!title}>Tạo ca thi</button>
        </div>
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
