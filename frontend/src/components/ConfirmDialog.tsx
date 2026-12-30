// Hộp hỏi lại nằm trong trang, thay cho confirm() của trình duyệt.
import { ReactNode, useCallback, useEffect, useId, useRef, useState } from 'react'

interface Ask { title: string; body?: ReactNode; confirm: string; cancel?: string; danger?: boolean }

/** `ask(...)` trả true khi người dùng đồng ý. Đặt `dialog` ở cuối trang. `dismiss` đóng hộp như khi bấm hủy. */
export function useConfirm() {
  const [cur, setCur] = useState<Ask>()
  const resolver = useRef<(ok: boolean) => void>()
  const opener = useRef<HTMLElement | null>(null)
  const ref = useRef<HTMLDialogElement>(null)
  const titleId = useId()

  useEffect(() => {
    if (cur) { if (!ref.current?.open) ref.current?.showModal() }
    else { opener.current?.focus(); opener.current = null } // trả con trỏ về nút vừa bấm
  }, [cur])

  const finish = useCallback((ok: boolean) => {
    resolver.current?.(ok)
    resolver.current = undefined
    setCur(undefined)
  }, [])
  const ask = useCallback((a: Ask) => new Promise<boolean>((resolve) => {
    resolver.current?.(false)
    resolver.current = resolve
    opener.current = document.activeElement as HTMLElement | null
    setCur(a)
  }), [])
  const dismiss = useCallback(() => finish(false), [finish])

  // Nút hủy đứng trước nên nhận focus đầu tiên: nhấn Enter theo quán tính không thực hiện thao tác
  const dialog = cur && (
    <dialog ref={ref} className="confirm" aria-labelledby={titleId} onClose={dismiss}>
      <h2 id={titleId}>{cur.title}</h2>
      {cur.body && <p>{cur.body}</p>}
      <div className="row">
        <button type="button" className="ghost" onClick={dismiss}>{cur.cancel ?? 'Hủy'}</button>
        <button type="button" className={cur.danger ? 'danger' : undefined} onClick={() => finish(true)}>{cur.confirm}</button>
      </div>
    </dialog>
  )
  return { ask, dismiss, dialog }
}
