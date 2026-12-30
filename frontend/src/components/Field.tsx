// Ô nhập kèm nhãn, gợi ý và lỗi ngay bên dưới; nhãn và lỗi được nối với ô cho trình đọc màn hình.
import { cloneElement, ReactElement, ReactNode, useId } from 'react'

/** Chỉ tự đặt con trỏ vào ô khi có chuột: trên điện thoại sẽ bật bàn phím che trang. */
export const canAutoFocus = () => window.matchMedia('(pointer: fine)').matches

export function Field({ label, error, hint, children }: { label: ReactNode; error?: string; hint?: ReactNode; children: ReactElement }) {
  const id = useId()
  const descId = `${id}-desc`
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      {cloneElement(children, { id, 'aria-invalid': error ? true : undefined, 'aria-describedby': error || hint ? descId : undefined })}
      {error ? <p id={descId} className="error">{error}</p> : hint && <p id={descId} className="muted">{hint}</p>}
    </div>
  )
}
