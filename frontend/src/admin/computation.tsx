import type { FormEvent } from 'react'
import { api } from '../api'
import { Messages, Meter, Section, Stat, bytes, useResource, useTask, when } from './ui'

export type Gpu = {
  available: boolean;
  devices: { name: string; memory_used_mib: number | null; memory_total_mib: number | null; utilization_percent: number | null;
    temperature_c: number | null; power_w: number | null; driver: string }[];
  processes: { pid: string; name: string; memory_mib: number | null }[];
}
export type Services = {
  llm: { healthy: boolean; detail: string };
  heartbeats: { name: string; details: Record<string, unknown>; updated_at: string; alive: boolean }[];
  speech_loaded: { recognition: boolean; synthesis: boolean };
  converter?: { healthy: boolean; installed: boolean | null; loaded: boolean; device: string | null };
}
type Job = { id: number; kind: string; state: string; priority: number; error: string | null; updated_at: string;
  course: string | null; username: string; completed: number; total: number }
type Data = {
  gpu: Gpu; services: Services; models: { label: string; path: string; present: boolean; bytes: number | null }[];
  settings: { queue_paused: boolean; avatar_steps: number; avatar_size: number };
  queue: { queued: number; running: number; failed_day: number; done_day: number };
  live_sessions: number; session_limit: number; jobs: Job[];
}

const SERVICE_LABELS: Record<string, string> = { worker: 'Question generation worker', avatar: 'Avatar generator' }

export function ServiceList({ services }: { services: Services }) {
  const beat = (name: string) => services.heartbeats.find(row => row.name === name)
  // A responding service that is waiting or missing its model is shown as a warning rather than healthy.
  const status = (alive: boolean | undefined, text: string, waiting = false) =>
    <span className={'badge ' + (!alive ? 'bad' : waiting ? 'warn' : 'good')}>{alive ? text : 'Not responding'}</span>
  return <ul className="rows compact">
    <li><span>Language model (llama.cpp)</span>{status(services.llm.healthy, 'Healthy')}</li>
    {['worker', 'avatar'].map(name => {
      const row = beat(name)
      const details = row?.details ?? {}
      const text = name === 'avatar'
        ? (details.installed === false ? 'Model not installed' : String(details.state ?? 'Running'))
        : (details.paused ? 'Paused' : 'Running')
      const waiting = name === 'avatar' && (details.installed === false || String(details.state ?? '').startsWith('waiting'))
      return <li key={name}><span>{SERVICE_LABELS[name]}{row && <small>Last report {when(row.updated_at)}</small>}</span>
        {status(row?.alive, text, waiting)}</li>
    })}
    {services.converter && <li><span>Voice converter (custom voices){services.converter.device && <small>{services.converter.device === 'cuda' ? 'GPU' : 'CPU'}</small>}</span>
      {status(services.converter.healthy, services.converter.installed === false ? 'Model not installed' : services.converter.loaded ? 'Ready' : 'Running',
        services.converter.installed === false)}</li>}
    <li><span>Speech models in the web service</span>
      <span className="badge">{[services.speech_loaded.recognition && 'recognition', services.speech_loaded.synthesis && 'synthesis']
        .filter(Boolean).join(' + ') || 'not loaded'}</span></li>
  </ul>
}

