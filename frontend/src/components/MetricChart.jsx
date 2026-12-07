
import { useState } from 'react'
import {
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ReferenceArea,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis
} from 'recharts'
import { fmt } from '../api'

const LINES = [
  { key: 'cpu', name: 'CPU %', color: 'var(--c-cpu)' },
  { key: 'mem', name: '메모리 %', color: 'var(--c-mem)' },
  { key: 'disk', name: '디스크 %', color: 'var(--c-disk)' },
]

/** 시스템 상태 그래프 */
export default function MetricChart({
  points,
  errors = [],
  selectable = false,
  onSelect,
  height = 300,
  showNet = true
}) {
  const [sel, setSel] = useState(null)

  // 시간 기준 중복 제거 및 오름차순 정렬
  const uniq = new Map()

  points.forEach((p) => {
    const t = new Date(p.ts).getTime()
    if (Number.isFinite(t)) {
      uniq.set(t, p)
    }
  })

  const data = [...uniq.entries()]
    .sort((a, b) => a[0] - b[0])
    .map(([t, p]) => ({
      ...p,
      t,
      net: (Number(p.sent) || 0) + (Number(p.recv) || 0),
    }))

  const maxNet = Math.max(1, ...data.map((d) => d.net))

  data.forEach((d) => {
    d.netPct = (d.net / maxNet) * 100
  })

  const down = (e) =>
    selectable && e?.activeLabel &&
    setSel({ a: e.activeLabel, b: e.activeLabel })

  const move = (e) =>
    sel && e?.activeLabel &&
    setSel({ ...sel, b: e.activeLabel })

  const up = () => {
    if (sel && sel.a !== sel.b) {
      onSelect?.(
        new Date(Math.min(sel.a, sel.b)).toISOString(),
        new Date(Math.max(sel.a, sel.b)).toISOString()
      )
    }
    setSel(null)
  }

  if (!data.length) {
    return (
      <div
        className="muted"
        style={{ padding: 30, textAlign: 'center' }}
      >
        아직 데이터가 없습니다
      </div>
    )
  }

  return (
    <div style={{ userSelect: 'none' }}>
      <ResponsiveContainer width="100%" height={height}>
        <LineChart
          data={data}
          onMouseDown={down}
          onMouseMove={move}
          onMouseUp={up}
          margin={{
            top: 8,
            right: 16,
            left: 8,
            bottom: 0
          }}
        >
          <CartesianGrid
            stroke="var(--line)"
            strokeDasharray="3 3"
          />

          <XAxis
            dataKey="t"
            type="number"
            scale="time"
            domain={[
              (min) => min - 5000,
              'dataMax'
            ]}
            tickFormatter={(t) =>
              fmt(new Date(t).toISOString(), false).slice(0, 5)
            }
            stroke="var(--muted)"
            fontSize={12}
          />

          <YAxis
            domain={[0, 100]}
            stroke="var(--muted)"
            fontSize={12}
          />

          <Tooltip
            labelFormatter={(t) =>
              fmt(new Date(t).toISOString(), false)
            }
            formatter={(v, n) => [
              typeof v === 'number' ? v.toFixed(1) : v,
              n
            ]}
            contentStyle={{
              background: 'var(--card)',
              border: '1px solid var(--line)',
              borderRadius: 10
            }}
          />

          <Legend wrapperStyle={{ fontSize: 12 }} />

          {errors.map((e) => (
            <ReferenceArea
              key={e.id ?? e.start}
              x1={new Date(e.start).getTime()}
              x2={new Date(e.end).getTime()}
              fill={
                e.source === '사용자등록'
                  ? '#f59e0b'
                  : '#ef4444'
              }
              fillOpacity={0.15}
              ifOverflow="extendDomain"
            />
          ))}

          {sel && (
            <ReferenceArea
              x1={sel.a}
              x2={sel.b}
              fill="var(--primary)"
              fillOpacity={0.25}
            />
          )}

          <ReferenceLine
            y={70}
            stroke="var(--c-risk)"
            strokeDasharray="4 4"
          />

          {LINES.map((l) => (
            <Line
              key={l.key}
              dataKey={l.key}
              name={l.name}
              stroke={l.color}
              dot={false}
              strokeWidth={2}
              isAnimationActive={false}
            />
          ))}

          {showNet && (
            <Line
              dataKey="netPct"
              name="네트워크(상대 %)"
              stroke="var(--c-net)"
              dot={false}
              strokeWidth={1.5}
              isAnimationActive={false}
            />
          )}

          <Line
            dataKey="risk"
            name="오류 위험도 %"
            stroke="var(--c-risk)"
            dot={false}
            strokeWidth={2.5}
            isAnimationActive={false}
            connectNulls={false}
          />
        </LineChart>
      </ResponsiveContainer>

      {selectable && sel && sel.a !== sel.b && (
        <div
          className="row"
          style={{ justifyContent: 'flex-end' }}
        >
          <span className="muted">
            {fmt(new Date(Math.min(sel.a, sel.b)).toISOString(), false)}
            {' ~ '}
            {fmt(new Date(Math.max(sel.a, sel.b)).toISOString(), false)}
            {' 선택됨'}
          </span>

          <button
            className="btn ghost sm"
            onClick={() => setSel(null)}
          >
            선택 취소
          </button>
        </div>
      )}
    </div>
  )
}

/** 대표오류 패턴용 미니 그래프 */
export function PatternChart({
  values,
  color = 'var(--c-risk)',
  height = 140
}) {
  const data = values.map((v, i) => ({ i, v }))

  return (
    <ResponsiveContainer width="100%" height={height}>
      <LineChart
        data={data}
        margin={{ top: 6, right: 6, left: -28, bottom: 0 }}
      >
        <CartesianGrid
          stroke="var(--line)"
          strokeDasharray="3 3"
        />

        <XAxis dataKey="i" hide />

        <YAxis
          domain={[0, 100]}
          fontSize={11}
          stroke="var(--muted)"
        />

        <ReferenceLine
          y={90}
          stroke="var(--c-risk)"
          strokeDasharray="4 4"
        />

        <Line
          dataKey="v"
          stroke={color}
          strokeWidth={2.5}
          dot={false}
          isAnimationActive={false}
        />
      </LineChart>
    </ResponsiveContainer>
  )
}
