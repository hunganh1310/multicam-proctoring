// Kết quả thao tác (lỗi / thành công). Khung luôn có mặt để trình đọc màn hình đọc được nội dung mới xuất hiện.
import { ReactNode } from 'react'

export function Notice({ error, ok }: { error?: ReactNode; ok?: ReactNode }) {
  return (
    <div className="notice" aria-live="polite">
      {error ? <p className="error">{error}</p> : ok ? <p className="success">{ok}</p> : null}
    </div>
  )
}