export function Computation() {
  const { data, error, reload } = useResource<Data>('/admin/computation', 10)
  const task = useTask()
  if (!data) return <><Messages error={error} />{!error && <p role="status">Loading computation status…</p>}</>
  const act = (path: string, body: unknown, message: string) => void task.run(async () => {
    await api(path, 'POST', body); await reload(); return message
  })
  function saveSettings(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    void task.run(async () => {
      await api('/admin/settings/computation', 'PUT', { values: {
        queue_paused: form.has('queue_paused'), avatar_steps: Number(form.get('avatar_steps')), avatar_size: Number(form.get('avatar_size')),
      } })
      await reload()
      return 'Computation settings saved.'
    })
  }
  return <>
    <Messages error={error || task.error} notice={task.notice} />
    <div className="stats">
      <Stat label="Live oral sessions" value={`${data.live_sessions} / ${data.session_limit}`} detail="Live sessions take priority over queued jobs" />
      <Stat label="Queued jobs" value={data.queue.queued} detail={`${data.queue.running} running`} />
      <Stat label="Finished in 24 h" value={data.queue.done_day} detail={`${data.queue.failed_day} failed`} tone={data.queue.failed_day ? 'warn' : undefined} />
    </div>
    <div className="grid two">
      <Section title="GPU" actions={<button className="secondary" onClick={() => void reload()}>Refresh</button>}>
        {data.gpu.devices.length ? data.gpu.devices.map((gpu, index) => <div key={index}>
          <p><strong>{gpu.name}</strong> <span className="muted">· driver {gpu.driver} · {gpu.temperature_c ?? '—'} °C · {gpu.power_w === null ? '—' : gpu.power_w.toFixed(0) + ' W'}</span></p>
          <Meter label="Memory" value={gpu.memory_used_mib} max={gpu.memory_total_mib} unit="MiB" />
          <Meter label="Utilization" value={gpu.utilization_percent} max={100} unit="%" />
        </div>) : <p>GPU telemetry is unavailable. nvidia-smi did not answer in the web container.</p>}
        {data.gpu.processes.length > 0 && <table><thead><tr><th>Process</th><th>GPU memory</th></tr></thead>
          <tbody>{data.gpu.processes.map(row => <tr key={row.pid}><td>{row.name} <small>PID {row.pid}</small></td>
            <td>{row.memory_mib === null ? '—' : row.memory_mib.toLocaleString() + ' MiB'}</td></tr>)}</tbody></table>}
        <p className="muted">The avatar generator starts a job only with about 7 GB of free GPU memory and no live session, and it unloads its model after 5 idle minutes.</p>
      </Section>
      <Section title="Services">
        <ServiceList services={data.services} />
        <button className="secondary" disabled={task.working || !(data.services.speech_loaded.recognition || data.services.speech_loaded.synthesis)}
          onClick={() => act('/admin/computation/speech/release', {}, 'Speech models released. They load again on the next spoken turn.')}>
          Release speech models
        </button>
      </Section>
    </div>
    <div className="grid two">
      <Section title="Queue policy">
        <form onSubmit={saveSettings}><fieldset disabled={task.working}>
          <label className="check"><input type="checkbox" name="queue_paused" defaultChecked={data.settings.queue_paused} /> Pause question and avatar generation</label>
          <small>Running jobs finish. Queued jobs wait until the queue is resumed.</small>
          <div className="grid">
            <label>Avatar generation steps<input name="avatar_steps" type="number" min={12} max={60} defaultValue={data.settings.avatar_steps} /></label>
            <label>Avatar image size<select name="avatar_size" defaultValue={data.settings.avatar_size}>
              <option value={1024}>1024 × 1024 (best quality)</option><option value={768}>768 × 768 (faster, less memory)</option>
            </select></label>
          </div>
          <button>Save queue policy</button>
        </fieldset></form>
      </Section>
      <Section title="Local models">
        <ul className="rows compact">{data.models.map(model => <li key={model.path}>
          <span>{model.label}<small className="code">{model.path}</small></span>
          <span className={'badge ' + (model.present ? 'good' : 'bad')}>{model.present ? bytes(model.bytes) : 'Missing'}</span>
        </li>)}</ul>
        <p className="muted">Install missing models on the host with <code>./aiuto models</code>, then <code>./aiuto start</code>.</p>
      </Section>
    </div>
    <Section title="Jobs">
      <div className="table-scroll" tabIndex={0}><table className="jobs">
        <thead><tr><th>Job</th><th>Kind</th><th>Course</th><th>Requested by</th><th>State</th><th>Progress</th><th>Priority</th><th>Updated</th><th>Actions</th></tr></thead>
        <tbody>{data.jobs.map(job => <tr key={job.id}>
          <td>{job.id}</td><td>{job.kind === 'avatar' ? 'Avatar' : 'Questions'}</td><td>{job.course ?? '—'}</td><td>{job.username}</td>
          <td><span className={'badge ' + ({ done: 'good', failed: 'bad', running: 'warn' }[job.state] ?? '')}>{job.state}</span>
            {job.error && <small>{job.error}</small>}</td>
          <td>{job.completed}/{job.total}</td><td>{job.priority}</td><td>{when(job.updated_at)}</td>
          <td>{['queued', 'running'].includes(job.state) && <div className="toolbar">
            {job.state === 'queued' && <>
              <button className="secondary small" disabled={task.working} aria-label={`Raise priority of job ${job.id}`}
                onClick={() => act(`/admin/computation/jobs/${job.id}/priority`, { priority: Math.min(10, job.priority + 1) }, 'Priority raised.')}>▲</button>
              <button className="secondary small" disabled={task.working} aria-label={`Lower priority of job ${job.id}`}
                onClick={() => act(`/admin/computation/jobs/${job.id}/priority`, { priority: Math.max(-10, job.priority - 1) }, 'Priority lowered.')}>▼</button>
            </>}
            <button className="secondary small" disabled={task.working}
              onClick={() => { if (confirm(`Cancel job ${job.id}?`)) act(`/admin/computation/jobs/${job.id}/cancel`, {}, 'Job canceled.') }}>Cancel</button>
          </div>}</td>
        </tr>)}</tbody>
      </table></div>
      {!data.jobs.length && <p className="muted">No jobs yet.</p>}
    </Section>
  </>
}
