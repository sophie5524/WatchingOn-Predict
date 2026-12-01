import { useNavigate } from 'react-router-dom'

export function Modal({ title, children, actions, wide, onClose }) {
  return (
    <div className="modal-back" onMouseDown={(e) => e.target === e.currentTarget && onClose?.()}>
      <div className={'modal' + (wide ? ' wide' : '')}>
        {title && <h3>{title}</h3>}
        {children}
        {actions && <div className="actions">{actions}</div>}
      </div>
    </div>
  )
}

export function Confirm({ text, onYes, onNo, yes = '예', no = '아니요' }) {
  return (
    <Modal onClose={onNo} actions={<>
      <button className="btn ghost" onClick={onNo}>{no}</button>
      <button className="btn" onClick={onYes}>{yes}</button>
    </>}>
      <p style={{ margin: 0, fontSize: 15 }}>{text}</p>
    </Modal>
  )
}

export function TopBar({ title, back, right }) {
  const nav = useNavigate()
  return (
    <div className="topbar">
      <div className="row">
        {back && <button className="btn ghost sm" onClick={() => (typeof back === 'function' ? back() : nav(back))}>← 뒤로가기</button>}
        <div className="brand"><span className="brand-dot" />{title || 'WatchingOn-Predict'}</div>
      </div>
      <div className="row">{right}</div>
    </div>
  )
}

export const Msg = ({ m }) => (m ? <div className={'msg' + (m.err ? ' err' : '')}>{m.text}</div> : null)
