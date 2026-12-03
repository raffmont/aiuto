import { useState } from 'react'
import type { FormEvent } from 'react'
import { api, download } from '../api'
import type { Course } from '../api'
import { Messages, Section, useResource, useTask, when } from './ui'

type Overview = {
  courses: { id: number; title: string; exportable: number; last_export: string | null; last_import: string | null }[];
  imports: { id: number; course_id: number; course: string; name: string; imported: number; flagged: number; sha256: string | null }[];
  exports: { id: number; course_id: number; course: string; username: string; count: number; at: string }[];
}
type ImportResult = { imported: number; flagged: { name: string; type: string; reason?: string }[]; sha256: string }
const VIEWS = ['Import and export', 'Synchronization', 'APIs'] as const

export function Moodle({ courses }: { courses: Course[] }) {
  const { data, error, reload } = useResource<Overview>('/admin/moodle')
  const task = useTask()
  const [view, setView] = useState<typeof VIEWS[number]>('Import and export')
  const [courseId, setCourseId] = useState(courses[0]?.id ?? 0)
  const [result, setResult] = useState<ImportResult | null>(null)

  function upload(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = event.currentTarget
    void task.run(async () => {
      setResult(null)
      const value = await api<ImportResult>(`/courses/${courseId}/sources`, 'POST', new FormData(form))
      setResult(value); form.reset(); await reload()
      return `Imported ${value.imported} question(s) as drafts for review.`
    })
  }

  return <>
    <div className="tabs" role="tablist" aria-label="Moodle integration">
      {VIEWS.map(name => <button key={name} role="tab" aria-selected={view === name} aria-current={view === name ? 'page' : undefined}
        onClick={() => setView(name)}>{name}</button>)}
    </div>
    <Messages error={error || task.error} notice={task.notice} />
    {view === 'Import and export' && <>
      <div className="grid two">
        <Section title="Import Moodle XML">
          <form onSubmit={upload}><fieldset disabled={task.working || !courses.length}>
            <label>Course<select value={courseId} onChange={e => setCourseId(Number(e.target.value))}>
              {courses.map(course => <option key={course.id} value={course.id}>{course.title}</option>)}</select></label>
            <label>Question language<select name="language"><option value="en">English</option><option value="it">Italian</option></select></label>
            <label>Moodle XML file<input name="file" type="file" accept=".xml,application/xml,text/xml" required /></label>
            <p className="muted">Multiple-choice, true/false and essay questions become drafts. Other types are listed for manual handling. Nothing is published until a professor approves it.</p>
            <button>Import questions</button>
          </fieldset></form>
          {result && result.flagged.length > 0 && <>
            <h3>Not imported ({result.flagged.length})</h3>
            <ul>{result.flagged.map((row, index) => <li key={index}>{row.name} <small>{row.type}{row.reason && ' · ' + row.reason}</small></li>)}</ul>
          </>}
        </Section>
        <Section title="Export to Moodle">
          {data ? <ul className="rows compact">{data.courses.map(row => <li key={row.id}>
            <span>{row.title}<small>{row.exportable} published · last export {when(row.last_export)}</small></span>
            <button className="secondary small" disabled={!row.exportable || task.working} onClick={() => void task.run(async () => {
              await download(`/courses/${row.id}/moodle.xml`, `aiuto-${row.id}-moodle.xml`); await reload()
              return 'Export downloaded. Import it in Moodle’s question bank with the Moodle XML format.'
            })}>Download XML</button>
          </li>)}</ul> : <p role="status">Loading…</p>}
          <p className="muted">Exports contain the active publications, with oral questions as essays that carry the model answer as grader guidance. Treat the file as assessment material.</p>
        </Section>
      </div>
      {data && <div className="grid two">
        <Section title="Import history">
          {data.imports.length ? <div className="table-scroll" tabIndex={0}><table>
            <thead><tr><th>Course</th><th>File</th><th>Imported</th><th>Not imported</th><th>SHA-256</th></tr></thead>
            <tbody>{data.imports.map(row => <tr key={row.id}><td>{row.course}</td><td>{row.name}</td><td>{row.imported}</td>
              <td>{row.flagged}</td><td className="code small-text" title={row.sha256 ?? ''}>{row.sha256?.slice(0, 12) ?? '—'}</td></tr>)}</tbody>
          </table></div> : <p className="muted">No Moodle imports yet.</p>}
        </Section>
        <Section title="Export history">
          {data.exports.length ? <div className="table-scroll" tabIndex={0}><table>
            <thead><tr><th>Course</th><th>By</th><th>Questions</th><th>When</th></tr></thead>
            <tbody>{data.exports.map(row => <tr key={row.id}><td>{row.course}</td><td>{row.username}</td><td>{row.count}</td><td>{when(row.at)}</td></tr>)}</tbody>
          </table></div> : <p className="muted">No exports yet.</p>}
        </Section>
      </div>}
    </>}
    {view === 'Synchronization' && <Section title="Synchronization procedure">
      <p>AIuto and Moodle exchange question banks as Moodle XML files. Synchronization is a deliberate, manual procedure. AIuto keeps no
        cross-system question IDs, runs no scheduled transfers and does not propagate retirements to Moodle.</p>
      <ol className="steps">
        <li>Decide which system holds the authoritative version of each question.</li>
        <li>To bring Moodle questions into AIuto, export a category from Moodle as Moodle XML and import it above. Review the drafts and the list of questions that were not imported.</li>
        <li>To send AIuto publications to Moodle, download the course export above and import it into a staging category in Moodle first.</li>
        <li>Compare representative questions, including multiple-answer fractions and essay grading guidance, before moving them to the category a quiz uses.</li>
        <li>Importing the same file again creates more drafts in AIuto, and retiring a question in AIuto does not remove it from Moodle. Retire or delete counterparts in each system under local policy.</li>
      </ol>
      {data && <table><thead><tr><th>Course</th><th>Last import from Moodle</th><th>Last export to Moodle</th></tr></thead>
        <tbody>{data.courses.map(row => <tr key={row.id}><td>{row.title}</td><td>{when(row.last_import)}</td><td>{when(row.last_export)}</td></tr>)}</tbody></table>}
    </Section>}
    {view === 'APIs' && <Section title="APIs for question exchange">
      <p>The exchange needs no Moodle plugin, web-service token or shared database. These AIuto endpoints, used by this page, can also be
        scripted with a signed-in staff session. Changes need the session cookie, an allowed <code>Origin</code> and the
        <code> X-CSRF-Token</code> header.</p>
      <table><thead><tr><th>Purpose</th><th>Method and path</th><th>Who</th></tr></thead><tbody>
        <tr><td>Export active publications as Moodle XML</td><td className="code">GET /api/courses/&#123;id&#125;/moodle.xml</td><td>Administrators, course professors, auditors</td></tr>
        <tr><td>Import Moodle XML as drafts (multipart <code>file</code>, <code>language</code>)</td><td className="code">POST /api/courses/&#123;id&#125;/sources</td><td>Administrators, course professors</td></tr>
        <tr><td>Import and export history</td><td className="code">GET /api/admin/moodle</td><td>Administrators</td></tr>
      </tbody></table>
      <p className="muted">Moodle web services (REST tokens) are not used. Connecting AIuto to a Moodle site’s web-service API would need a separate decision on accounts, tokens and data protection.</p>
    </Section>}
  </>
}
