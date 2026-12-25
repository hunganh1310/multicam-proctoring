import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api, attemptStatus } from '../../lib/api'

interface MyExam { exam_id: number; title: string; description: string; duration_min: number; n_questions: number; attempt_id: number | null; status: string; score: number | null
  terminated?: boolean; terminate_reason?: string | null }

export default function CandidateHome() {
  const nav = useNavigate()
  const [exams, setExams] = useState<MyExam[]>([])
  const [err, setErr] = useState('')

  const load = () => api<MyExam[]>('/api/me/exams').then(setExams).catch((e) => setErr(e.message))
  useEffect(() => { void load() }, [])

  async function enter(e: MyExam) {
    try {
      const a = await api(`/api/me/exams/${e.exam_id}/attempt`, { method: 'POST' })
      nav(a.status === 'in_progress' ? `/candidate/attempt/${a.attempt_id}/check?resume=1` : `/candidate/attempt/${a.attempt_id}/check`)
    } catch (ex: any) {
      setErr(ex.message)
      if (ex.code === 'TERMINATED') void load()
    }
  }

  return (
    <div className="panel">
      <h1>Ca thi của bạn</h1>
      {err && <p className="error">{err}</p>}
      <table>
        <thead><tr><th>Ca thi</th><th>Thời gian</th><th>Số câu</th><th>Trạng thái</th><th></th></tr></thead>
        <tbody>
          {exams.map((e) => (
            <tr key={e.exam_id}>
              <td><b>{e.title}</b><div className="muted">{e.description}</div></td>
              <td>{e.duration_min} phút</td>
              <td>{e.n_questions}</td>
              <td>
                {attemptStatus(e)}{e.score != null && !e.terminated && <> · Điểm {e.score}</>}
                {e.terminated && e.terminate_reason && <div className="muted">Lý do: {e.terminate_reason}</div>}
              </td>
              <td>{e.status !== 'submitted' && !e.terminated && <button onClick={() => enter(e)}>{e.status === 'in_progress' ? 'Tiếp tục' : 'Vào phòng thi'}</button>}</td>
            </tr>
          ))}
          {!exams.length && <tr><td colSpan={5} className="muted">Bạn chưa được xếp vào ca thi nào. Hãy gửi tên đăng nhập của bạn cho giám thị để được thêm vào ca thi.</td></tr>}
        </tbody>
      </table>
    </div>
  )
}
