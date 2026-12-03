import { useCallback, useEffect, useState } from 'react'
import type { ReactNode } from 'react'
import { api } from '../api'

export function useResource<T>(path: string | null, refreshSeconds = 0) {
  const [data, setData] = useState<T | null>(null)
  const [error, setError] = useState('')
  const reload = useCallback(async () => {
    if (!path) return
    try { setData(await api<T>(path)); setError('') }
    catch (e) { setError((e as Error).message) }
  }, [path])
  useEffect(() => {
    setData(null)
    void reload()
    if (!refreshSeconds) return
    const timer = setInterval(() => { if (document.visibilityState === 'visible') void reload() }, refreshSeconds * 1000)
    return () => clearInterval(timer)
  }, [reload, refreshSeconds])
  return { data, error, reload, setData }
}

/** Run an action with a busy flag, then show its message or its error. */
export function useTask() {
  const [working, setWorking] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const run = useCallback(async (task: () => Promise<string | void>) => {
    setWorking(true); setError(''); setNotice('')
    try { setNotice((await task()) || '') }
    catch (e) { setError((e as Error).message) }
    finally { setWorking(false) }
  }, [])
  return { working, error, notice, run, setError, setNotice }
}

export function Messages({ error, notice }: { error?: string; notice?: string }) {
  return <>
    {error && <p className="error" role="alert">{error}</p>}
    {notice && <p className="success" role="status">{notice}</p>}
  </>
}

export function Section({ title, children, actions }: { title: string; children: ReactNode; actions?: ReactNode }) {
  const id = 'section-' + title.toLowerCase().replace(/[^a-z0-9]+/g, '-')
  return <section className="panel" aria-labelledby={id}>
    <div className="panel-head"><h2 id={id}>{title}</h2>{actions}</div>
    {children}
  </section>
}

export function Stat({ label, value, detail, tone }: { label: string; value: ReactNode; detail?: ReactNode; tone?: 'good' | 'warn' | 'bad' }) {
  return <div className={'stat' + (tone ? ' ' + tone : '')}>
    <span className="stat-label">{label}</span>
    <strong className="stat-value">{value}</strong>
    {detail && <small>{detail}</small>}
  </div>
}

export function Meter({ label, value, max, unit }: { label: string; value: number | null; max: number | null; unit: string }) {
  const share = value !== null && max ? Math.min(1, value / max) : 0
  return <div className="meter">
    <div className="meter-label"><span>{label}</span><span>{value === null ? '—' : unit === '%' ? `${Math.round(value)} %`
      : `${Math.round(value).toLocaleString()} / ${Math.round(max ?? 0).toLocaleString()} ${unit}`}</span></div>
    <div className="meter-track" role="meter" aria-label={label} aria-valuemin={0} aria-valuemax={max ?? 0} aria-valuenow={value ?? 0}>
      <div className={'meter-fill' + (share > .9 ? ' bad' : share > .75 ? ' warn' : '')} style={{ width: (share * 100).toFixed(1) + '%' }} />
    </div>
  </div>
}

/** Small bar chart with an accessible data table alongside. */
export function Bars({ title, rows, label, value, unit = '' }: {
  title: string; rows: Record<string, unknown>[]; label: (row: Record<string, unknown>) => string;
  value: (row: Record<string, unknown>) => number; unit?: string;
}) {
  const max = Math.max(1, ...rows.map(value))
  if (!rows.length) return <p className="muted">No data for this period.</p>
  return <figure className="bars">
    <figcaption>{title}</figcaption>
    <div className="bars-plot" aria-hidden="true">
      {rows.map((row, index) => <div key={index} className="bar" title={`${label(row)}: ${value(row)}${unit}`}>
        <span style={{ height: Math.max(2, value(row) / max * 100) + '%' }} />
      </div>)}
    </div>
    <details><summary>Data table</summary>
      <table><thead><tr><th>Period</th><th>{title}</th></tr></thead>
        <tbody>{rows.map((row, index) => <tr key={index}><td>{label(row)}</td><td>{value(row)}{unit}</td></tr>)}</tbody></table>
    </details>
  </figure>
}

export const when = (value: string | null | undefined) => value ? new Date(value).toLocaleString() : '—'
export const day = (value: unknown) => new Date(String(value)).toLocaleDateString(undefined, { month: 'short', day: 'numeric' })
export const ms = (value: number | null | undefined) => value === null || value === undefined ? '—'
  : value >= 1000 ? (value / 1000).toFixed(2) + ' s' : value + ' ms'
export function bytes(value: number | null | undefined) {
  if (value === null || value === undefined) return '—'
  const units = ['B', 'KB', 'MB', 'GB', 'TB']
  let size = value, unit = 0
  while (size >= 1024 && unit < units.length - 1) { size /= 1024; unit++ }
  return size.toFixed(unit ? 1 : 0) + ' ' + units[unit]
}
export const OPERATION_LABELS: Record<string, string> = {
  transcription: 'Speech recognition', evaluation: 'Answer evaluation', tts: 'Speech synthesis',
  tts_preview: 'Voice preview', generation_step: 'Question generation (per item)', avatar_generation: 'Avatar generation',
}
