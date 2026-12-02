import { useCallback, useEffect, useState } from 'react'
import type { FormEvent, ReactNode } from 'react'
import { api } from './api'
import type { AcademicRecord, Actor, Course, Dashboard, Item, Source, Version } from './api'

const categories = ['oral', 'single', 'multiple', 'truefalse', 'essay']
const labels: Record<string, string> = {
  oral: 'Oral', single: 'Single choice', multiple: 'Multiple choice', truefalse: 'True / false', essay: 'Essay',
}
const tabs = ['Curriculum', 'Sources', 'Generate', 'Question bank', 'Analytics', 'Audit'] as const
type Task = (action: () => Promise<unknown>) => Promise<void>
const name = (record: AcademicRecord) => record.description || record.label || ''

function Panel({ title, children }: { title: string; children: ReactNode }) {
  return <section className="panel"><h2>{title}</h2>{children}</section>
}

function StructureForm({ type, parents, save }: {
  type: string; parents: AcademicRecord[]; save: (text: string, parent: number | null) => Promise<void>
}) {
  const [text, setText] = useState('')
  const [parent, setParent] = useState('')
  return <form className="inline" onSubmit={(event) => {
    event.preventDefault()
    void save(text, parent ? Number(parent) : null).then(() => setText(''))
  }}>
    <input required aria-label={type} placeholder={type} value={text} onChange={(e) => setText(e.target.value)} />
    {type !== 'Academic year' && <select required aria-label="Parent" value={parent} onChange={(e) => setParent(e.target.value)}>
      <option value="">Choose parent</option>{parents.map(p => <option value={p.id} key={p.id}>{name(p)}</option>)}
    </select>}
    <button>Add</button>
  </form>
}

function Rename({ value, label, onSave }: {
  value: string; label: string; onSave: (text: string) => Promise<void>
}) {
  return <details className="rename">
    <summary>Edit {label}</summary>
    <form className="inline" onSubmit={event => {
      event.preventDefault()
      const text = new FormData(event.currentTarget).get('text')
      if (typeof text === 'string') void onSave(text)
    }}>
      <input name="text" aria-label={label} defaultValue={value} required />
      <button className="secondary">Save</button>
    </form>
  </details>
}

function Mapping({ objective, sources, save, writable }: {
  objective: AcademicRecord; sources: Source[]; save: (ids: number[]) => void; writable: boolean
}) {
  const [ids, setIds] = useState(objective.source_ids || [])
  return <article className="subpanel">
    <strong>{objective.description}</strong>
    <p className="muted">{objective.published} active published items</p>
    {sources.map(source => <label className="check" key={source.id}>
      <input type="checkbox" disabled={!writable} checked={ids.includes(source.id)} onChange={(e) =>
        setIds(e.target.checked ? [...ids, source.id] : ids.filter(id => id !== source.id))} />
      {source.title}{source.scope_only && ' (scope only)'}
    </label>)}
    {writable && <button className="secondary" onClick={() => save(ids)}>Save mapping</button>}
  </article>
}

