import { useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api, fmt } from '../api'
import MetricChart from '../components/MetricChart'
import MiniWindow from '../components/MiniWindow'
import { Confirm, Modal, Msg, TopBar } from '../components/ui'

const POLL_MS = 5000

// P-03 탐지
export default function Detect() {
  const nav = useNavigate()
  const [devs, setDevs] = useState([])
  const [devId, setDevId] = useState('')
  const [det, setDet] = useState(null)           // 진행 중 탐지
  const [live, setLive] = useState(null)
  const [points, setPoints] = useState([])
  const [msg, setMsg] = useState(null)
  const [mini, setMini] = useState(false)
  const [result, setResult] = useState(null)     // 탐지종료 후 결과
  const [askName, setAskName] = useState(false)
  const [name, setName] = useState('')
  const [askDiscard, setAskDiscard] = useState(false)
  const [askBack, setAskBack] = useState(false)
  const leaveAfter = useRef(false)
  const lastTs = useRef(null)

  // 진입: PC 목록 + 진행 중인 탐지가 있으면 이어서 표시 (detect F-02)
  useEffect(() => {
    api('/api/devices').then((d) => { setDevs(d); if (d[0]) setDevId(String(d[0].id)) })
    api('/api/detections/active').then((a) => {
      if (!a) return
      if (a.status === '진행중') setDet(a)
      else api(`/api/detections/${a.id}/result`).then(setResult)    // 결과확인중이던 것
    })
  }, [])

  // 실시간 조회
  useEffect(() => {
    if (!det) return
    let stop = false
    const tick = async () => {
      try {
        const q = lastTs.current ? `?since=${encodeURIComponent(lastTs.current)}` : ''
        const r = await api(`/api/detections/${det.id}/live${q}`)
        if (stop) return
        if (r.points.length) {
          setPoints((p) => {
            const m = new Map(p.map((x) => [x.ts, x]))
            r.points.forEach((x) => m.set(x.ts, x))
            const merged = [...m.values()].sort((a, b) => new Date(a.ts) - new Date(b.ts))
            lastTs.current = merged[merged.length - 1].ts
            return merged.slice(-360)
          })
        }
        setLive(r)
        if (r.status !== '진행중') {                                   // 서버에서 자동 종료된 경우
          setDet(null); setResult(await api(`/api/detections/${det.id}/result`))
        }
      } catch (e) { setMsg({ err: 1, text: e.message }) }
    }
    tick()
    const t = setInterval(tick, POLL_MS)
    return () => { stop = true; clearInterval(t) }
  }, [det])

  const start = async () => {
    setMsg(null)
    try {
      const d = await api('/api/detections/start', { method: 'POST', body: { device_id: Number(devId) } })
      lastTs.current = null; setPoints([]); setLive(null); setDet(d)
      if (d.notice) setMsg({ text: d.notice })
    } catch (e) { setMsg({ err: 1, text: e.message }) }
  }

  const stopDetect = async () => {
    const r = await api(`/api/detections/${det.id}/stop`, { method: 'POST' })
    setDet(null); setMini(false); setResult(r)
  }

  const finishFlow = () => {
    setResult(null); setAskName(false); setAskDiscard(false); setName('')
    if (leaveAfter.current) nav('/main')
  }
  const save = async () => {
    await api(`/api/detections/${result.detection.id}/save`, { method: 'POST', body: { name } })
    finishFlow()
  }
  const discard = async () => {
    await api(`/api/detections/${result.detection.id}`, { method: 'DELETE' })
    finishFlow()
  }

  const back = () => (det ? setAskBack(true) : nav('/main'))
  const risk = live?.risk
  const alert = risk != null && risk >= 70
  const noDevice = devs.length === 0

  return (
    <div className="page">
      <TopBar title="탐지" back={back} />

      {!det && (
        <div className="card">
          <h3>탐지할 PC 선택</h3>
          <div className="row" style={{ flexWrap: 'nowrap' }}>
            <select value={devId} onChange={(e) => setDevId(e.target.value)} disabled={noDevice}>
              {noDevice && <option>연결된 PC가 없습니다</option>}
              {devs.map((d) => <option key={d.id} value={d.id}>{d.name} ({d.status})</option>)}
            </select>
            <button className="btn" style={{ whiteSpace: 'nowrap' }} onClick={noDevice
              ? () => setMsg({ err: 1, text: '연결된 PC가 없습니다. 마이페이지에서 에이전트를 연결해주세요' }) : start}>탐지시작</button>
          </div>
          <Msg m={msg} />
        </div>
      )}

      {det && (
        <>
          {alert && <div className="alert-bar">⚠️ 오류 위험이 높습니다 — 주요 지표: {(live.contrib || []).join(', ') || '-'}</div>}
          {live && !live.connected && <div className="msg err" style={{ marginBottom: 12 }}>에이전트 연결이 끊겼습니다. 연결이 복구되면 빈 구간이 채워집니다.</div>}
          <Msg m={msg} />
          <div className="grid2" style={{ gridTemplateColumns: 'minmax(220px, 1fr) 3fr', marginTop: 12 }}>
            <div>
              <div className={'risk-box' + (alert ? ' alert' : '')}>
                <div className="muted">오류 위험도</div>
                <div className="num">{risk == null ? '—' : `${Math.round(risk)}%`}</div>
                <div className="muted">{risk == null ? '데이터 수집 중 (처음 5분은 판단하지 않습니다)' : alert ? '기준치(70%) 초과' : '정상 범위'}</div>
              </div>
              <div className="card" style={{ marginTop: 12 }}>
                <div className="muted">{det.device} · 시작 {fmt(det.started_at)}</div>
                <div className="muted">수집 {live?.count ?? 0}건</div>
                <div className="row" style={{ marginTop: 12 }}>
                  <button className="btn ghost" onClick={() => setMini(true)}>작은화면</button>
                  <button className="btn danger" onClick={stopDetect}>탐지종료</button>
                </div>
              </div>
            </div>
            <div className="card">
              <h3>현재 시스템 상태</h3>
              <MetricChart points={points} />
            </div>
          </div>
          {alert && live && (
            <div className="grid2">
              {[['CPU 상위 프로세스', live.top_cpu, 'cpu'], ['메모리 상위 프로세스', live.top_mem, 'mem']].map(([t, rows, k]) => (
                <div className="card" key={t}>
                  <h3>원인 추정: {t}</h3>
                  <table className="procs"><thead><tr><th>이름</th><th>PID</th><th>{k === 'cpu' ? 'CPU %' : '메모리 %'}</th></tr></thead>
                    <tbody>{(rows || []).map((p) => <tr key={p.pid}><td>{p.name}</td><td>{p.pid}</td><td>{Number(p[k]).toFixed(1)}</td></tr>)}</tbody></table>
                </div>
              ))}
            </div>
          )}
          {mini && <MiniWindow risk={risk} onClose={() => setMini(false)} />}
        </>
      )}

      {/* 탐지 결과 (detect F-01-05, F-01-06) */}
      {result && !askName && !askDiscard && (
        <Modal wide title={`탐지 결과 — ${fmt(result.detection.started_at)} ~ ${fmt(result.detection.ended_at, false)}`}
          actions={<>
            <button className="btn ghost" onClick={() => setAskDiscard(true)}>저장하지않음</button>
            <button className="btn" onClick={() => setAskName(true)}>저장</button>
          </>}>
          <MetricChart points={result.points} errors={result.errors} height={260} />
          <div className="row" style={{ margin: '10px 0' }}>
            {result.errors.length ? result.errors.map((e) => <span key={e.id} className="pill red">{fmt(e.start, false)}~{fmt(e.end, false)} {e.type || ''}</span>)
              : <span className="pill ok">clear — 탐지된 오류가 없습니다</span>}
          </div>
          <pre className="report">{result.report}</pre>
          <div className="muted" style={{ marginTop: 8 }}>저장하면 정상 구간이 내 계정에 맞춘 AI 학습에 반영됩니다. 30분 동안 선택하지 않으면 날짜·시간 이름으로 자동 저장됩니다.</div>
        </Modal>
      )}
      {askName && (
        <Modal title="탐지 결과 이름" onClose={() => setAskName(false)} actions={<>
          <button className="btn ghost" onClick={() => setAskName(false)}>취소</button>
          <button className="btn" onClick={save}>저장</button>
        </>}>
          <input autoFocus value={name} maxLength={100} onChange={(e) => setName(e.target.value)} placeholder="비우면 날짜·시간으로 저장됩니다" />
        </Modal>
      )}
      {askDiscard && <Confirm text="정말 저장하지 않으시겠습니까? 실시간으로 저장된 탐지 정보와 결과가 모두 삭제됩니다." onNo={() => setAskDiscard(false)} onYes={discard} />}
      {askBack && <Confirm text="탐지 중입니다. 탐지를 종료하시겠습니까?"
        onYes={async () => { setAskBack(false); leaveAfter.current = true; await stopDetect() }}
        onNo={() => nav('/main')} />}
    </div>
  )
}
