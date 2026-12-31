// Màn hình đồng ý ghi hình + thu âm: bước đầu tiên của lượt thi, trước khi bật camera và micro.
import { useEffect, useState } from 'react'
import { Notice } from '../../components/Notice'
import { api } from '../../lib/api'

interface Props {
  attemptId: number
  examTitle?: string
  requireSide?: boolean
  onDone: (consentAt: string) => void
  onCancel: () => void
}

export default function Consent({ attemptId, examTitle, requireSide, onDone, onCancel }: Props) {
  const [checked, setChecked] = useState(false)
  const [days, setDays] = useState(30)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')

  useEffect(() => {
    api<{ evidence_retention_days?: number }>('/api/system/info')
      .then((s) => { if (s.evidence_retention_days) setDays(s.evidence_retention_days) })
      .catch(() => undefined)
  }, [])

  async function agree() {
    setBusy(true); setErr('')
    try {
      const r = await api<{ ok: boolean; consent_at: string; retention_days: number }>(`/api/candidate/attempts/${attemptId}/consent`, { method: 'POST' })
      if (r.retention_days) setDays(r.retention_days)
      onDone(r.consent_at)
    } catch (e: any) {
      if (e.code !== 'SEB_REQUIRED') setErr(e.message)
    } finally { setBusy(false) }
  }

  return (
    <div className="panel narrow">
      <h1>Đồng ý ghi hình và thu âm trong khi thi</h1>
      {examTitle && <p className="muted">Ca thi: {examTitle}</p>}
      <p>Trước khi kiểm tra thiết bị, vui lòng đọc kỹ cách hệ thống thu và xử lý hình ảnh, âm thanh của bạn:</p>
      <ul className="guide">
        <li>
          <b>Camera được dùng:</b> webcam của máy tính (chính diện) và camera phụ (điện thoại hoặc webcam USB thứ hai) đặt bên cạnh bạn
          (thấy đầu, thân và hai tay){requireSide === false ? ' – camera phụ là tùy chọn với ca thi này' : ''}.
        </li>
        <li>
          <b>Micro:</b> micro của máy tính được thu liên tục trong giờ thi (bắt buộc) và gửi về máy chủ để phát hiện
          tiếng ồn lớn và giọng nói của người khác. Bạn <b>được đọc nhỏ</b> câu hỏi; nói to sẽ được nhắc nhở, tiếng ồn lớn
          sẽ tự động tạm dừng bài thi (đồng hồ dừng theo) cho tới khi yên lặng trở lại. Mất hình camera hoặc mất micro
          cũng tạm dừng bài thi, cho tới khi giám thị cho tiếp tục. Trước giờ thi có bước đo tiếng ồn nền
          (3 giây im lặng) để đặt ngưỡng.
        </li>
        <li>
          <b>Mục đích:</b> xác thực danh tính và giám sát gian lận bằng thị giác máy tính (phát hiện vắng mặt, người thứ hai,
          điện thoại, tài liệu, quay đầu, nhìn xuống, tiếng ồn, giọng người khác…). Hệ thống chỉ đưa ra cảnh báo; quyết định cuối cùng do giám thị xem xét.
        </li>
        <li>
          <b>Thời gian lưu:</b> ảnh, đoạn video và đoạn âm thanh bằng chứng (vài giây quanh mỗi cảnh báo) được lưu tối đa{' '}
          <b>{days} ngày</b> rồi tự động xoá. Khung hình và âm thanh không thuộc bằng chứng không được lưu lại (trừ khi ca thi bật chế độ thu dữ liệu).
        </li>
        <li><b>Ai được xem:</b> chỉ giám thị phụ trách ca thi này.</li>
        <li><b>Nơi lưu:</b> máy chủ đặt tại Việt Nam, truyền qua kết nối mã hoá (HTTPS/WSS).</li>
      </ul>
      <label className="option consent-check">
        <input type="checkbox" checked={checked} onChange={(e) => setChecked(e.target.checked)} />
        <span>Tôi đã đọc và đồng ý cho hệ thống ghi hình bằng hai camera, thu âm bằng micro và xử lý dữ liệu như trên trong suốt buổi thi.</span>
      </label>
      <Notice error={err} />
      <div className="row" style={{ marginBottom: 12 }}>
        <button className="ghost" onClick={onCancel} disabled={busy}>Không đồng ý, quay lại</button>
        <span className="spacer" />
        <button onClick={agree} disabled={!checked || busy}>{busy ? 'Đang gửi…' : 'Đồng ý và tiếp tục'}</button>
      </div>
      <p className="muted">Nếu không đồng ý, bạn không thể tham gia ca thi trực tuyến này; hãy liên hệ đơn vị tổ chức thi.</p>
    </div>
  )
}