function Sources({ data, base, run, writable, uploadMiB }: { data: Dashboard; base: string; run: Task; writable: boolean; uploadMiB: number }) {
  const [details, setDetails] = useState<Source | null>(null)
  function upload(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = event.currentTarget
    void run(async () => { await api(base + '/sources', 'POST', new FormData(form)); form.reset() })
  }
  function url(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = event.currentTarget
    const values = new FormData(form)
    void run(async () => {
      await api(base + '/sources/url', 'POST', { title: values.get('title'), url: values.get('url'), scope_only: values.has('scope') })
      form.reset()
    })
  }
  return <>
    {writable && <div className="grid">
      <Panel title="Upload course material">
        <form onSubmit={upload}>
          <label>File <small>Up to {uploadMiB} MiB per file.</small><input name="file" type="file" accept=".pdf,.md,.txt,.html,.xml" required /></label>
          <label>Moodle question language<select name="language"><option value="en">English</option><option value="it">Italiano</option></select></label>
          <label className="check"><input name="scope_only" type="checkbox" value="true" /> Syllabus scope only</label>
          <button>Import file</button>
        </form>
      </Panel>
      <Panel title="Import public HTML">
        <form onSubmit={url}>
          <label>Source title<input name="title" required /></label>
          <label>Public URL<input name="url" type="url" required /></label>
          <label className="check"><input name="scope" type="checkbox" defaultChecked /> Syllabus scope only</label>
          <button>Import URL</button>
        </form>
      </Panel>
    </div>}
    <Panel title="Source versions">
      {data.sources.length === 0 && <p>No sources have been imported.</p>}
      <ul className="rows">{data.sources.map(source => <li key={source.id}>
        <div><strong>{source.title}</strong><small>{source.provenance} · {source.scope_only ? 'Syllabus' : 'Teaching evidence'}</small></div>
        <button className="secondary" onClick={() => void run(async () => setDetails(await api(base + '/sources/' + source.id)))}>Read source</button>
      </li>)}</ul>
      {details && <div className="subpanel"><h3>{details.title}</h3><code>{details.sha256}</code><pre className="source-text" tabIndex={0} aria-label="Source text">{details.body}</pre></div>}
    </Panel>
    {data.imports.length > 0 && <Panel title="Moodle imports">{data.imports.map(entry => <div key={entry.id} className="subpanel">
      <strong>{entry.name}</strong><p>{entry.details.imported} draft items · {entry.details.flagged.length} flagged</p>
      <ul>{entry.details.flagged.map((item, index) => <li key={index}>{item.name} ({item.type})</li>)}</ul>
    </div>)}</Panel>}
  </>
}

function Generator({ data, base, run }: { data: Dashboard; base: string; run: Task }) {
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const values = new FormData(event.currentTarget)
    void run(() => api(base + '/generation', 'POST', {
      objective_id: Number(values.get('objective')), language: values.get('language'),
      difficulty: values.get('difficulty'), kinds: values.getAll('kind'),
    }))
  }
  return <>
    <Panel title="Generate grounded questions">
      <form onSubmit={submit}>
        <label>Objective<select required name="objective"><option value="">Choose a mapped objective</option>
          {data.objectives.filter(o => o.source_ids?.length).map(o => <option value={o.id} key={o.id}>{name(o)}</option>)}
        </select></label>
        <div className="grid"><label>Language<select name="language"><option value="en">English</option><option value="it">Italiano</option></select></label>
          <label>Difficulty<select name="difficulty"><option value="introductory">Introductory</option><option value="intermediate">Intermediate</option><option value="advanced">Advanced</option></select></label></div>
        <fieldset><legend>Question types</legend>
          {categories.map(kind => <label className="check" key={kind}><input name="kind" value={kind} type="checkbox" defaultChecked />{labels[kind]}</label>)}
        </fieldset>
        <button>Queue generation</button>
      </form>
    </Panel>
    <Panel title="Generation jobs">
      <ul className="rows">{data.jobs.map(job => <li key={job.id}>
        <div><strong>Job {job.id} · {job.state}</strong><small>{job.result.length} drafts{job.error ? ' · ' + job.error : ''}</small></div>
        {['queued', 'running'].includes(job.state) && <button className="secondary" onClick={() => void run(
          () => api(base + '/jobs/' + job.id + '/cancel', 'POST'))}>Cancel</button>}
      </li>)}</ul>
      {!data.jobs.length && <p>No generation jobs yet.</p>}
    </Panel>
  </>
}

function emptyItem(): Item {
  return {
    kind: 'oral', language: 'en', title: '', prompt: '', answer: '', alternatives: [], misconceptions: [], followups: [],
    evidence: [], options: [], feedback: '', difficulty: 'intermediate', category: '',
    rubric: [{ name: 'Correctness', weight: 40 }, { name: 'Completeness', weight: 30 }, { name: 'Reasoning', weight: 20 }, { name: 'Terminology', weight: 10 }],
  }
}

