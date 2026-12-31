// Chất lượng đường truyền hiển thị bằng chữ, thay cho fps/kbps/độ trễ. Số liệu chi tiết nằm trong title.
export type NetState = 'good' | 'weak' | 'lost'

const TEXT: Record<NetState, string> = { good: 'Mạng tốt', weak: 'Mạng yếu', lost: 'Mất tín hiệu' }
const CLS: Record<NetState, string> = { good: 'ok', weak: 'warn', lost: 'high' }

export function NetBadge({ net, title }: { net: NetState; title?: string }) {
  return <span className={'badge ' + CLS[net]} title={title}>{TEXT[net]}</span>
}

/** Chất lượng chung của các camera đã nối = camera kém nhất. */
export function worstNet(net?: Partial<Record<'main' | 'side', { state: NetState } | null>>): NetState | undefined {
  const states = [net?.main, net?.side].flatMap((n) => (n ? [n.state] : []))
  return (['lost', 'weak', 'good'] as const).find((s) => states.includes(s))
}
