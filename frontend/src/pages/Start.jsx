import { useNavigate } from 'react-router-dom'

// P-04 시작화면
export default function Start() {
  const nav = useNavigate()
  return (
    <div className="page">
      <div className="hero">
        <div className="brand" style={{ justifyContent: 'center', fontSize: 26 }}><span className="brand-dot" />WatchingOn-Predict</div>
        <h1>장애가 나기 전에, 먼저 알려드립니다</h1>
        <p>PC의 평소 모습을 AI가 학습해 평소와 다른 징후를 오류 위험도(%)로 보여주는 모니터링 서비스</p>
        <button className="btn" style={{ padding: '14px 40px', fontSize: 16 }} onClick={() => nav('/login')}>로그인</button>
        <div className="grid4" style={{ marginTop: 50, textAlign: 'left' }}>
          {[['🖥️', '에이전트 설치', 'PC에 설치하면 10초마다 상태를 수집'],
            ['🧠', 'AI 정상 패턴 학습', '사람이 임계치를 정하지 않아도 됨'],
            ['📈', '실시간 위험도', '70% 이상이면 원인 프로세스와 함께 경고'],
            ['📝', '분석 리포트', '탐지가 끝나면 자동으로 리포트 작성']].map(([i, t, d]) => (
            <div className="card" key={t}><div style={{ fontSize: 26 }}>{i}</div><h3 style={{ margin: '8px 0 4px' }}>{t}</h3><div className="muted">{d}</div></div>
          ))}
        </div>
      </div>
    </div>
  )
}