function EditVersion({ version, data, save }: {
  version?: Version; data: Dashboard; save: (item: Item, objective: number | null) => Promise<void>
}) {
  const [item, setItem] = useState(version?.item || emptyItem())
  const [advanced, setAdvanced] = useState(JSON.stringify({
    rubric: item.rubric, options: item.options, evidence: item.evidence, alternatives: item.alternatives,
    misconceptions: item.misconceptions, followups: item.followups,
  }, null, 2))
  const [objective, setObjective] = useState(version?.objective_id?.toString() || '')
  const [parseError, setParseError] = useState('')
  function update(key: keyof Item, value: string) { setItem({ ...item, [key]: value }) }
  return <form className="subpanel" onSubmit={event => {
    event.preventDefault()
    try {
      const parsed = JSON.parse(advanced)
      setParseError('')
      void save({ ...item, ...parsed }, objective ? Number(objective) : null)
    } catch { setParseError('Rubric, options and evidence must use valid JSON.') }
  }}>
    <h3>{version ? 'Create a revised draft' : 'Create draft'}</h3>
    <label>Title<input required value={item.title} onChange={e => update('title', e.target.value)} /></label>
    <div className="grid">
      <label>Type<select value={item.kind} onChange={e => update('kind', e.target.value)}>{categories.map(kind => <option key={kind} value={kind}>{labels[kind]}</option>)}</select></label>
      <label>Language<select value={item.language} onChange={e => update('language', e.target.value)}><option value="en">English</option><option value="it">Italiano</option></select></label>
    </div>
    <label>Objective<select value={objective} onChange={e => setObjective(e.target.value)}>
      <option value="">Unmapped</option>{data.objectives.map(o => <option key={o.id} value={o.id}>{name(o)}</option>)}
    </select></label>
    <label>Question<textarea required value={item.prompt} onChange={e => update('prompt', e.target.value)} /></label>
    <label>Reference answer<textarea required value={item.answer} onChange={e => update('answer', e.target.value)} /></label>
    <label>General feedback<textarea value={item.feedback} onChange={e => update('feedback', e.target.value)} /></label>
    <label>Rubric, options and evidence (JSON)<textarea className="code" rows={10} value={advanced} onChange={e => setAdvanced(e.target.value)} /></label>
    {parseError && <p role="alert">{parseError}</p>}
    <button>Save draft version</button>
  </form>
}

