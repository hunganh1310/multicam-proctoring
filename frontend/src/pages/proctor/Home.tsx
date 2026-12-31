import { FormEvent, useEffect, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { Notice } from '../../components/Notice'
import { api } from '../../lib/api'

interface Exam { id: number; title: string; duration_min: number; n_questions: number; n_candidates: number; require_side_camera: boolean; created_at: string }

export default function ProctorHome() {
  const nav = useNavigate()
  const [exams, setExams] = useState<Exam[]>() // undefined = chưa tải được
  const [loadErr, setLoadErr] = useState('')
  const [title, setTitle] = useState('')
  const [sys, setSys] = useState<any>()
  const [err, setErr] = useState('')

  const load = () => {
    setLoadErr('')
    return api<Exam[]>('/api/exams').then(setExams).catch((e) => setLoadErr(e.message))
  }
  useEffect(() => {
    void load()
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
      <div className="page-head"><h1>Ca thi</h1></div>
      <div className="panel">
        <form className="row" onSubmit={create}>
          <input name="title" autoComplete="off" aria-label="Tên ca thi mới" placeholder="Tên ca thi mới, vd. Giữa kỳ Toán rời rạc…" value={title} onChange={(e) => setTitle(e.target.value)} style={{ flex: 1, minWidth: 200 }} />
          <label className="row" style={{ margin: 0, gap: 6, fontWeight: 400 }}>
            <input type="number" name="duration" inputMode="numeric" aria-label="Thời lượng (phút)" min={1} value={duration} onChange={(e) => setDuration(Number(e.target.value))} style={{ width: 80 }} /> phút
          </label>
          <button type="submit" disabled={busy}>{busy ? 'Đang tạo…' : 'Tạo ca thi'}</button>
        </form>
        <Notice error={err} />
      </div>
      <div className="panel">
        {loadErr && (
          <div className="row" role="alert">
            <span className="error">Không tải được danh sách ca thi: {loadErr}</span>
            <button className="small ghost" onClick={() => void load()}>Thử lại</button>
          </div>
        )}
        {!exams && !loadErr && <p className="muted">Đang tải…</p>}
        {exams && !exams.length && <p className="muted">Chưa có ca thi. Tạo ca thi đầu tiên bằng biểu mẫu phía trên.</p>}
        {exams && exams.length > 0 && <div className="scroll-x"><table>
          <thead><tr><th>Tên</th><th>Thời lượng</th><th>Câu hỏi</th><th>Thí sinh</th><th>Camera phụ</th><th><span className="sr-only">Thao tác</span></th></tr></thead>
          <tbody>
            {exams.map((e) => (
              <tr key={e.id}>
                <td><Link to={`/proctor/exam/${e.id}`}><b>{e.title}</b></Link></td>
                <td>{e.duration_min} phút</td><td>{e.n_questions}</td><td>{e.n_candidates}</td>
                <td>{e.require_side_camera ? 'Bắt buộc' : 'Tùy chọn'}</td>
                <td><div className="row" style={{ gap: 6, justifyContent: 'flex-end', flexWrap: 'nowrap' }}>
                  <Link className="btn ghost small" to={`/proctor/exam/${e.id}`}>Sửa</Link><Link className="btn small" to={`/proctor/exam/${e.id}/monitor`}>Giám sát</Link>
                </div></td>
              </tr>
            ))}
          </tbody>
        </table></div>}
      </div>
    </div>
  )
}
