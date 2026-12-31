// Quản lý tài khoản thí sinh: thêm, tìm, sửa, đặt lại mật khẩu, tải ảnh tham chiếu, xóa.
import { FormEvent, KeyboardEvent, useEffect, useState } from 'react'
import { api, ApiError, Candidate, uploadBlob } from '../../lib/api'
import { useConfirm } from '../../components/ConfirmDialog'
import { canAutoFocus } from '../../components/Field'
import { Notice } from '../../components/Notice'
import { cleanUsername, fullNameProblem, newCandidateProblem, passwordProblem } from '../../lib/candidateRules'

const EMPTY = { full_name: '', username: '', password: '' }

/** Bỏ hoa/thường và dấu tiếng Việt để tìm kiếm ("Đặng" khớp "dang"). */
const fold = (s: string) => s.toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '').replace(/đ/g, 'd')
const byUsername = (a: Candidate, b: Candidate) => (a.username < b.username ? -1 : a.username > b.username ? 1 : 0)

export default function Candidates() {
  const [list, setList] = useState<Candidate[]>() // undefined = chưa tải được
  const [loadErr, setLoadErr] = useState('')
  const [query, setQuery] = useState('')

  const [form, setForm] = useState(EMPTY)
  const [adding, setAdding] = useState(false)
  const [formMsg, setFormMsg] = useState<{ ok: boolean; text: string }>()

  const [edit, setEdit] = useState<{ id: number; full_name: string; password: string }>()
  const [busyId, setBusyId] = useState<number>()
  // Kết quả thao tác hiện ngay tại dòng của thí sinh, không bị khuất khi danh sách dài
  const [note, setNote] = useState<{ id: number; ok: boolean; text: string }>()

  const { ask, dialog } = useConfirm()

  const load = () => {
    setLoadErr('')
    return api<Candidate[]>('/api/candidates').then(setList).catch((e) => setLoadErr(e.message))
  }
  useEffect(() => { load() }, [])

  const replace = (u: Candidate) => setList((l) => l?.map((x) => (x.id === u.id ? u : x)))

  async function add(ev: FormEvent) {
    ev.preventDefault()
    const problem = newCandidateProblem(form)
    if (problem) { setFormMsg({ ok: false, text: problem }); return }
    setAdding(true); setFormMsg(undefined)
    try {
      const u = await api<Candidate>('/api/candidates', { method: 'POST', json: { ...form, full_name: form.full_name.trim() } })
      setList((l) => l && [...l, u].sort(byUsername))
      setForm(EMPTY); setQuery('')
      setFormMsg({ ok: true, text: `Đã thêm thí sinh ${u.username}. Hãy thêm vào ca thi (Ca thi → Sửa → Thí sinh) để thí sinh thấy bài thi.` })
    } catch (e: any) { setFormMsg({ ok: false, text: e.message }) } finally { setAdding(false) }
  }

  /** Chạy một thao tác trên dòng `id`; lỗi hiện tại dòng đó. */
  async function run(id: number, action: () => Promise<void>) {
    setBusyId(id); setNote(undefined)
    try { await action() } catch (e: any) {
      setNote({ id, ok: false, text: e.message })
      // Trạng thái trên server đã khác danh sách đang hiện (vừa vào thi / đã bị xóa)
      if (e instanceof ApiError && (e.status === 404 || e.status === 409)) await load()
    } finally { setBusyId(undefined) }
  }

  function save() {
    if (!edit || busyId !== undefined) return
    const { id, full_name, password } = edit
    const problem = fullNameProblem(full_name) || (password ? passwordProblem(password) : '')
    if (problem) { setNote({ id, ok: false, text: problem }); return }
    run(id, async () => {
      replace(await api<Candidate>(`/api/candidates/${id}`, { method: 'PUT', json: { full_name: full_name.trim(), password: password || null } }))
      setEdit(undefined)
      setNote({ id, ok: true, text: password ? 'Đã lưu, mật khẩu đã đổi' : 'Đã lưu' })
    })
  }

  function uploadPhoto(id: number, f: File) {
    run(id, async () => {
      replace(await uploadBlob<Candidate>(`/api/candidates/${id}/photo`, f, f.name))
      setNote({ id, ok: true, text: 'Đã đăng ký ảnh khuôn mặt' })
    })
  }

  async function remove(c: Candidate) {
    const who = c.full_name ? `${c.full_name} (${c.username})` : c.username
    const attempts = c.n_attempts > 0 ? ` của ${c.n_attempts} lượt thi` : ''
    if (!await ask({
      title: `Xóa thí sinh ${who}?`, confirm: 'Xóa thí sinh', danger: true,
      body: `Toàn bộ bài làm, cảnh báo và ảnh/video bằng chứng${attempts} sẽ bị xóa. Không thể khôi phục.`,
    })) return
    run(c.id, async () => {
      await api(`/api/candidates/${c.id}`, { method: 'DELETE' })
      setList((l) => l?.filter((x) => x.id !== c.id))
    })
  }

  function editKeys(e: KeyboardEvent) {
    if (e.nativeEvent.isComposing) return // đang gõ dở tiếng Việt bằng bộ gõ
    if (e.key === 'Enter') save()
    else if (e.key === 'Escape' && busyId === undefined) { setEdit(undefined); setNote(undefined) }
  }

  const q = fold(query.trim())
  const shown = (list ?? []).filter((c) => fold(`${c.username}\n${c.full_name}`).includes(q))
  const busy = busyId !== undefined

  return (
    <div>
      <div className="page-head"><h1>Thí sinh</h1>{list && <span className="muted num">{list.length} tài khoản</span>}</div>
      <div className="panel">
        <form className="row" onSubmit={add}>
          <input name="full_name" placeholder="Họ tên" aria-label="Họ tên" value={form.full_name} onChange={(e) => setForm({ ...form, full_name: e.target.value })}
            autoComplete="off" style={{ flex: 1, minWidth: 180 }} />
          <input name="new_username" placeholder="Tên đăng nhập" aria-label="Tên đăng nhập" value={form.username} onChange={(e) => setForm({ ...form, username: cleanUsername(e.target.value) })}
            autoComplete="off" spellCheck={false} style={{ flex: 1, minWidth: 150 }} />
          <input name="new_password" placeholder="Mật khẩu (từ 6 ký tự)" aria-label="Mật khẩu" value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })}
            autoComplete="off" spellCheck={false} style={{ flex: 1, minWidth: 150 }} />
          <button type="submit" disabled={adding}>{adding ? 'Đang thêm…' : 'Thêm thí sinh'}</button>
        </form>
        <Notice error={formMsg && !formMsg.ok && formMsg.text} ok={formMsg?.text} />
      </div>

      <div className="panel">
        {loadErr && (
          <div className="row" role="alert" style={{ marginBottom: 12 }}>
            <span className="error">Không tải được danh sách thí sinh: {loadErr}</span>
            <button className="small ghost" onClick={load}>Thử lại</button>
          </div>
        )}
        {!list && !loadErr && <p className="muted">Đang tải…</p>}
        {list && !list.length && <p className="muted">Chưa có thí sinh nào. Thêm thí sinh bằng biểu mẫu phía trên, hoặc để thí sinh tự đăng ký ở trang đăng nhập.</p>}
        {list && list.length > 0 && (
          <>
            <input type="search" placeholder="Tìm theo tên đăng nhập hoặc họ tên…" autoComplete="off" aria-label="Tìm thí sinh" value={query}
              onChange={(e) => setQuery(e.target.value)} style={{ maxWidth: 360, marginBottom: 12 }} />
            <div className="scroll-x">
              <table>
                <thead><tr><th>Tài khoản</th><th>Họ tên</th><th>Ảnh tham chiếu</th><th>Số ca thi</th><th>Trạng thái</th><th>Ngày tạo</th><th><span className="sr-only">Thao tác</span></th></tr></thead>
                <tbody>
                  {shown.map((c) => {
                    const ed = edit?.id === c.id ? edit : undefined
                    return (
                      <tr key={c.id}>
                        <td>{c.username}</td>
                        <td>
                          {ed ? (
                            <div style={{ minWidth: 200 }}>
                              <input value={ed.full_name} onChange={(e) => setEdit({ ...ed, full_name: e.target.value })} onKeyDown={editKeys}
                                placeholder="Họ tên" aria-label="Họ tên" autoFocus={canAutoFocus()} autoComplete="off" style={{ marginBottom: 6 }} />
                              <input value={ed.password} onChange={(e) => setEdit({ ...ed, password: e.target.value })} onKeyDown={editKeys}
                                placeholder="Mật khẩu mới (để trống = giữ nguyên)" aria-label="Mật khẩu mới" autoComplete="off" spellCheck={false} />
                            </div>
                          ) : c.full_name || <span className="muted">(chưa có)</span>}
                        </td>
                        <td>
                          <div className="row">
                            {c.has_face ? <span className="badge ok">Đã có</span> : <span className="badge">Chưa có</span>}
                            <label className={'file file-link' + (busy ? ' disabled' : '')}>
                              {c.has_face ? 'Thay ảnh…' : 'Tải ảnh…'}
                              <input type="file" className="sr-only" aria-label={`${c.has_face ? 'Thay' : 'Tải'} ảnh tham chiếu của ${c.username}`} accept="image/*" disabled={busy} onChange={(e) => {
                                const f = e.target.files?.[0]
                                e.target.value = '' // cho phép chọn lại đúng file vừa lỗi
                                if (f) uploadPhoto(c.id, f)
                              }} />
                            </label>
                          </div>
                        </td>
                        <td>{c.n_exams}</td>
                        <td>{c.in_progress ? <span className="badge medium">Đang làm bài</span> : <span className="muted">—</span>}</td>
                        <td>{new Date(c.created_at).toLocaleDateString('vi-VN')}</td>
                        <td>
                          <div className="row" style={{ gap: 6 }}>
                            {ed ? (
                              <>
                                <button className="small" disabled={busy} onClick={save}>Lưu</button>
                                <button className="small ghost" disabled={busy} onClick={() => { setEdit(undefined); setNote(undefined) }}>Hủy</button>
                              </>
                            ) : (
                              <>
                                <button className="small ghost" disabled={busy} onClick={() => { setEdit({ id: c.id, full_name: c.full_name, password: '' }); setNote(undefined) }}>Sửa</button>
                                <button className="small ghost danger" disabled={busy || c.in_progress} onClick={() => remove(c)}
                                  title={c.in_progress ? 'Thí sinh đang làm bài: tạm dừng rồi kết thúc bài thi trước khi xóa' : undefined}>Xóa</button>
                              </>
                            )}
                          </div>
                          {busyId === c.id && <div className="muted">Đang xử lý…</div>}
                          {note?.id === c.id && <div role="alert" className={note.ok ? 'success' : 'error'}>{note.text}</div>}
                        </td>
                      </tr>
                    )
                  })}
                  {!shown.length && <tr><td colSpan={7} className="muted">Không tìm thấy thí sinh khớp với “{query.trim()}”.</td></tr>}
                </tbody>
              </table>
            </div>
          </>
        )}
      </div>
      {dialog}
    </div>
  )
}
