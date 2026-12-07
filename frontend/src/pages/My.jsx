
import { useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api, auth, fmt } from '../api'
import MetricChart from '../components/MetricChart'
import { Msg, TopBar } from '../components/ui'
import { ThemeToggle } from './Main'

export default function My() {
  const nav = useNavigate()
  const detailRef = useRef(null)

  const [list, setList] = useState([])
  const [tab, setTab] = useState(null)
  const [selId, setSelId] = useState(null)
  const [res, setRes] = useState(null)
  const [model, setModel] = useState(null)
  const [custom, setCustom] = useState(false)
  const [pending, setPending] = useState(null)
  const [msg, setMsg] = useState(null)
  const [loading, setLoading] = useState(false)

  useEffect(() => {
    api('/api/detections')
      .then(setList)
      .catch((e) => setMsg({ err: 1, text: e.message }))

    api('/api/model')
      .then(setModel)
      .catch((e) => console.error('모델 정보 조회 실패:', e))
  }, [])

  // 상세 데이터가 표시되면 해당 영역으로 이동
  useEffect(() => {
    if (res && detailRef.current) {
      detailRef.current.scrollIntoView({
        behavior: 'smooth',
        block: 'start'
      })
    }
  }, [res])

  // 저장된 탐지 기록 상세 조회
  const load = async (id) => {
    setSelId(id)
    setRes(null)
    setPending(null)
    setMsg(null)
    setLoading(true)

    try {
      const data = await api(`/api/detections/${id}/result`)

      if (!data || !data.detection) {
        throw new Error('서버 응답에 탐지 상세 정보가 없습니다')
      }

      setRes(data)
    } catch (e) {
      setMsg({ err: 1, text: `탐지 기록 조회 실패: ${e.message}` })
    } finally {
      setLoading(false)
    }
  }

  const openTab = (t) => {
    setTab((current) => current === t ? null : t)
    setSelId(null)
    setRes(null)
    setCustom(false)
    setPending(null)
    setMsg(null)
  }

  const addErr = async () => {
    try {
      await api(`/api/detections/${selId}/errors`, {
        method: 'POST',
        body: pending
      })
      setMsg({
        text: '선택한 구간을 오류로 등록했습니다. AI 기준 보정에 사용됩니다.'
      })
      await load(selId)
    } catch (e) {
      setMsg({ err: 1, text: e.message })
    }
  }

  const delErr = async (id) => {
    try {
      await api(`/api/errors/${id}`, { method: 'DELETE' })
      setMsg({
        text: '오류에서 제외했습니다. AI 기준 보정에 사용됩니다.'
      })
      await load(selId)
    } catch (e) {
      setMsg({ err: 1, text: e.message })
    }
  }

  const exportCsv = async () => {
    try {
      const r = await fetch(`/api/detections/${selId}/export.csv`, {
        headers: { Authorization: `Bearer ${auth.token}` }
      })

      if (!r.ok) throw new Error('CSV 내보내기에 실패했습니다')

      const a = document.createElement('a')
      a.href = URL.createObjectURL(await r.blob())
      a.download = `detection_${selId}.csv`
      a.click()
      URL.revokeObjectURL(a.href)
    } catch (e) {
      setMsg({ err: 1, text: e.message })
    }
  }

  return (
    <div className="page">
      <TopBar
        title="마이페이지"
        back="/main"
        right={
          <>
            <span className="muted">{auth.email}</span>
            <ThemeToggle />
          </>
        }
      />

      {model && (
        <div className="card">
          <h3>내 AI 기준</h3>
          {model.personal ? (
            <div className="row">
              <span className="pill ok">개인 모델 v{model.version}</span>
              <span className="muted">
                학습 {model.train_hours}시간 · 마지막 학습 {fmt(model.trained_at)}
              </span>
            </div>
          ) : (
            <div className="row">
              <span className="pill off">기본 모델</span>
              <span className="muted">
                정상 구간 {model.train_hours} / {model.need_hours}시간 쌓이면
                내 PC에 맞춘 개인 모델로 전환됩니다
              </span>
            </div>
          )}
        </div>
      )}

      <div className="grid4">
        <button
          className={'btn big ' + (tab === 'report' ? '' : 'ghost')}
          onClick={() => openTab('report')}
        >
          📝 시스템분석리포트
        </button>

        <button
          className={'btn big ' + (tab === 'error' ? '' : 'ghost')}
          onClick={() => openTab('error')}
        >
          ⚠️ 오류분석
        </button>

        <button
          className="btn big ghost"
          onClick={() => nav('/agent')}
        >
          🔌 에이전트 연결
        </button>
      </div>

      {tab && (
        <div className="card" style={{ marginTop: 16 }}>
          <h3>
            {tab === 'report' ? '시스템분석리포트' : '오류분석'} — 탐지 결과 선택
          </h3>

          {/* 상세 결과를 목록보다 위에 표시 */}
          {loading && (
            <div className="msg">
              탐지 기록을 불러오는 중입니다...
            </div>
          )}

          <Msg m={msg} />

          {res && (
            <div ref={detailRef} style={{ marginTop: 16, scrollMarginTop: 24 }}>
              {tab === 'report' && (
                <>
                  <div className="row" style={{ justifyContent: 'space-between' }}>
                    <h3 style={{ margin: 0 }}>
                      {res.detection.name}
                    </h3>
                    <span className="pill">
                      작성 방식: {res.report_method}
                    </span>
                  </div>

                  <pre className="report" style={{ marginTop: 10 }}>
                    {res.report || '리포트가 없습니다'}
                  </pre>

                  <div className="muted" style={{ marginTop: 8 }}>
                    리포트는 탐지 종료 한 달 후 삭제됩니다.
                  </div>
                </>
              )}

              {tab === 'error' && (
                <>
                  <div className="row" style={{ justifyContent: 'space-between' }}>
                    <h3 style={{ margin: 0 }}>
                      {res.detection.name}
                    </h3>

                    <div className="row">
                      <button className="btn ghost sm" onClick={exportCsv}>
                        CSV 내보내기
                      </button>

                      <button
                        className={'btn sm ' + (custom ? '' : 'ghost')}
                        onClick={() => {
                          setCustom(!custom)
                          setPending(null)
                        }}
                      >
                        {custom ? '커스텀 끝내기' : '오류 커스텀'}
                      </button>
                    </div>
                  </div>

                  {res.series_kind === 'minute' && (
                    <div className="muted">
                      10초 원본은 7일이 지나 삭제되어 1분 요약으로 표시합니다.
                    </div>
                  )}

                  {custom && (
                    <div className="msg">
                      그래프에서 드래그로 구간을 선택한 뒤 [오류선택]을 누르세요.
                      아래 목록에서 [삭제]로 오류를 제외할 수 있습니다.
                    </div>
                  )}

                  <MetricChart
                    points={res.points || []}
                    errors={res.errors || []}
                    selectable={custom}
                    onSelect={(s, e) => setPending({ start: s, end: e })}
                  />

                  {custom && pending && (
                    <div className="row" style={{ justifyContent: 'flex-end' }}>
                      <button className="btn sm" onClick={addErr}>
                        오류선택
                      </button>
                    </div>
                  )}

                  {!res.errors?.length ? (
                    <div className="code" style={{ fontSize: 22 }}>
                      clear
                    </div>
                  ) : (
                    <table className="procs" style={{ marginTop: 10 }}>
                      <thead>
                        <tr>
                          <th>구간</th>
                          <th>유형</th>
                          <th>출처</th>
                          {custom && <th />}
                        </tr>
                      </thead>

                      <tbody>
                        {res.errors.map((e) => (
                          <tr key={e.id}>
                            <td>
                              {fmt(e.start)} ~ {fmt(e.end, false)}
                            </td>
                            <td>{e.type || '-'}</td>
                            <td>
                              <span className={'pill ' + (
                                e.source === '사용자등록' ? '' : 'red'
                              )}>
                                {e.source}
                              </span>
                            </td>

                            {custom && (
                              <td>
                                <button
                                  className="btn danger sm"
                                  onClick={() => delErr(e.id)}
                                >
                                  삭제
                                </button>
                              </td>
                            )}
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  )}
                </>
              )}
            </div>
          )}

          {/* 탐지 기록 목록 */}
          <div className="dropdown">
            {!list.length ? (
              <div className="muted">
                저장된 탐지 결과가 없습니다
              </div>
            ) : (
              <ul className="list">
                {list.map((d) => (
                  <li
                    key={d.id}
                    className={selId === d.id ? 'on' : ''}
                    onClick={() => load(d.id)}
                  >
                    <span>{d.name}</span>
                    <span className="muted">
                      {d.device} · {fmt(d.started_at)}
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </div>
      )}
    </div>
  )
}
