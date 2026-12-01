import { useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'

/** [작은화면] detect F-01-03
 *  Chrome·Edge: Document Picture-in-Picture → 메인 창을 최소화해도 다른 창 위에 떠 있음
 *  그 외 브라우저: 페이지 안에서 드래그 가능한 고정창으로 대체
 *  최소 200×150px, +/- 로 크기 조절, X로 닫기
 */
const MIN = { w: 200, h: 150 }

function Body({ risk, size, onPlus, onMinus, onClose, dragProps }) {
  const alert = risk != null && risk >= 70
  return (
    <div style={{ width: '100%', height: '100%', display: 'flex', flexDirection: 'column',
      background: alert ? '#fee2e2' : '#e0f2fe', fontFamily: 'Malgun Gothic, sans-serif' }}>
      <div {...dragProps} style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center',
        background: alert ? '#ef4444' : '#0ea5e9', color: '#fff', padding: '4px 8px', fontSize: 12, cursor: dragProps ? 'move' : 'default' }}>
        <span>오류 위험도</span>
        <span>
          <button onClick={onMinus} style={btn}>−</button>
          <button onClick={onPlus} style={btn}>+</button>
          <button onClick={onClose} style={btn}>✕</button>
        </span>
      </div>
      <div style={{ flex: 1, display: 'flex', alignItems: 'center', justifyContent: 'center', fontWeight: 800,
        fontSize: Math.max(28, size.h * 0.35), color: alert ? '#ef4444' : '#0369a1' }}>
        {risk == null ? '—' : `${Math.round(risk)}%`}
      </div>
    </div>
  )
}
const btn = { background: 'transparent', border: 0, color: '#fff', cursor: 'pointer', fontSize: 15, marginLeft: 4 }

export default function MiniWindow({ risk, onClose }) {
  const [pip, setPip] = useState(null)
  const [size, setSize] = useState({ w: 240, h: 170 })
  const [pos, setPos] = useState({ x: window.innerWidth - 260, y: 16 })
  const drag = useRef(null)
  const supported = 'documentPictureInPicture' in window

  useEffect(() => {
    if (!supported) return
    let win
    window.documentPictureInPicture.requestWindow({ width: size.w, height: size.h }).then((w) => {
      win = w
      w.document.body.style.margin = '0'
      w.addEventListener('pagehide', onClose)
      setPip(w)
    }).catch(() => setPip(false))
    return () => win && win.close()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const resize = (d) => {
    const n = { w: Math.max(MIN.w, size.w + d * 40), h: Math.max(MIN.h, size.h + d * 30) }
    setSize(n)
    if (pip) pip.resizeTo?.(n.w, n.h + 30)
  }

  if (supported && pip) {
    return createPortal(<Body risk={risk} size={size} onPlus={() => resize(1)} onMinus={() => resize(-1)} onClose={onClose} />, pip.document.body)
  }
  if (supported && pip === null) return null           // PiP 여는 중

  // 대체: 페이지 내부 드래그 창
  const dragProps = {
    onMouseDown: (e) => {
      drag.current = { sx: e.clientX - pos.x, sy: e.clientY - pos.y }
      const mv = (ev) => setPos({ x: ev.clientX - drag.current.sx, y: ev.clientY - drag.current.sy })
      const up = () => { window.removeEventListener('mousemove', mv); window.removeEventListener('mouseup', up) }
      window.addEventListener('mousemove', mv); window.addEventListener('mouseup', up)
    },
  }
  return (
    <div className="mini-fallback" style={{ left: pos.x, top: pos.y, right: 'auto', width: size.w, height: size.h }}>
      <Body risk={risk} size={size} onPlus={() => resize(1)} onMinus={() => resize(-1)} onClose={onClose} dragProps={dragProps} />
    </div>
  )
}
