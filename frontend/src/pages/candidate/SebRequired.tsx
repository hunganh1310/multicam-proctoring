// Trang hướng dẫn khi server trả 403 SEB_REQUIRED: bài thi chỉ mở được trong Safe Exam Browser.
import { inSeb } from '../../lib/api'

export const SEB_DOWNLOAD_URL = 'https://safeexambrowser.org/download_en.html'

export default function SebRequired({ onBack }: { onBack: () => void }) {
  const running = inSeb()
  return (
    <div className="panel" style={{ maxWidth: 760, margin: '0 auto' }}>
      <h1>Cần mở bài thi bằng Safe Exam Browser</h1>
      {running ? (
        <p className="error">
          Bạn đang dùng Safe Exam Browser nhưng cấu hình không khớp với ca thi (file .seb cũ hoặc của ca thi khác).
          Hãy thoát SEB, tải lại file .seb mới nhất do giám thị gửi và mở lại.
        </p>
      ) : (
        <p>
          Ca thi này chỉ cho phép làm bài trong <b>Safe Exam Browser (SEB)</b> – trình duyệt khoá máy dùng cho thi trực tuyến.
          Trình duyệt bạn đang dùng không được chấp nhận.
        </p>
      )}
      <h2>Các bước</h2>
      <ol className="guide">
        <li>
          Cài Safe Exam Browser (Windows hoặc macOS) từ trang chính thức:{' '}
          <a href={SEB_DOWNLOAD_URL} rel="noopener noreferrer">{SEB_DOWNLOAD_URL}</a>.
          Không tải SEB từ nguồn khác.
        </li>
        <li>Nhận file cấu hình <code>.seb</code> của ca thi do giám thị gửi (qua email/hệ thống học tập của đơn vị tổ chức).</li>
        <li>Đóng các ứng dụng khác, sau đó <b>mở (nhấp đúp) file .seb</b>. SEB sẽ khởi động toàn màn hình và tự mở trang thi.</li>
        <li>Đăng nhập lại bằng tài khoản thí sinh, chọn ca thi và làm theo hướng dẫn kiểm tra thiết bị.</li>
        <li>Chuẩn bị camera phụ: điện thoại để quét mã QR (mở bằng trình duyệt thường, không cần SEB), hoặc một webcam thứ hai cắm vào cổng USB của máy tính.</li>
      </ol>
      <p className="muted">
        Lưu ý: cho phép SEB dùng camera khi hệ điều hành hỏi quyền. Trên macOS, vào System Settings → Privacy &amp; Security → Camera
        nếu đã lỡ từ chối. Không thoát SEB trong khi thi; thoát giữa chừng có thể bị ghi nhận.
      </p>
      <div className="row">
        <button className="ghost" onClick={onBack}>Quay lại</button>
      </div>
    </div>
  )
}
