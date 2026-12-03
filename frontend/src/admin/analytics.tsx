import { useState } from 'react'
import type { FormEvent } from 'react'
import type { Course } from '../api'
import { Bars, Messages, OPERATION_LABELS, Section, day, ms, useResource, when } from './ui'

type Performance = {
  days: number;
  summary: { kind: string; samples: number; failures: number; p50: number; p95: number; max: number }[];
  by_language: { kind: string; language: string; samples: number; p50: number; p95: number }[];
  daily: { day: string; kind: string; samples: number; p50: number; failures: number }[];
}
type Usage = {
  days: number;
  daily: { day: string; sessions: number; students: number; turns: number }[];
  by_course: { id: number; title: string; sessions: number; students: number; turns: number; average: number | null }[];
  by_mode: { mode: string; language: string; input_mode: string; sessions: number; finished: number }[];
  generation: { state: string; jobs: number }[];
}
type Logs = {
  audit: { id: number; username: string; action: string; course: string | null; details: Record<string, unknown>; at: string }[];
  failed_jobs: { id: number; kind: string; course: string | null; error: string | null; updated_at: string }[];
  failed_email: { id: number; kind: string; error: string | null; created_at: string }[];
  failed_operations: { kind: string; failures: number; last: string }[];
  retention_days: number;
}
const VIEWS = ['Performance', 'Usage', 'Logging'] as const

export function Analytics({ courses }: { courses: Course[] }) {
  const [view, setView] = useState<typeof VIEWS[number]>('Performance')
  const [days, setDays] = useState(7)
  return <>
    <div className="tabs" role="tablist" aria-label="Analytics views">
      {VIEWS.map(name => <button key={name} role="tab" aria-selected={view === name} aria-current={view === name ? 'page' : undefined}
        onClick={() => setView(name)}>{name}</button>)}
    </div>
    {view !== 'Logging' && <label className="period">Period<select value={days} onChange={e => setDays(Number(e.target.value))}>
      <option value={1}>Last 24 hours</option><option value={7}>Last 7 days</option><option value={30}>Last 30 days</option>
      <option value={90}>Last 90 days</option>
    </select></label>}
    {view === 'Performance' && <PerformanceView days={days} />}
    {view === 'Usage' && <UsageView days={days} />}
    {view === 'Logging' && <LoggingView courses={courses} />}
  </>
}

function PerformanceView({ days }: { days: number }) {
  const { data, error } = useResource<Performance>('/admin/analytics/performance?days=' + days)
  if (!data) return <><Messages error={error} />{!error && <p role="status">Loading…</p>}</>
  const kinds = [...new Set(data.daily.map(row => row.kind))]
  return <>
    <Section title="Processing time by operation">
      {data.summary.length ? <div className="table-scroll" tabIndex={0}><table>
        <thead><tr><th>Operation</th><th>Samples</th><th>Median</th><th>95th percentile</th><th>Maximum</th><th>Failures</th></tr></thead>
        <tbody>{data.summary.map(row => <tr key={row.kind}><td>{OPERATION_LABELS[row.kind] ?? row.kind}</td><td>{row.samples}</td>
          <td>{ms(row.p50)}</td><td>{ms(row.p95)}</td><td>{ms(row.max)}</td><td>{row.failures}</td></tr>)}</tbody>
      </table></div> : <p className="muted">No measurements in this period.</p>}
      <p className="muted">Times are measured on the server for each operation. They exclude network transfer and audio playback in the browser.</p>
    </Section>
    {data.by_language.length > 0 && <Section title="By language">
      <table><thead><tr><th>Operation</th><th>Language</th><th>Samples</th><th>Median</th><th>95th percentile</th></tr></thead>
        <tbody>{data.by_language.map(row => <tr key={row.kind + row.language}><td>{OPERATION_LABELS[row.kind] ?? row.kind}</td>
          <td>{row.language === 'it' ? 'Italian' : 'English'}</td><td>{row.samples}</td><td>{ms(row.p50)}</td><td>{ms(row.p95)}</td></tr>)}</tbody></table>
    </Section>}
    <div className="grid two">{kinds.map(kind => <Section key={kind} title={(OPERATION_LABELS[kind] ?? kind) + ', daily median'}>
      <Bars title="Median (ms)" rows={data.daily.filter(row => row.kind === kind)} label={row => day(row.day)} value={row => Number(row.p50)} unit=" ms" />
    </Section>)}</div>
  </>
}

