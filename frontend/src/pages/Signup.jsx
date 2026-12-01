import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api } from '../api'
import { Modal, Msg, TopBar } from '../components/ui'

const PW_RULE = /^(?=.*[A-Za-z])(?=.*\d)(?=.*[^A-Za-z0-9]).{8,}$/

// P-06 회원가입
export default function Signup() {
  const nav = useNavigate()
  const [email, setEmail] = useState('')
  const [checked, setChecked] = useState('')     // 중복확인 통과한 이메일 (바꾸면 다시 확인)
  const [pw, setPw] = useState(''); const [pw2, setPw2] = useState('')
  const [msg, setMsg] = useState(null)
  const [terms, setTerms] = useState(false)

  const check = async () => {
    try {
      const r = await api('/api/auth/check-email', { method: 'POST', body: { email } })
      setChecked(email); setMsg({ text: r.message })
    } catch (e) { setChecked(''); setMsg({ err: 1, text: e.message }) }
  }
  const submit = (e) => {
    e.preventDefault()
    if (checked !== email || !email) return setMsg({ err: 1, text: '중복확인을 해주세요' })
    if (!PW_RULE.test(pw)) return setMsg({ err: 1, text: '비밀번호가 올바르지 않습니다' })
    if (pw !== pw2) return setMsg({ err: 1, text: '비밀번호가 일치하지 않습니다' })
    setMsg(null); setTerms(true)
  }
  const agree = async () => {
    try {
      await api('/api/auth/signup', { method: 'POST', body: { email, password: pw, password2: pw2, agreed: true } })
      alert('회원가입이 완료되었습니다. 로그인해주세요.')
      nav('/login')
    } catch (e) { setTerms(false); setMsg({ err: 1, text: e.message }) }
  }

  return (
    <div className="page narrow">
      <TopBar back="/login" />
      <form className="card" onSubmit={submit}>
        <h3>회원가입</h3>
        <label>이메일</label>
        <div className="row" style={{ flexWrap: 'nowrap' }}>
          <input value={email} onChange={(e) => setEmail(e.target.value)} />
          <button type="button" className="btn ghost" style={{ whiteSpace: 'nowrap' }} onClick={check}>중복확인</button>
        </div>
        <label>비밀번호</label><input type="password" value={pw} onChange={(e) => setPw(e.target.value)} />
        <div className="muted" style={{ marginTop: 4 }}>8자 이상, 영문·숫자·특수문자 포함</div>
        <label>비밀번호 재확인</label><input type="password" value={pw2} onChange={(e) => setPw2(e.target.value)} />
        <Msg m={msg} />
        <button className="btn" style={{ width: '100%', marginTop: 16 }}>회원가입</button>
      </form>
      {terms && (
        <Modal title="이용약관 · 정보 수집 동의" onClose={() => setTerms(false)} actions={<>
          <button className="btn ghost" onClick={() => setTerms(false)}>동의하지 않음</button>
          <button className="btn" onClick={agree}>동의</button>
        </>}>
          <div className="terms">
            <b>수집 항목</b><br />
            가동 시간, CPU·메모리·디스크·네트워크 사용량, 실행 중인 프로세스의 이름·PID·CPU/메모리 사용률<br /><br />
            <b>수집하지 않는 항목</b><br />
            파일 내용, 문서, 브라우저 기록, 프로세스 실행 인자<br /><br />
            <b>이용 목적</b><br />
            시스템 상태 표시, 오류 위험도 산출, 분석 리포트 작성. 저장한 탐지의 정상 구간은 내 계정에 맞는 AI 학습에 사용합니다.<br /><br />
            <b>보관 기간</b><br />
            수집 원본·탐지 결과·리포트는 한 달 후 삭제되며, 학습 결과(개인 모델)만 보관합니다.
          </div>
        </Modal>
      )}
    </div>
  )
}
