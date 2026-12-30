import { FormEvent, useEffect, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { api, apiFetch, Candidate, uploadBlob } from '../../lib/api'
import { cleanUsername, newCandidateProblem } from '../../lib/candidateRules'
import { useUnsavedGuard } from '../../lib/useUnsavedGuard'
import { useConfirm } from '../../components/ConfirmDialog'
import { Field } from '../../components/Field'
import { Notice } from '../../components/Notice'

interface Question { id?: number; text: string; options: string[]; correct_index: number }
interface Exam {
  id: number; title: string; description: string; duration_min: number; require_side_camera: boolean; record_raw: boolean
  shuffle_questions: boolean; questions: Question[]; candidate_ids: number[]
  seb_config_key: string | null; seb_quit_password_set: boolean
}

const HEX64 = /^[0-9a-f]{64}$/i

/** Trường thông tin chung (PUT /api/exams/{id} cần đủ để không bị đặt lại về mặc định) */
const infoBody = (e: Exam) => {
  const { title, description, duration_min, require_side_camera, record_raw, shuffle_questions } = e
  return { title, description, duration_min, require_side_camera, record_raw, shuffle_questions }
}
const infoKey = (e: Exam) => JSON.stringify(infoBody(e))
const qsKey = (arr: Question[]) => JSON.stringify(arr.map(({ text, options, correct_index }) => [text, options, correct_index]))

export default function ExamEdit() {
  const { id } = useParams()
  const examId = Number(id)
  const nav = useNavigate()
  const [exam, setExam] = useState<Exam>()
  const [savedInfo, setSavedInfo] = useState('') // infoKey của bản đang có trên server
  const { ask, dialog } = useConfirm()
  const [qs, setQs] = useState<Question[]>([])
  const [savedQs, setSavedQs] = useState<Question[]>([]) // câu hỏi đang có trên server
  const [cands, setCands] = useState<Candidate[]>() // undefined = chưa tải được
  const [selected, setSelected] = useState<Set<number>>(new Set())
  const [savedIds, setSavedIds] = useState<Set<number>>(new Set()) // danh sách đã lưu trên server
  const [candBusy, setCandBusy] = useState(false)
  // Thông báo riêng của mục Thí sinh: mục này ở cuối trang, thông báo chung ở đầu trang sẽ bị khuất
  const [candMsg, setCandMsg] = useState<{ ok: boolean; text: string }>()
  const [newC, setNewC] = useState({ username: '', password: '', full_name: '' })
  const [msg, setMsg] = useState('')
  const [err, setErr] = useState('')
  const [sebKey, setSebKey] = useState('') // ô nhập Config Key (ghi đè)
  const [quitPw, setQuitPw] = useState('')
  const [sebBusy, setSebBusy] = useState(false)

  const loadCands = () => api<Candidate[]>('/api/candidates').then((c) => { setCands(c); setCandMsg(undefined) })
    .catch((e) => setCandMsg({ ok: false, text: 'Không tải được danh sách thí sinh: ' + e.message }))
  const applyQs = (q: Question[]) => { setQs(q); setSavedQs(q) }
  const load = async () => {
    const e = await api<Exam>(`/api/exams/${examId}`)
    setExam(e); setSavedInfo(infoKey(e)); applyQs(e.questions); setSelected(new Set(e.candidate_ids)); setSavedIds(new Set(e.candidate_ids)); setSebKey(e.seb_config_key ?? '')
    await loadCands()
  }
  useEffect(() => { load().catch((e) => setErr(e.message)) }, [examId]) // eslint-disable-line react-hooks/exhaustive-deps

  const flash = (m: string) => { setMsg(m); setErr(''); window.setTimeout(() => setMsg(''), 2500) }
  const fail = (e: any) => setErr(e.message)

  const qsDirty = qsKey(qs) !== qsKey(savedQs)
  const infoDirty = !!exam && infoKey(exam) !== savedInfo
  const candsDirty = selected.size !== savedIds.size || [...selected].some((uid) => !savedIds.has(uid))
  useUnsavedGuard(qsDirty || infoDirty || candsDirty)

  async function saveInfo() {
    if (!exam) return
    await api(`/api/exams/${examId}`, { method: 'PUT', json: infoBody(exam) }).then(() => { setSavedInfo(infoKey(exam)); flash('Đã lưu thông tin') }).catch(fail)
  }
  async function downloadSeb() {
    setSebBusy(true)
    try {
      const res = await apiFetch(`/api/exams/${examId}/seb`)
      const key = res.headers.get('X-SEB-Config-Key') ?? ''
      const cd = res.headers.get('Content-Disposition') ?? ''
      const name = /filename="?([^";]+)"?/.exec(cd)?.[1] ?? `exam_${examId}.seb`
      const url = URL.createObjectURL(await res.blob())
      const a = document.createElement('a')
      a.href = url
      a.download = name
      document.body.appendChild(a)
      a.click()
      a.remove()
      window.setTimeout(() => URL.revokeObjectURL(url), 2000)
      if (exam) setExam({ ...exam, seb_config_key: key || exam.seb_config_key })
      if (key) setSebKey(key)
      flash(key ? 'Đã tải file .seb, Config Key đã cập nhật' : 'Đã tải file .seb')
    } catch (e) { fail(e) } finally { setSebBusy(false) }
  }
  async function saveSeb(opts: { key?: boolean; password?: 'set' | 'clear' }) {
    if (!exam) return
    const body: Record<string, unknown> = infoBody(exam)
    if (opts.key) {
      const k = sebKey.trim()
      if (k && !HEX64.test(k)) { setErr('Config Key phải là chuỗi hex 64 ký tự (0-9, a-f)'); return }
      body.seb_config_key = k || null
    }
    if (opts.password === 'set') body.seb_quit_password = quitPw
    if (opts.password === 'clear') body.seb_quit_password = null
    setSebBusy(true)
    try {
      const r = await api<Exam>(`/api/exams/${examId}`, { method: 'PUT', json: body })
      setExam({ ...exam, seb_config_key: r.seb_config_key, seb_quit_password_set: r.seb_quit_password_set })
      setSavedInfo(infoKey(exam)) // PUT này gửi kèm cả thông tin chung
      setSebKey(r.seb_config_key ?? '')
      setQuitPw('')
      flash(opts.password
        ? 'Đã lưu mật khẩu thoát SEB. Hãy tải lại file .seb và gửi lại cho thí sinh.'
        : (body.seb_config_key ? 'Đã lưu Config Key' : 'Đã xoá Config Key ghi đè (sẽ tự tính lại khi tải file .seb)'))
    } catch (e) { fail(e) } finally { setSebBusy(false) }
  }
  async function saveQuestions() {
    await api(`/api/exams/${examId}/questions`, { method: 'PUT', json: qs.map(({ text, options, correct_index }) => ({ text, options: options.filter((o) => o.trim()), correct_index })) })
      .then((r) => { applyQs(r); flash('Đã lưu câu hỏi') }).catch(fail)
  }
  async function importFile(f: File) {
    // Server trả về toàn bộ danh sách đã lưu + câu vừa nhập, thay hết những gì đang sửa trên trang
    if (qsDirty && !await ask({
      title: 'Có câu hỏi chưa lưu', confirm: 'Bỏ thay đổi và nhập', cancel: 'Quay lại', danger: true,
      body: 'Nhập file bây giờ sẽ làm mất các thay đổi đó. Hãy lưu câu hỏi trước nếu muốn giữ.',
    })) return
    await uploadBlob(`/api/exams/${examId}/questions/import`, f, f.name).then((r) => { applyQs(r); flash(`Đã nhập, tổng ${r.length} câu`) }).catch(fail)
  }
  async function candAction(action: () => Promise<string>) {
    setCandBusy(true); setCandMsg(undefined)
    try { setCandMsg({ ok: true, text: await action() }) } catch (e: any) { setCandMsg({ ok: false, text: e.message }) } finally { setCandBusy(false) }
  }
  const saveCandidates = () => candAction(async () => {
    const sent = [...selected]
    const r = await api<{ candidate_ids: number[] }>(`/api/exams/${examId}/candidates`, { method: 'PUT', json: sent })
    const saved = new Set(r.candidate_ids)
    setSavedIds(saved)
    // Bỏ tích thí sinh server không nhận (đã bị xóa ở nơi khác), giữ các ô vừa tích thêm trong lúc lưu
    setSelected((s) => new Set([...s].filter((uid) => saved.has(uid) || !sent.includes(uid))))
    return `Đã lưu danh sách: ${saved.size} thí sinh`
  })
  const addCandidate = (ev: FormEvent) => {
    ev.preventDefault()
    const problem = newCandidateProblem(newC)
    if (problem) { setCandMsg({ ok: false, text: problem }); return }
    candAction(async () => {
      const u = await api<Candidate>('/api/candidates', { method: 'POST', json: { ...newC, full_name: newC.full_name.trim() } })
      setCands((c) => c && [...c, u]); setSelected((s) => new Set(s).add(u.id)); setNewC({ username: '', password: '', full_name: '' })
      return `Đã tạo tài khoản ${u.username}`
    })
  }
  const uploadPhoto = (uid: number, f: File) => candAction(async () => {
    const u = await uploadBlob<Candidate>(`/api/candidates/${uid}/photo`, f, f.name)
    setCands((c) => c?.map((x) => (x.id === uid ? u : x)))
    return `Đã đăng ký ảnh khuôn mặt cho ${u.username}`
  })
  async function remove() {
    if (!await ask({ title: 'Xóa ca thi này?', body: 'Toàn bộ bài làm và sự kiện của ca thi sẽ bị xóa. Không thể khôi phục.', confirm: 'Xóa ca thi', danger: true })) return
    await api(`/api/exams/${examId}`, { method: 'DELETE' }).then(() => nav('/proctor')).catch(fail)
  }

  if (!exam) return <p className="muted">{err || 'Đang tải…'}</p>
  const setQ = (i: number, patch: Partial<Question>) => setQs((arr) => arr.map((q, j) => (j === i ? { ...q, ...patch } : q)))

  return (
    <div>
      <div className="page-head">
        <h1 style={{ marginRight: 'auto' }}>{exam.title}</h1>
        <button className="ghost danger" onClick={remove}>Xóa ca thi</button>
        <Link className="btn" to={`/proctor/exam/${examId}/monitor`}>Giám sát</Link>
      </div>
      {/* Trang dài: kết quả lưu nổi ở góc để thấy được từ mọi mục */}
      <div role="status">{msg && <div className="toast good">{msg}</div>}</div>
      <div role="alert">{err && <div className="toast">{err}<button className="link" style={{ color: 'inherit', textDecoration: 'underline' }} onClick={() => setErr('')}>Đóng</button></div>}</div>

      <div className="panel">
        <div className="panel-head">
          <h2>Thông tin ca thi</h2>
          {infoDirty && <span className="badge warn">Chưa lưu</span>}
          <span className="spacer" /><button className={infoDirty ? undefined : 'ghost'} onClick={saveInfo}>Lưu thông tin</button>
        </div>
        <div className="grid grid-2">
          <Field label="Tên"><input name="title" autoComplete="off" value={exam.title} onChange={(e) => setExam({ ...exam, title: e.target.value })} /></Field>
          <Field label="Thời lượng (phút)"><input name="duration" type="number" min={1} inputMode="numeric" value={exam.duration_min} onChange={(e) => setExam({ ...exam, duration_min: Number(e.target.value) })} /></Field>
        </div>
        <Field label="Mô tả"><textarea name="description" value={exam.description} onChange={(e) => setExam({ ...exam, description: e.target.value })} /></Field>
        <div className="row">
          <label className="option"><input type="checkbox" checked={exam.require_side_camera} onChange={(e) => setExam({ ...exam, require_side_camera: e.target.checked })} /> Bắt buộc camera phụ (điện thoại hoặc webcam USB)</label>
          <label className="option"><input type="checkbox" checked={exam.shuffle_questions} onChange={(e) => setExam({ ...exam, shuffle_questions: e.target.checked })} /> Xáo trộn câu hỏi</label>
          <label className="option"><input type="checkbox" checked={exam.record_raw} onChange={(e) => setExam({ ...exam, record_raw: e.target.checked })} /> Ghi toàn bộ khung hình (thu dữ liệu đánh giá)</label>
        </div>
      </div>

      <div className="panel">
        <h2>Safe Exam Browser (SEB)</h2>
        <p className="muted">
          Thí sinh chỉ làm bài được trong SEB khi máy chủ bật kiểm tra SEB. Tải file <code>.seb</code> rồi gửi cho thí sinh;
          thí sinh mở file này để SEB tự vào trang thi. Mỗi lần tải, Config Key của ca thi được tính lại từ đúng file đó.
        </p>
        <div className="row">
          <button className="ghost" onClick={downloadSeb} disabled={sebBusy}>Tải file .seb</button>
          <span className="muted">Config Key hiện tại:</span>
          {exam.seb_config_key ? <code className="key">{exam.seb_config_key}</code> : <span className="muted">chưa có (sẽ tạo khi tải file .seb)</span>}
        </div>
        <div className="grid grid-2" style={{ marginTop: 12 }}>
          <div>
            <Field label="Ghi đè Config Key" hint="Sao chép từ SEB Config Tool nếu bạn tự chỉnh file .seb"
              error={sebKey.trim() && !HEX64.test(sebKey.trim()) ? 'Cần đúng 64 ký tự 0-9, a-f' : undefined}>
              <input name="seb_config_key" autoComplete="off" value={sebKey} onChange={(e) => setSebKey(e.target.value)} placeholder="64 ký tự hex; để trống = tự tính…" spellCheck={false} />
            </Field>
            <div className="row">
              <button className="small ghost" disabled={sebBusy || (!!sebKey.trim() && !HEX64.test(sebKey.trim())) || sebKey.trim().toLowerCase() === (exam.seb_config_key ?? '')}
                onClick={() => saveSeb({ key: true })}>Lưu Config Key</button>
            </div>
          </div>
          <div>
            <Field label={`Mật khẩu thoát SEB (${exam.seb_quit_password_set ? 'đã đặt' : 'chưa đặt'})`} hint="Đổi mật khẩu làm thay đổi file .seb: phải tải lại và gửi lại cho thí sinh.">
            <input type="password" name="seb_quit_password" autoComplete="new-password" value={quitPw} onChange={(e) => setQuitPw(e.target.value)}
              placeholder={exam.seb_quit_password_set ? 'Nhập để đổi mật khẩu' : 'Đặt mật khẩu để thoát SEB'} maxLength={128} />
            </Field>
            <div className="row">
              <button className="small ghost" disabled={sebBusy || !quitPw} onClick={() => saveSeb({ password: 'set' })}>Lưu mật khẩu</button>
              {exam.seb_quit_password_set && <button className="small ghost" disabled={sebBusy} onClick={() => saveSeb({ password: 'clear' })}>Bỏ mật khẩu</button>}
            </div>
          </div>
        </div>
      </div>

      <div className="panel">
        <div className="panel-head"><h2>Câu hỏi <span className="muted num">{qs.length}</span></h2>
          {qsDirty && <span className="badge warn">Có câu hỏi chưa lưu</span>}
          <span className="spacer" />
          <label className="btn ghost file">
            Nhập từ file<input type="file" accept=".json,.csv" className="sr-only" aria-label="Nhập câu hỏi từ file JSON hoặc CSV" onChange={(e) => {
              const f = e.target.files?.[0]
              e.target.value = '' // cho phép chọn lại đúng file vừa lỗi
              if (f) void importFile(f)
            }} />
          </label>
          <button className="ghost" onClick={() => setQs([...qs, { text: '', options: ['', '', '', ''], correct_index: 0 }])}>Thêm câu</button>
          <button className={qsDirty ? undefined : 'ghost'} onClick={saveQuestions}>Lưu câu hỏi</button>
        </div>
        <details className="tech" style={{ margin: '0 0 12px' }}>
          <summary>Định dạng file nhập</summary>
          <div className="muted">CSV: <code>câu hỏi,A,B,C,D,đáp án(A-D)</code><br />JSON: <code>[{'{'}"text","options":[…],"correct_index"{'}'}]</code></div>
        </details>
        {qs.map((q, i) => (
          <div key={i} className="question">
            <div className="row" style={{ marginBottom: 6 }}><b>Câu {i + 1}</b><span className="spacer" /><button className="small ghost" aria-label={`Xóa câu ${i + 1}`} onClick={() => setQs(qs.filter((_, j) => j !== i))}>Xóa</button></div>
            <textarea aria-label={`Nội dung câu ${i + 1}`} value={q.text} onChange={(e) => setQ(i, { text: e.target.value })} placeholder="Nội dung câu hỏi…" />
            {q.options.map((o, j) => (
              <div key={j} className="option" style={{ padding: '4px 0', background: 'none', cursor: 'default' }}>
                <input type="radio" name={`correct-${i}`} aria-label={`Câu ${i + 1}: đáp án đúng là ${String.fromCharCode(65 + j)}`} checked={q.correct_index === j} onChange={() => setQ(i, { correct_index: j })} title="Đáp án đúng" />
                <input autoComplete="off" aria-label={`Câu ${i + 1}, phương án ${String.fromCharCode(65 + j)}`} value={o} onChange={(e) => setQ(i, { options: q.options.map((x, k) => (k === j ? e.target.value : x)) })} placeholder={`Phương án ${String.fromCharCode(65 + j)}`} />
              </div>
            ))}
          </div>
        ))}
      </div>

      <div className="panel">
        <div className="panel-head">
          <h2>Thí sinh <span className="muted num">{selected.size}</span></h2>
          {candsDirty && <span className="badge warn">Chưa lưu danh sách: thí sinh chưa thấy ca thi</span>}
          <span className="spacer" />
          <Link className="btn ghost" to="/proctor/candidates">Quản lý thí sinh</Link>
          <button onClick={saveCandidates} disabled={candBusy || !candsDirty}>Lưu danh sách</button>
        </div>
        <p className="muted">Tích chọn thí sinh được dự thi rồi bấm “Lưu danh sách”.</p>
        <Notice error={candMsg && !candMsg.ok && candMsg.text} ok={candMsg?.text} />
        {!cands && (candMsg ? <button className="small ghost" onClick={loadCands}>Thử lại</button> : <p className="muted">Đang tải danh sách thí sinh…</p>)}
        {cands && !cands.length && <p className="muted">Chưa có thí sinh nào. Thêm nhanh ở bên dưới, thêm ở trang <Link to="/proctor/candidates">Quản lý thí sinh</Link>, hoặc để thí sinh tự đăng ký ở trang đăng nhập.</p>}
        {cands && cands.length > 0 && <div className="scroll-x"><table>
          <thead><tr><th className="fit"><span className="sr-only">Dự thi</span></th><th>Tài khoản</th><th>Họ tên</th><th>Ảnh tham chiếu</th></tr></thead>
          <tbody>
            {cands.map((c) => (
              <tr key={c.id}>
                <td><input type="checkbox" aria-label={`Cho ${c.full_name || c.username} dự thi`} checked={selected.has(c.id)} onChange={(e) => {
                  const s = new Set(selected); e.target.checked ? s.add(c.id) : s.delete(c.id); setSelected(s)
                }} /></td>
                <td>{c.username}</td><td>{c.full_name}</td>
                <td><div className="row">{c.has_face ? <span className="badge ok">Đã có</span> : <span className="badge">Chưa có</span>}
                  <label className={'file file-link' + (candBusy ? ' disabled' : '')}>{c.has_face ? 'Thay ảnh…' : 'Tải ảnh…'}<input type="file" className="sr-only" aria-label={`${c.has_face ? 'Thay' : 'Tải'} ảnh tham chiếu của ${c.username}`} accept="image/*" disabled={candBusy} onChange={(e) => {
                    const f = e.target.files?.[0]
                    e.target.value = '' // cho phép chọn lại đúng file vừa lỗi
                    if (f) uploadPhoto(c.id, f)
                  }} /></label>
                </div></td>
              </tr>
            ))}
          </tbody>
        </table></div>}
        {cands && <form className="row" style={{ marginTop: 12 }} onSubmit={addCandidate}>
          <input aria-label="Tên đăng nhập" placeholder="Tên đăng nhập" autoComplete="off" spellCheck={false} value={newC.username} onChange={(e) => setNewC({ ...newC, username: cleanUsername(e.target.value) })} style={{ maxWidth: 160 }} />
          <input aria-label="Mật khẩu" placeholder="Mật khẩu (từ 6 ký tự)" autoComplete="off" spellCheck={false} value={newC.password} onChange={(e) => setNewC({ ...newC, password: e.target.value })} style={{ maxWidth: 160 }} />
          <input aria-label="Họ tên" autoComplete="off" placeholder="Họ tên" value={newC.full_name} onChange={(e) => setNewC({ ...newC, full_name: e.target.value })} style={{ maxWidth: 220 }} />
          <button type="submit" className="ghost" disabled={candBusy}>Thêm thí sinh</button>
        </form>}
      </div>
      {dialog}
    </div>
  )
}
