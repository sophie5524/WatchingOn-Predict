import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api, auth } from '../api'
import { PatternChart } from '../components/MetricChart'
import { Confirm, TopBar } from '../components/ui'

export function ThemeToggle() {
  const [dark, setDark] = useState(document.documentElement.dataset.theme === 'dark')
  const toggle = () => {
    const t = dark ? 'light' : 'dark'
    document.documentElement.dataset.theme = t
    localStorage.setItem('wop_theme', t)
    setDark(!dark)
  }
  return <span className="row muted">다크모드 <button className={'toggle' + (dark ? ' on' : '')} onClick={toggle} aria-label="다크모드" /></span>
}

// P-01 메인
export default function Main() {
  const nav = useNavigate()
  const [errs, setErrs] = useState(null)
  const [open, setOpen] = useState(null)
  const [logout, setLogout] = useState(false)

  const showErrors = async () => {
    if (errs) return setErrs(null)
    const list = await api('/api/rep-errors')
    setErrs(list); setOpen(list[0]?.id)
  }

  return (
    <div className="page">
      <TopBar right={<>
        <span className="muted">{auth.email}</span>
        <ThemeToggle />
        <button className="btn ghost sm" onClick={() => setLogout(true)}>로그아웃</button>
      </>} />
      <div className="grid2">
        <button className="btn big" onClick={() => nav('/detect')}>🔍 탐지하기</button>
        <button className="btn big ghost" onClick={() => nav('/my')}>👤 마이페이지</button>
      </div>
      <div className="card" style={{ marginTop: 16 }}>
        <div className="row" style={{ justifyContent: 'space-between' }}>
          <h3 style={{ margin: 0 }}>대표 오류</h3>
          <button className="btn ghost sm" onClick={showErrors}>{errs ? '닫기' : '오류보기'}</button>
        </div>
        {errs && (
          <div className="dropdown">
            <div className="row" style={{ marginBottom: 10 }}>
              {errs.map((e) => <button key={e.id} className={'btn sm ' + (open === e.id ? '' : 'ghost')} onClick={() => setOpen(e.id)}>{e.name}</button>)}
            </div>
            {errs.filter((e) => e.id === open).map((e) => (
              <div key={e.id} className="grid2">
                <div>
                  <div className="row"><span className="pill">주요 지표: {e.metric}</span>
                    <span className={'pill ' + (e.source === '실측' ? 'ok' : 'off')}>{e.source === '실측' ? '실측 데이터' : '예시 패턴'}</span></div>
                  <p><b>분석</b><br />{e.analysis}</p>
                  <p><b>흔한 원인</b><br />{e.cause}</p>
                  <p><b>대응 방법</b><br />{e.action}</p>
                </div>
                <div>
                  <div className="muted">대표 패턴 ({e.metric} 사용률 %, 왼쪽→오른쪽 시간 흐름)</div>
                  <PatternChart values={e.values} height={220} />
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
      {logout && <Confirm text="정말 로그아웃하시겠습니까?" onNo={() => setLogout(false)}
        onYes={() => { auth.clear(); nav('/login') }} />}
    </div>
  )
}
