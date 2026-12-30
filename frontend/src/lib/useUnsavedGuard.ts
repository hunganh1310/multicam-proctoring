// Cảnh báo khi rời trang lúc còn thay đổi chưa lưu: đóng/tải lại tab, hoặc bấm link trong ứng dụng.
import { useEffect } from 'react'

export function useUnsavedGuard(dirty: boolean) {
  useEffect(() => {
    if (!dirty) return
    const unload = (e: BeforeUnloadEvent) => { e.preventDefault(); e.returnValue = '' }
    // Pha capture ở document chạy trước <Link> của React Router; Link bỏ qua sự kiện đã preventDefault
    const click = (e: MouseEvent) => {
      const a = (e.target as Element | null)?.closest?.('a[href]')
      if (!a || e.button !== 0 || e.ctrlKey || e.metaKey || e.shiftKey || a.hasAttribute('download') || a.getAttribute('href')?.startsWith('#')) return
      if (!window.confirm('Còn thay đổi chưa lưu. Rời trang sẽ mất các thay đổi đó.')) e.preventDefault()
    }
    window.addEventListener('beforeunload', unload)
    document.addEventListener('click', click, true)
    return () => { window.removeEventListener('beforeunload', unload); document.removeEventListener('click', click, true) }
  }, [dirty])
}
