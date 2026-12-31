// Đèn tín hiệu cho giám thị thay cho điểm rủi ro: tính ở server từ các cảnh báo CHƯA DUYỆT
//   red    – có cảnh báo mức cao (vắng mặt, người thứ hai, điện thoại…) chưa duyệt
//   yellow – có cảnh báo khác chưa duyệt
//   green  – không còn cảnh báo nào chưa duyệt
export type AlertLevel = 'green' | 'yellow' | 'red'

const TEXT: Record<AlertLevel, string> = { green: 'Bình thường', yellow: 'Cần chú ý', red: 'Nghi vấn' }

/** Mức mới khi nhận thêm một cảnh báo qua WebSocket (chỉ tăng, không giảm). */
export function raiseLevel(cur: AlertLevel | undefined, severity: string): AlertLevel {
  if (severity === 'high' || cur === 'red') return 'red'
  return 'yellow'
}

export function StatusLight({ level = 'green', withText = true }: { level?: AlertLevel; withText?: boolean }) {
  return (
    <span className={'light ' + level} title={TEXT[level]}>
      <span className="dot" aria-hidden="true" />
      {withText ? TEXT[level] : <span className="sr-only">{TEXT[level]}</span>}
    </span>
  )
}
