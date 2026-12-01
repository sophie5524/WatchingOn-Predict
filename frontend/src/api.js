// API 호출 래퍼. 배포 시 같은 도메인이면 VITE_API_BASE는 비워 둔다.
const BASE = import.meta.env.VITE_API_BASE || ''

export const auth = {
  get token() { return localStorage.getItem('wop_token') },
  set(token, email) { localStorage.setItem('wop_token', token); localStorage.setItem('wop_email', email) },
  clear() { localStorage.removeItem('wop_token'); localStorage.removeItem('wop_email') },
  get email() { return localStorage.getItem('wop_email') },
}

export async function api(path, { method = 'GET', body } = {}) {
  const headers = { 'Content-Type': 'application/json' }
  if (auth.token) headers.Authorization = `Bearer ${auth.token}`
  const res = await fetch(BASE + path, { method, headers, body: body ? JSON.stringify(body) : undefined })
  let data = null
  try { data = await res.json() } catch { /* 빈 응답 */ }
  if (res.status === 401 && path !== '/api/auth/login') {
    auth.clear()
    if (!location.pathname.startsWith('/login')) location.href = '/login'
  }
  if (!res.ok) throw new Error((data && data.detail) || '서버 오류가 발생했습니다')
  return data
}

export const downloadUrl = BASE + '/api/agent/download'

// UTC ISO → 한국 시간 표시
export const fmt = (iso, withDate = true) => {
  if (!iso) return '-'
  const d = new Date(iso)
  return d.toLocaleString('ko-KR', withDate
    ? { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hour12: false }
    : { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false })
}