function UsageView({ days }: { days: number }) {
  const { data, error } = useResource<Usage>('/admin/analytics/usage?days=' + days)
  if (!data) return <><Messages error={error} />{!error && <p role="status">Loading…</p>}</>
  return <>
    <div className="grid two">
      <Section title="Sessions per day"><Bars title="Sessions" rows={data.daily} label={row => day(row.day)} value={row => Number(row.sessions)} /></Section>
      <Section title="Active students per day"><Bars title="Students" rows={data.daily} label={row => day(row.day)} value={row => Number(row.students)} /></Section>
    </div>
    <Section title="By course">
      <div className="table-scroll" tabIndex={0}><table>
        <thead><tr><th>Course</th><th>Sessions</th><th>Students</th><th>Answers</th><th>Average score</th></tr></thead>
        <tbody>{data.by_course.map(row => <tr key={row.id}><td>{row.title}</td><td>{row.sessions}</td><td>{row.students}</td>
          <td>{row.turns}</td><td>{row.average ?? '—'}</td></tr>)}</tbody>
      </table></div>
    </Section>
    <div className="grid two">
      <Section title="By mode and language">
        {data.by_mode.length ? <table><thead><tr><th>Mode</th><th>Language</th><th>Answers by</th><th>Sessions</th><th>Finished</th></tr></thead>
          <tbody>{data.by_mode.map((row, index) => <tr key={index}><td>{row.mode}</td><td>{row.language === 'it' ? 'Italian' : 'English'}</td>
            <td>{row.input_mode}</td><td>{row.sessions}</td><td>{row.finished}</td></tr>)}</tbody></table>
          : <p className="muted">No sessions in this period.</p>}
      </Section>
      <Section title="Question generation">
        {data.generation.length ? <ul className="rows compact">{data.generation.map(row => <li key={row.state}><span>{row.state}</span><strong>{row.jobs}</strong></li>)}</ul>
          : <p className="muted">No generation jobs in this period.</p>}
      </Section>
    </div>
  </>
}

function LoggingView({ courses }: { courses: Course[] }) {
  const [filters, setFilters] = useState('')
  const { data, error } = useResource<Logs>('/admin/analytics/logs' + filters)
  function apply(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    const query = new URLSearchParams()
    for (const key of ['action', 'username', 'course']) {
      const value = String(form.get(key) ?? '').trim()
      if (value) query.set(key, value)
    }
    setFilters(query.size ? '?' + query : '')
  }
  return <>
    <Section title="Audit log">
      <form className="inline" onSubmit={apply}>
        <label>Action starts with<input name="action" placeholder="for example account." /></label>
        <label>Username<input name="username" /></label>
        <label>Course<select name="course" defaultValue=""><option value="">All courses</option>
          {courses.map(course => <option key={course.id} value={course.id}>{course.title}</option>)}</select></label>
        <button>Filter</button>
      </form>
      <Messages error={error} />
      {data && <>
        <div className="table-scroll" tabIndex={0}><table>
          <thead><tr><th>Time</th><th>User</th><th>Action</th><th>Course</th><th>Details</th></tr></thead>
          <tbody>{data.audit.map(row => <tr key={row.id}><td>{when(row.at)}</td><td>{row.username}</td><td className="code">{row.action}</td>
            <td>{row.course ?? '—'}</td><td className="code small-text">{JSON.stringify(row.details)}</td></tr>)}</tbody>
        </table></div>
        {!data.audit.length && <p className="muted">No matching events.</p>}
        <p className="muted">Showing the latest {data.audit.length} matching events. The log keeps {data.retention_days} days.</p>
      </>}
    </Section>
    {data && <div className="grid two">
      <Section title="Failed jobs">
        {data.failed_jobs.length ? <ul className="rows compact">{data.failed_jobs.map(row => <li key={row.id}>
          <span>Job {row.id} · {row.kind}{row.course && ' · ' + row.course}<small>{row.error}</small></span><small>{when(row.updated_at)}</small></li>)}</ul>
          : <p className="muted">No failed jobs.</p>}
      </Section>
      <Section title="Failed operations (7 days)">
        {data.failed_operations.length ? <ul className="rows compact">{data.failed_operations.map(row => <li key={row.kind}>
          <span>{OPERATION_LABELS[row.kind] ?? row.kind}<small>Last {when(row.last)}</small></span><strong>{row.failures}</strong></li>)}</ul>
          : <p className="muted">No failed operations.</p>}
        <h3>Email delivery failures</h3>
        {data.failed_email.length ? <ul className="rows compact">{data.failed_email.map(row => <li key={row.id}>
          <span>{row.kind}<small>{row.error}</small></span><small>{when(row.created_at)}</small></li>)}</ul>
          : <p className="muted">No failed email.</p>}
      </Section>
    </div>}
  </>
}
