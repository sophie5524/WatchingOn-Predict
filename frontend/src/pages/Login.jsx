import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api, auth } from '../api'
import { Modal, Msg, TopBar } from '../components/ui'

const PW_RULE = /^(?=.*[A-Za-z])(?=.*\d)(?=.*[^A-Za-z0-9]).{8,}$/

// P-05 로그인 (+ login F-04 비밀번호 찾기)
export default function Login() {
  const nav = useNavigate()
  const [email, setEmail] = useState('')
  const [pw, setPw] = useState('')
  const [msg, setMsg] = useState(null)
  const [find, setFind] = useState(false)

  const submit = async (e) => {
    e.preventDefault()
    if (!email || !pw) return setMsg({ err: 1, text: '이메일과 비밀번호를 입력해주세요' })
    try {
      const r = await api('/api/auth/login', { method: 'POST', body: { email, password: pw } })
      auth.set(r.token, r.email)
      nav('/main')
    } catch (err) { setMsg({ err: 1, text: err.message }) }
  }

  return (
    <div className="page narrow">
      <TopBar back="/" />
      <form className="card" onSubmit={submit}>
        <h3>로그인</h3>
        <label>이메일</label><input value={email} onChange={(e) => setEmail(e.target.value)} placeholder="you@example.com" />
        <label>비밀번호</label><input type="password" value={pw} onChange={(e) => setPw(e.target.value)} />
        <Msg m={msg} />
        <button className="btn" style={{ width: '100%', marginTop: 16 }}>로그인</button>
        <div className="row" style={{ justifyContent: 'space-between', marginTop: 12 }}>
          <button type="button" className="btn ghost sm" onClick={() => nav('/signup')}>회원가입</button>
          <button type="button" className="btn ghost sm" onClick={() => setFind(true)}>비밀번호 찾기</button>
        </div>
      </form>
      {find && <FindPassword onClose={() => setFind(false)} />}
    </div>
  )
}

function FindPassword({ onClose }) {
  const [step, setStep] = useState(1)
  const [email, setEmail] = useState('')
  const [code, setCode] = useState('')
  const [token, setToken] = useState('')
  const [pw, setPw] = useState(''); const [pw2, setPw2] = useState('')
  const [msg, setMsg] = useState(null)
  const run = async (fn) => { try { setMsg(null); await fn() } catch (e) { setMsg({ err: 1, text: e.message }) } }

  return (
    <Modal title="비밀번호 찾기" onClose={onClose} actions={<button className="btn ghost" onClick={onClose}>닫기</button>}>
      {step === 1 && <>
        <label>가입한 이메일</label><input value={email} onChange={(e) => setEmail(e.target.value)} />
        <button className="btn" style={{ marginTop: 12 }} onClick={() => run(async () => {
          await api('/api/auth/password/request', { method: 'POST', body: { email } })
          setStep(2); setMsg({ text: '6자리 인증번호를 메일로 보냈습니다. 5분 안에 입력해주세요.' })
        })}>인증번호 받기</button>
      </>}
      {step === 2 && <>
        <label>인증번호 6자리</label><input value={code} maxLength={6} onChange={(e) => setCode(e.target.value)} />
        <button className="btn" style={{ marginTop: 12 }} onClick={() => run(async () => {
          const r = await api('/api/auth/password/verify', { method: 'POST', body: { email, code } })
          setToken(r.reset_token); setStep(3)
        })}>확인</button>
      </>}
      {step === 3 && <>
        <label>새 비밀번호 (8자 이상, 영문·숫자·특수문자)</label><input type="password" value={pw} onChange={(e) => setPw(e.target.value)} />
        <label>새 비밀번호 재확인</label><input type="password" value={pw2} onChange={(e) => setPw2(e.target.value)} />
        <button className="btn" style={{ marginTop: 12 }} onClick={() => run(async () => {
          if (!PW_RULE.test(pw)) throw new Error('비밀번호가 올바르지 않습니다')
          if (pw !== pw2) throw new Error('비밀번호가 일치하지 않습니다')
          await api('/api/auth/password/reset', { method: 'POST', body: { reset_token: token, password: pw, password2: pw2 } })
          alert('비밀번호가 변경되었습니다'); onClose()
        })}>변경</button>
      </>}
      <Msg m={msg} />
    </Modal>
  )
}