function Bank({ data, base, run, actor }: { data: Dashboard; base: string; run: Task; actor: Actor }) {
  const [selected, setSelected] = useState<number | 'new' | null>(null)
  const [edit, setEdit] = useState(false)
  const [reason, setReason] = useState('')
  const version = data.versions.find(v => v.id === selected)
  const writable = actor.role === 'professor' || actor.role === 'administrator'
  const action = (action: string) => void run(() => api(base + '/versions/' + selected + '/action', 'POST', { action, rationale: reason || null }))
  const save = (item: Item, objective_id: number | null) => run(async () => {
    const result = await api<{ id: number }>(base + '/versions', 'POST', { item, objective_id, parent_id: version?.id ?? null })
    setSelected(result.id); setEdit(false); setReason('')
  })
  return <>
    <Panel title="Question bank">
      <div className="toolbar">
        {writable && <button onClick={() => { setSelected('new'); setEdit(true) }}>New question</button>}
        <a className="button secondary" href={'/api' + base + '/moodle.xml'}>Export published Moodle XML</a>
      </div>
      {(selected === 'new' || edit && version) && <EditVersion key={selected} version={version} data={data} save={save} />}
      {version && !edit && <article className="subpanel">
        <h3 lang={version.item.language}>{version.item.title}</h3>
        <p lang={version.item.language}>{version.item.prompt}</p>
        <h4>Reference answer</h4><p lang={version.item.language}>{version.item.answer}</p>
        {version.item.options.length > 0 && <ul>{version.item.options.map(o => <li key={o.text}>{o.text} ({o.fraction}%) {o.feedback}</li>)}</ul>}
        <h4>Rubric</h4><ul>{version.item.rubric.map(c => <li key={c.name}>{c.name} · {c.weight}</li>)}</ul>
        <h4>Evidence</h4>{version.item.evidence.map((e, i) => <blockquote key={i}>
          {e.quote}<small>{data.sources.find(s => s.id === e.source_id)?.title || 'Source ' + e.source_id}</small>
        </blockquote>)}
        {!version.item.evidence.length && <p>No evidence excerpt has been supplied.</p>}
        <p>Exact evidence: {version.flags.exact_evidence ? 'Resolved' : 'Unresolved'} · Grounding: {version.flags.grounded === undefined ? 'Unchecked' : version.flags.grounded ? 'Verified by model' : 'Flagged'}
          {' · '}Ambiguity: {version.flags.ambiguity === undefined ? 'Unchecked' : version.flags.ambiguity ? 'Flagged' : 'Clear'}
          {' · '}Duplicates: {version.flags.duplicate ? 'Version ' + version.flags.duplicate : 'No exact match'}</p>
        {typeof version.flags.notes === 'string' && <p>{version.flags.notes}</p>}
        {typeof version.flags.ambiguity_notes === 'string' && <p>{version.flags.ambiguity_notes}</p>}
        {version.item.kind === 'truefalse' && <p>
          Independent true/false model check. {version.flags.truth_verified === true
            ? 'Key matches the verdict and cited evidence.'
            : version.status === 'draft' ? 'Document validation of the key against the source before approval.' : 'No matching model verdict recorded.'}
          {typeof version.flags.truth_verdict === 'string' && <> Verdict: {version.flags.truth_verdict}.</>}
          {typeof version.flags.truth_notes === 'string' && <> {version.flags.truth_notes}</>}
        </p>}
        {actor.role === 'professor' && version.status === 'draft' && <label>Review rationale<textarea value={reason} onChange={e => setReason(e.target.value)} /></label>}
        <div className="toolbar">
          {writable && <button className="secondary" onClick={() => setEdit(true)}>Edit as new version</button>}
          {actor.role === 'professor' && version.status === 'draft' && <>
            <button onClick={() => action('approve')}>Approve</button><button className="secondary" onClick={() => action('reject')}>Reject</button>
          </>}
          {actor.role === 'professor' && version.status === 'approved' && !version.published_at && <button onClick={() => action('publish')}>Publish</button>}
          {actor.role === 'professor' && version.published_at && !version.retired_at && <button className="secondary" onClick={() => action('retire')}>Retire</button>}
        </div>
      </article>}
      <ul className="rows">{data.versions.map(v => <li key={v.id}>
        <div><strong>{v.item.title}</strong><small>{labels[v.item.kind]} · {v.item.language.toUpperCase()} · {v.retired_at ? 'retired' : v.published_at ? 'published' : v.status} · v{v.id}</small></div>
        <button className="secondary" aria-label={'Open ' + v.item.title} onClick={() => { setSelected(v.id); setEdit(false); setReason('') }}>Open</button>
      </li>)}</ul>
    </Panel>
  </>
}

