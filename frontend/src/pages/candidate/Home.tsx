import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Notice } from '../../components/Notice'
import { api, attemptStatus, fmtScore } from '../../lib/api'

interface MyExam { exam_id: number; title: string; description: string; duration_min: number; n_questions: number; attempt_id: number | null; status: string; score: number | null
  terminated?: boolean; terminate_reason?: string | null }

export default function CandidateHome() {
  const nav = useNavigate()
  const [exams, setExams] = useState<MyExam[]>() // undefined = chưa tải được
  const [loadErr, setLoadErr] = useState('')
  const [err, setErr] = useState('')
  const [entering, setEntering] = useState<number>()

  const load = () => {
    setLoadErr('')
    return api<MyExam[]>('/api/me/exams').then(setExams).catch((e) => setLoadErr(e.message))
  }
  useEffect(() => { void load() }, [])

  async function enter(e: MyExam) {
    setEntering(e.exam_id); setErr('')
    try {
      const a = await api(`/api/me/exams/${e.exam_id}/attempt`, { method: 'POST' })
      nav(a.status === 'in_progress' ? `/candidate/attempt/${a.attempt_id}/check?resume=1` : `/candidate/attempt/${a.attempt_id}/check`)
    } catch (ex: any) {
      setErr(ex.message)
      if (ex.code === 'TERMINATED') void load()
    } finally { setEntering(undefined) }
  }

  return (
    <div className="narrow">
      <div className="page-head"><h1>Ca thi của bạn</h1></div>
      <Notice error={err} />
      {loadErr && (
        <div className="row" role="alert">
          <span className="error">Không tải được danh sách ca thi: {loadErr}</span>
          <button className="small ghost" onClick={() => void load()}>Thử lại</button>
        </div>
      )}
      {!exams && !loadErr && <p className="muted">Đang tải…</p>}
      {exams && !exams.length && <p className="muted">Bạn chưa được xếp vào ca thi nào. Hãy gửi tên đăng nhập của bạn cho giám thị để được thêm vào ca thi.</p>}
      {exams && exams.length > 0 && (
        <ul className="exam-list">
          {exams.map((e) => (
            <li key={e.exam_id}>
              <div className="about">
                <h2>{e.title}</h2>
                {e.description && <p>{e.description}</p>}
                <p className="muted num">{e.duration_min} phút · {e.n_questions} câu</p>
              </div>
              <div>
                <p className={e.terminated ? 'error' : 'muted'}>{attemptStatus(e)}{e.score != null && !e.terminated && <> · Điểm <b>{fmtScore(e.score)}</b></>}</p>
                {e.terminated && e.terminate_reason && <p className="muted">Lý do: {e.terminate_reason}</p>}
              </div>
              {e.status !== 'submitted' && !e.terminated && (
                <button disabled={entering !== undefined} onClick={() => enter(e)}>
                  {entering === e.exam_id ? 'Đang vào…' : e.status === 'in_progress' ? 'Tiếp tục' : 'Vào phòng thi'}
                </button>
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
