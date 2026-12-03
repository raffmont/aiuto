import { Messages, Meter, OPERATION_LABELS, Section, Stat, bytes, ms, useResource, when } from './ui'
import type { Gpu, Services } from './computation'
import { ServiceList } from './computation'

type Data = {
  accounts: { role: string; active: number; inactive: number }[];
  courses: { active: number; archived: number };
  sessions: { live: number; day: number; week: number; students_week: number };
  turns: { week: number; average: number | null };
  questions: { drafts: number; approved: number; published: number };
  jobs: { queued: number; running: number; failed_day: number; done_day: number };
  email: { queued: number; failed_week: number; sent_week: number };
  latency: { kind: string; samples: number; failures: number; p50: number; p95: number; max: number }[];
  database_bytes: number; gpu: Gpu; services: Services;
  recent: { id: number; username: string; action: string; course: string | null; at: string }[];
}

export function Dashboard() {
  const { data, error, reload } = useResource<Data>('/admin/dashboard', 20)
  if (!data) return <><Messages error={error} />{!error && <p role="status">Loading the dashboard…</p>}</>
  const roles = Object.fromEntries(data.accounts.map(row => [row.role, row]))
  const gpu = data.gpu.devices[0]
  const voice = data.latency.filter(row => ['transcription', 'evaluation', 'tts'].includes(row.kind))
  return <>
    <Messages error={error} />
    <div className="toolbar"><button className="secondary" onClick={() => void reload()}>Refresh</button>
      <span className="muted">Updates every 20 seconds while this page is visible.</span></div>
    <div className="stats">
      <Stat label="Live sessions" value={data.sessions.live} detail="One live oral session at a time" tone={data.sessions.live ? 'good' : undefined} />
      <Stat label="Sessions (24 h / 7 days)" value={`${data.sessions.day} / ${data.sessions.week}`} detail={`${data.sessions.students_week} ${data.sessions.students_week === 1 ? "student" : "students"} this week`} />
      <Stat label="Answers this week" value={data.turns.week} detail={data.turns.average === null ? 'No scored answers' : `Average score ${data.turns.average}/100`} />
      <Stat label="Students" value={roles.student?.active ?? 0} detail={`${roles.student?.inactive ?? 0} inactive`} />
      <Stat label="Professors" value={roles.professor?.active ?? 0} detail={`${roles.professor?.inactive ?? 0} inactive`} />
      <Stat label="Courses" value={data.courses.active} detail={`${data.courses.archived} archived`} />
      <Stat label="Published questions" value={data.questions.published} detail={`${data.questions.drafts} drafts · ${data.questions.approved} approved`} />
      <Stat label="Generation queue" value={`${data.jobs.queued} queued · ${data.jobs.running} running`}
        detail={`${data.jobs.done_day} done, ${data.jobs.failed_day} failed in 24 h`} tone={data.jobs.failed_day ? 'warn' : undefined} />
      <Stat label="Email" value={`${data.email.sent_week} sent`} detail={`${data.email.queued} queued · ${data.email.failed_week} failed this week`}
        tone={data.email.failed_week ? 'warn' : undefined} />
      <Stat label="Database size" value={bytes(data.database_bytes)} />
    </div>
    <div className="grid two">
      <Section title="GPU">
        {gpu ? <>
          <p><strong>{gpu.name}</strong> <span className="muted">· driver {gpu.driver}</span></p>
          <Meter label="Memory" value={gpu.memory_used_mib} max={gpu.memory_total_mib} unit="MiB" />
          <Meter label="Utilization" value={gpu.utilization_percent} max={100} unit="%" />
          <p className="muted">{gpu.temperature_c ?? '—'} °C · {gpu.power_w === null ? '—' : gpu.power_w.toFixed(0) + ' W'}</p>
        </> : <p>GPU telemetry is unavailable in this deployment.</p>}
      </Section>
      <Section title="Services"><ServiceList services={data.services} /></Section>
    </div>
    <div className="grid two">
      <Section title="Spoken turn latency (24 h)">
        {voice.length ? <table><thead><tr><th>Step</th><th>Samples</th><th>Median</th><th>95th percentile</th><th>Failures</th></tr></thead>
          <tbody>{voice.map(row => <tr key={row.kind}><td>{OPERATION_LABELS[row.kind] ?? row.kind}</td><td>{row.samples}</td>
            <td>{ms(row.p50)}</td><td>{ms(row.p95)}</td><td>{row.failures}</td></tr>)}</tbody></table>
          : <p className="muted">No spoken turns in the last 24 hours.</p>}
        <p className="muted">Server processing time only. Audible latency also includes upload and playback in the browser.</p>
      </Section>
      <Section title="Recent activity">
        <ul className="rows compact">{data.recent.map(row => <li key={row.id}>
          <span><strong>{row.action}</strong> · {row.username}{row.course && ' · ' + row.course}</span>
          <small>{when(row.at)}</small>
        </li>)}</ul>
        <a href="#/analytics">Open the full log</a>
      </Section>
    </div>
  </>
}
