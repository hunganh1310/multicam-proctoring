import { useEffect, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { api, uploadBlob, User } from '../../lib/api'

interface Question { id?: number; text: string; options: string[]; correct_index: number }
interface Exam {
  id: number; title: string; description: string; duration_min: number; require_side_camera: boolean; record_raw: boolean
  shuffle_questions: boolean; questions: Question[]; candidate_ids: number[]
}

export default function ExamEdit() {
  const { id } = useParams()
  const examId = Number(id)
  const nav = useNavigate()
  const [exam, setExam] = useState<Exam>()
  const [qs, setQs] = useState<Question[]>([])
  const [cands, setCands] = useState<User[]>([])
  const [selected, setSelected] = useState<Set<number>>(new Set())
  const [newC, setNewC] = useState({ username: '', password: '', full_name: '' })
  const [msg, setMsg] = useState('')
  const [err, setErr] = useState('')

  const load = async () => {
    const e = await api<Exam>(`/api/exams/${examId}`)
    setExam(e); setQs(e.questions); setSelected(new Set(e.candidate_ids))
    setCands(await api<User[]>('/api/candidates'))
  }
  useEffect(() => { load().catch((e) => setErr(e.message)) }, [examId]) // eslint-disable-line react-hooks/exhaustive-deps

  const flash = (m: string) => { setMsg(m); setErr(''); window.setTimeout(() => setMsg(''), 2500) }
  const fail = (e: any) => setErr(e.message)

  async function saveInfo() {
    if (!exam) return
    const { title, description, duration_min, require_side_camera, record_raw, shuffle_questions } = exam
    await api(`/api/exams/${examId}`, { method: 'PUT', json: { title, description, duration_min, require_side_camera, record_raw, shuffle_questions } }).then(() => flash('Đã lưu thông tin')).catch(fail)
  }
  async function saveQuestions() {
    await api(`/api/exams/${examId}/questions`, { method: 'PUT', json: qs.map(({ text, options, correct_index }) => ({ text, options: options.filter((o) => o.trim()), correct_index })) })
      .then((r) => { setQs(r); flash('Đã lưu câu hỏi') }).catch(fail)
  }
  async function importFile(f: File) {
    await uploadBlob(`/api/exams/${examId}/questions/import`, f, f.name).then((r) => { setQs(r); flash(`Đã nhập, tổng ${r.length} câu`) }).catch(fail)
  }
  async function saveCandidates() {
    await api(`/api/exams/${examId}/candidates`, { method: 'PUT', json: [...selected] }).then(() => flash('Đã cập nhật danh sách thí sinh')).catch(fail)
  }
  async function addCandidate() {
    await api<User>('/api/candidates', { method: 'POST', json: newC }).then((u) => {
      setCands((c) => [...c, u]); setSelected((s) => new Set(s).add(u.id)); setNewC({ username: '', password: '', full_name: '' })
    }).catch(fail)
  }
  async function uploadPhoto(uid: number, f: File) {
    await uploadBlob<User>(`/api/candidates/${uid}/photo`, f, f.name).then((u) => { setCands((c) => c.map((x) => (x.id === uid ? u : x))); flash('Đã đăng ký ảnh khuôn mặt') }).catch(fail)
  }
  async function remove() {
    if (!confirm('Xóa ca thi này cùng toàn bộ bài làm và sự kiện?')) return
    await api(`/api/exams/${examId}`, { method: 'DELETE' }).then(() => nav('/proctor')).catch(fail)
  }

  if (!exam) return <p className="muted">{err || 'Đang tải…'}</p>
  const setQ = (i: number, patch: Partial<Question>) => setQs((arr) => arr.map((q, j) => (j === i ? { ...q, ...patch } : q)))

  return (
    <div>
      <div className="row" style={{ marginBottom: 12 }}>
        <h1 style={{ marginRight: 'auto' }}>{exam.title}</h1>
        <Link to={`/proctor/exam/${examId}/monitor`}><button>Mở màn hình giám sát</button></Link>
        <button className="danger" onClick={remove}>Xóa</button>
      </div>
      {msg && <p className="success">{msg}</p>}
      {err && <p className="error">{err}</p>}

      <div className="panel">
        <h2>Thông tin ca thi</h2>
        <div className="grid grid-2">
          <div className="field"><label>Tên</label><input value={exam.title} onChange={(e) => setExam({ ...exam, title: e.target.value })} /></div>
          <div className="field"><label>Thời lượng (phút)</label><input type="number" value={exam.duration_min} onChange={(e) => setExam({ ...exam, duration_min: Number(e.target.value) })} /></div>
        </div>
        <div className="field"><label>Mô tả</label><textarea value={exam.description} onChange={(e) => setExam({ ...exam, description: e.target.value })} /></div>
        <div className="row">
          <label className="option"><input type="checkbox" checked={exam.require_side_camera} onChange={(e) => setExam({ ...exam, require_side_camera: e.target.checked })} /> Bắt buộc camera điện thoại</label>
          <label className="option"><input type="checkbox" checked={exam.shuffle_questions} onChange={(e) => setExam({ ...exam, shuffle_questions: e.target.checked })} /> Xáo trộn câu hỏi</label>
          <label className="option"><input type="checkbox" checked={exam.record_raw} onChange={(e) => setExam({ ...exam, record_raw: e.target.checked })} /> Ghi toàn bộ khung hình (thu dữ liệu đánh giá)</label>
          <span className="spacer" /><button onClick={saveInfo}>Lưu</button>
        </div>
      </div>

      <div className="panel">
        <div className="row"><h2 style={{ marginRight: 'auto' }}>Câu hỏi ({qs.length})</h2>
          <label className="btn ghost" style={{ margin: 0, color: 'var(--primary)', background: 'transparent' }}>
            Nhập từ file JSON/CSV<input type="file" accept=".json,.csv" hidden onChange={(e) => e.target.files?.[0] && importFile(e.target.files[0])} />
          </label>
          <button className="ghost" onClick={() => setQs([...qs, { text: '', options: ['', '', '', ''], correct_index: 0 }])}>+ Thêm câu</button>
          <button onClick={saveQuestions}>Lưu câu hỏi</button>
        </div>
        <p className="muted">CSV: <code>câu hỏi,A,B,C,D,đáp án(A-D)</code>. JSON: <code>[{'{'}"text","options":[...],"correct_index"{'}'}]</code></p>
        {qs.map((q, i) => (
          <div key={i} className="question">
            <div className="row"><b>Câu {i + 1}</b><span className="spacer" /><button className="small ghost" onClick={() => setQs(qs.filter((_, j) => j !== i))}>Xóa</button></div>
            <textarea value={q.text} onChange={(e) => setQ(i, { text: e.target.value })} placeholder="Nội dung câu hỏi" />
            {q.options.map((o, j) => (
              <div key={j} className="option">
                <input type="radio" checked={q.correct_index === j} onChange={() => setQ(i, { correct_index: j })} title="Đáp án đúng" />
                <input value={o} onChange={(e) => setQ(i, { options: q.options.map((x, k) => (k === j ? e.target.value : x)) })} placeholder={`Phương án ${String.fromCharCode(65 + j)}`} />
              </div>
            ))}
          </div>
        ))}
      </div>

      <div className="panel">
        <div className="row"><h2 style={{ marginRight: 'auto' }}>Thí sinh ({selected.size})</h2><button onClick={saveCandidates}>Lưu danh sách</button></div>
        <table>
          <thead><tr><th></th><th>Tài khoản</th><th>Họ tên</th><th>Ảnh tham chiếu</th></tr></thead>
          <tbody>
            {cands.map((c) => (
              <tr key={c.id}>
                <td><input type="checkbox" style={{ width: 'auto' }} checked={selected.has(c.id)} onChange={(e) => {
                  const s = new Set(selected); e.target.checked ? s.add(c.id) : s.delete(c.id); setSelected(s)
                }} /></td>
                <td>{c.username}</td><td>{c.full_name}</td>
                <td className="row">{c.has_face ? <span className="badge ok">Đã có</span> : <span className="badge">Chưa có</span>}
                  <label className="muted" style={{ cursor: 'pointer', margin: 0 }}>Tải ảnh…<input type="file" accept="image/*" hidden onChange={(e) => e.target.files?.[0] && uploadPhoto(c.id, e.target.files[0])} /></label>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        <div className="row" style={{ marginTop: 12 }}>
          <input placeholder="Tài khoản" value={newC.username} onChange={(e) => setNewC({ ...newC, username: e.target.value })} style={{ maxWidth: 160 }} />
          <input placeholder="Mật khẩu" value={newC.password} onChange={(e) => setNewC({ ...newC, password: e.target.value })} style={{ maxWidth: 160 }} />
          <input placeholder="Họ tên" value={newC.full_name} onChange={(e) => setNewC({ ...newC, full_name: e.target.value })} style={{ maxWidth: 220 }} />
          <button className="ghost" onClick={addCandidate} disabled={!newC.username || !newC.password}>+ Thêm thí sinh</button>
        </div>
      </div>
    </div>
  )
}
