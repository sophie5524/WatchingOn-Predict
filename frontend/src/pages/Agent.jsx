import { useEffect, useState } from 'react'
import { api, downloadUrl, fmt } from '../api'
import { Confirm, Msg, TopBar } from '../components/ui'

// P-07 에이전트
export default function Agent() {
  const [devs, setDevs] = useState([])
  const [code, setCode] = useState(null)
  const [left, setLeft] = useState(0)
  const [dl, setDl] = useState(false)
  const [revoke, setRevoke] = useState(null)
  const [msg, setMsg] = useState(null)

  const load = () => api('/api/devices').then(setDevs).catch(() => {})
  useEffect(() => { load(); const t = setInterval(load, 10000); return () => clearInterval(t) }, [])
  useEffect(() => {
    if (left <= 0) return
    const t = setTimeout(() => setLeft(left - 1), 1000)
    return () => clearTimeout(t)
  }, [left])

  const issue = async () => { const r = await api('/api/pair-codes', { method: 'POST' }); setCode(r.code); setLeft(r.expires_in) }
  const doRevoke = async () => {
    await api(`/api/devices/${revoke.id}/revoke`, { method: 'POST' })
    setRevoke(null); setMsg({ text: '연결이 해제되었습니다' }); load()
  }

  return (
    <div className="page">
      <TopBar title="에이전트" back="/my" />
      <div className="grid2">
        <div className="card">
          <h3>1. 에이전트 다운로드</h3>
          <p className="muted">Windows용 수집 프로그램 (WatchingOnAgent.exe)</p>
          <a className="btn" href={downloadUrl} onClick={() => setDl(true)} style={{ textDecoration: 'none', display: 'inline-block' }}>에이전트 다운로드</a>
          {dl && <div className="msg">PC에 설치한 뒤 연결 코드를 입력해주세요</div>}
        </div>
        <div className="card">
          <h3>2. 연결 코드 발급</h3>
          <button className="btn" onClick={issue}>연결 코드 발급</button>
          {code && (
            <div style={{ marginTop: 14 }}>
              {left > 0 ? <>
                <div className="code">{code}</div>
                <div className="muted" style={{ marginTop: 6 }}>남은 시간 {Math.floor(left / 60)}:{String(left % 60).padStart(2, '0')} · 한 번 사용하면 폐기됩니다</div>
              </> : <div className="msg err">코드가 만료되었습니다. 다시 발급해주세요.</div>}
            </div>
          )}
        </div>
      </div>
      <div className="card">
        <h3>연결된 PC</h3>
        {!devs.length ? <div className="muted">연결된 PC가 없습니다</div> : (
          <table className="procs">
            <thead><tr><th>PC 이름</th><th>OS</th><th>마지막 수신</th><th>상태</th><th /></tr></thead>
            <tbody>{devs.map((d) => (
              <tr key={d.id}><td>{d.name}</td><td>{d.os}</td><td>{fmt(d.last_seen, false)}</td>
                <td><span className={'pill ' + (d.status === '연결됨' ? 'ok' : 'off')}>● {d.status}</span></td>
                <td><button className="btn ghost sm" onClick={() => setRevoke(d)}>연결 해제</button></td></tr>
            ))}</tbody>
          </table>
        )}
        <Msg m={msg} />
      </div>
      {revoke && <Confirm text={`이 PC(${revoke.name})의 연결을 해제하시겠습니까?`} onNo={() => setRevoke(null)} onYes={doRevoke} />}
    </div>
  )
}