export function Professor({ actor, course, refreshCourses, uploadMiB }: { actor: Actor; course: Course; refreshCourses: () => Promise<void>; uploadMiB: number }) {
  const [tab, setTab] = useState<typeof tabs[number]>('Curriculum')
  const [data, setData] = useState<Dashboard | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const writable = actor.role !== 'auditor'
  const base = '/courses/' + course.id
  const refresh = useCallback(async () => setData(await api<Dashboard>(base + '/dashboard')), [base])
  useEffect(() => { void refresh().catch(e => setError(e.message)) }, [refresh])
  useEffect(() => {
    if (!data?.jobs.some(job => ['queued', 'running'].includes(job.state))) return
    const timer = window.setInterval(() => void refresh().catch(e => setError(e.message)), 2000)
    return () => clearInterval(timer)
  }, [data?.jobs, refresh])
  const run: Task = async action => {
    setError(''); setBusy(true)
    try { await action(); await refresh() } catch (e) { setError((e as Error).message) } finally { setBusy(false) }
  }
  if (!data) return <p role={error ? 'alert' : 'status'}>{error || 'Loading course…'}</p>
  return <div>
    <nav className="tabs" aria-label="Course workspace">{tabs.filter(t => writable || t !== 'Generate').map(t =>
      <button key={t} aria-current={tab === t ? 'page' : undefined} onClick={() => setTab(t)}>{t}</button>)}</nav>
    {error && <p className="error" role="alert">{error}</p>}
    <div aria-busy={busy}>
      {tab === 'Curriculum' && <>
        <Panel title="Course structure">
          {writable && <Rename value={course.title} label="course title" onSave={title => run(async () => {
            await api(base, 'PUT', { title }); await refreshCourses()
          })} />}
          <ul>{data.years.map(y => <li key={y.id}>{name(y)}
            {writable && <Rename value={name(y)} label="academic year" onSave={text =>
              run(() => api(base + '/structure/years/' + y.id, 'PUT', { text }))} />}
            <ul>{data.topics.filter(t => t.year_id === y.id).map(t => <li key={t.id}>{name(t)}
              {writable && <Rename value={name(t)} label="topic" onSave={text =>
                run(() => api(base + '/structure/topics/' + t.id, 'PUT', { text }))} />}
            </li>)}</ul>
          </li>)}</ul>
          {writable && ([['years', 'Academic year', []], ['topics', 'Topic', data.years],
            ['objectives', 'Learning objective', data.topics]] as const).map(([kind, label, parents]) =>
            <StructureForm key={kind} type={label} parents={[...parents]} save={(text, parent) =>
              run(() => api(base + '/structure/' + kind, 'POST', { text, parent }))} />)}
        </Panel>
        <Panel title="Objective coverage">{data.objectives.map(o => <div key={o.id}>
          <Mapping objective={o} sources={data.sources} writable={writable}
            save={source_ids => void run(() => api(base + '/objectives/' + o.id + '/sources', 'PUT', { source_ids }))} />
          {writable && <Rename value={name(o)} label="learning objective" onSave={text =>
            run(() => api(base + '/structure/objectives/' + o.id, 'PUT', { text }))} />}
        </div>)}</Panel>
        {writable && <Panel title="Course enrollment"><form className="inline" onSubmit={e => {
          e.preventDefault(); const form = e.currentTarget; const username = new FormData(form).get('username')
          void run(async () => { await api(base + '/enrollments', 'POST', { username }); form.reset() })
        }}><input aria-label="Student username" placeholder="Student username" name="username" required /><button>Enroll student</button></form></Panel>}
      </>}
      {tab === 'Sources' && <Sources data={data} base={base} run={run} writable={writable} uploadMiB={uploadMiB} />}
      {tab === 'Generate' && <Generator data={data} base={base} run={run} />}
      {tab === 'Question bank' && <Bank data={data} base={base} run={run} actor={actor} />}
      {tab === 'Analytics' && <Panel title="Formative activity">
        <p>Session counts and rubric totals for course practice.</p>
        {data.analytics.length ? <div className="table-scroll" tabIndex={0} role="region" aria-label="Formative activity table"><table><thead><tr>{['Mode', 'Language', 'State', 'Sessions', 'Turns', 'Average / 100'].map(t => <th key={t} scope="col">{t}</th>)}</tr></thead>
          <tbody>{data.analytics.map(a => <tr key={a.mode + a.language + a.state}>
            <td>{a.mode}</td><td>{a.language}</td><td>{a.state}</td><td>{a.sessions}</td><td>{a.turns}</td><td>{a.average ?? '—'}</td>
          </tr>)}</tbody></table></div> : <p>No oral sessions yet.</p>}
      </Panel>}
      {tab === 'Audit' && <Panel title="Course audit trail"><ul className="rows">{data.audit.map(entry => <li key={entry.id}>
        <div><strong>{entry.action}</strong><small>{entry.username} · {new Date(entry.at).toLocaleString()}</small></div>
      </li>)}</ul></Panel>}
    </div>
  </div>
}
