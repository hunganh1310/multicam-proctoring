/// <reference types="vite/client" />

interface ImportMetaEnv {
  /** Gốc URL của backend (vd `https://13-250-1-2.sslip.io`). Rỗng = cùng origin với trang. */
  readonly VITE_API_BASE?: string
}

interface ImportMeta {
  readonly env: ImportMetaEnv
}
