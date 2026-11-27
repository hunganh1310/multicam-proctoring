// WebSocket của giám thị: nhận cảnh báo/trạng thái (JSON) và ảnh trực tiếp (nhị phân).
import { useEffect, useRef, useState } from 'react'
import { token, wsUrl } from './api'

export type LiveFrames = Record<number, { main?: string; side?: string }>

export function useProctorSocket(subscribe: number[], fullRate: number[], onMessage: (m: any) => void) {
  const wsRef = useRef<WebSocket>()
  const [frames, setFrames] = useState<LiveFrames>({})
  const [connected, setConnected] = useState(false)
  const handler = useRef(onMessage)
  handler.current = onMessage
  const subKey = subscribe.join(',') + '|' + fullRate.join(',')

  useEffect(() => {
    let closed = false
    let retry: number | undefined
    const urls = new Map<string, string>()
    const connect = () => {
      const ws = new WebSocket(wsUrl(`/ws/proctor?token=${encodeURIComponent(token())}`))
      ws.binaryType = 'arraybuffer'
      wsRef.current = ws
      ws.onopen = () => {
        setConnected(true)
        ws.send(JSON.stringify({ type: 'subscribe', attempts: subscribe, full_rate: fullRate }))
      }
      ws.onmessage = (ev) => {
        if (typeof ev.data === 'string') {
          handler.current(JSON.parse(ev.data))
          return
        }
        const dv = new DataView(ev.data)
        const aid = dv.getUint32(0, true)
        const cam = dv.getUint8(4) === 0 ? 'main' : 'side'
        const url = URL.createObjectURL(new Blob([ev.data.slice(5)], { type: 'image/jpeg' }))
        const key = `${aid}:${cam}`
        const old = urls.get(key)
        if (old) URL.revokeObjectURL(old)
        urls.set(key, url)
        setFrames((f) => ({ ...f, [aid]: { ...f[aid], [cam]: url } }))
      }
      ws.onclose = () => {
        setConnected(false)
        if (!closed) retry = window.setTimeout(connect, 1500)
      }
    }
    connect()
    return () => {
      closed = true
      window.clearTimeout(retry)
      wsRef.current?.close()
      urls.forEach((u) => URL.revokeObjectURL(u))
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [subKey])

  return { frames, connected }
}
