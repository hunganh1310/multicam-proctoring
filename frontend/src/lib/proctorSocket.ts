// WebSocket của giám thị: nhận cảnh báo/trạng thái (JSON) và ảnh trực tiếp (nhị phân).
// Ảnh không đi qua state của React: mỗi khung mới chỉ đổi đúng một thẻ <img> (xem LiveImage), không vẽ lại cả trang.
import { useEffect, useRef, useState } from 'react'
import { token, wsUrl } from './api'

export type LiveCam = 'main' | 'side'
type FrameListener = (url: string) => void

const PING_MS = 5000
const SILENT_MS = 15000 // không nhận được gì suốt bấy lâu (kể cả pong) → kết nối đã chết, nối lại
const RETRY_MS = 1500

/** Khung hình mới nhất của mỗi camera. */
export class LiveFrames {
  private urls = new Map<string, { cur: string; prev?: string }>()
  private listeners = new Map<string, Set<FrameListener>>()

  push(attemptId: number, cam: LiveCam, jpeg: ArrayBuffer) {
    const key = `${attemptId}:${cam}`
    const url = URL.createObjectURL(new Blob([jpeg], { type: 'image/jpeg' }))
    const old = this.urls.get(key)
    if (old?.prev) URL.revokeObjectURL(old.prev) // khung ngay trước có thể còn đang được giải mã: giữ thêm một nhịp
    this.urls.set(key, { cur: url, prev: old?.cur })
    this.listeners.get(key)?.forEach((l) => l(url))
  }

  /** Gọi ngay với khung đang có (nếu có), rồi mỗi khi có khung mới. Trả về hàm huỷ. */
  subscribe(attemptId: number, cam: LiveCam, l: FrameListener): () => void {
    const key = `${attemptId}:${cam}`
    const set = this.listeners.get(key) ?? new Set()
    this.listeners.set(key, set.add(l))
    const cur = this.urls.get(key)?.cur
    if (cur) l(cur)
    return () => { set.delete(l) }
  }

  clear() {
    this.urls.forEach((u) => { URL.revokeObjectURL(u.cur); if (u.prev) URL.revokeObjectURL(u.prev) })
    this.urls.clear()
  }
}

export function useProctorSocket(subscribe: number[], fullRate: number[], onMessage: (m: any) => void) {
  const wsRef = useRef<WebSocket>()
  const [frames] = useState(() => new LiveFrames())
  const [connected, setConnected] = useState(false)
  const handler = useRef(onMessage)
  handler.current = onMessage
  // `ack`: báo server đã nhận từng ảnh, để server không dồn hình cũ khi mạng của giám thị chậm
  const subMsg = JSON.stringify({ type: 'subscribe', attempts: subscribe, full_rate: fullRate, ack: true })
  const subRef = useRef(subMsg)
  subRef.current = subMsg

  // Đổi danh sách theo dõi: gửi trên kết nối đang có, không nối lại
  useEffect(() => {
    if (wsRef.current?.readyState === WebSocket.OPEN) wsRef.current.send(subMsg)
  }, [subMsg])

  useEffect(() => {
    let retry: number | undefined
    let lastRx = 0
    const connect = () => {
      const ws = new WebSocket(wsUrl(`/ws/proctor?token=${encodeURIComponent(token())}`))
      ws.binaryType = 'arraybuffer'
      wsRef.current = ws
      lastRx = Date.now()
      ws.onopen = () => {
        if (ws !== wsRef.current) return
        lastRx = Date.now()
        setConnected(true)
        ws.send(subRef.current)
      }
      ws.onmessage = (ev) => {
        if (ws !== wsRef.current) return
        lastRx = Date.now()
        if (typeof ev.data === 'string') {
          const m = JSON.parse(ev.data)
          if (m.type !== 'pong') handler.current(m)
          return
        }
        ws.send('{"type":"ack","n":1}')
        const dv = new DataView(ev.data)
        frames.push(dv.getUint32(0, true), dv.getUint8(4) === 0 ? 'main' : 'side', ev.data.slice(5))
      }
      ws.onclose = () => { if (ws === wsRef.current) reconnect() }
    }
    const reconnect = () => {
      const old = wsRef.current
      wsRef.current = undefined
      old?.close()
      setConnected(false)
      window.clearTimeout(retry)
      retry = window.setTimeout(connect, RETRY_MS)
    }
    connect()
    const watchdog = window.setInterval(() => {
      const ws = wsRef.current
      if (!ws) return
      if (Date.now() - lastRx > SILENT_MS) reconnect()
      else if (ws.readyState === WebSocket.OPEN) ws.send('{"type":"ping"}')
    }, PING_MS)
    return () => {
      window.clearTimeout(retry)
      window.clearInterval(watchdog)
      const ws = wsRef.current
      wsRef.current = undefined
      ws?.close()
      frames.clear()
    }
  }, [frames])

  return { frames, connected }
}
