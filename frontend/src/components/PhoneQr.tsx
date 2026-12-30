// Mã QR mở trang camera phụ trên điện thoại (bước kiểm tra thiết bị và lớp phủ tạm dừng).
import QRCode from 'qrcode'
import { useEffect, useState } from 'react'

export default function PhoneQr({ url, children }: { url?: string; children?: React.ReactNode }) {
  const [qr, setQr] = useState('')
  useEffect(() => {
    if (url) QRCode.toDataURL(url, { width: 220, margin: 1 }).then(setQr).catch(() => undefined)
  }, [url])
  return (
    <div className="row">
      {qr && <img src={qr} alt="Mã QR mở trang camera phụ trên điện thoại" width={220} height={220} style={{ background: '#fff', borderRadius: 8 }} />}
      <div style={{ flex: '1 1 200px' }}>
        {children}
        <p className="muted" style={{ wordBreak: 'break-all' }}>{url}</p>
        {isIpHost(url) && <p className="muted">Lần đầu mở, trình duyệt điện thoại sẽ cảnh báo chứng chỉ tự ký – chọn “Nâng cao → Tiếp tục”.</p>}
      </div>
    </div>
  )
}

/** Link điện thoại trỏ thẳng tới IP (demo LAN, chứng chỉ tự ký) */
function isIpHost(url?: string) {
  if (!url) return false
  try { return /^\d{1,3}(\.\d{1,3}){3}$/.test(new URL(url).hostname) } catch { return false }
}
