import { useState } from 'react'
import type { FormEvent } from 'react'
import { api } from '../api'
import type { Actor, Course } from '../api'
import { Avatar } from '../avatar'
import type { AvatarSpec } from '../avatar'
import { Professor } from '../professor'
import type { Account } from './accounts'
import { accountLabel } from './accounts'
import { AvatarStudio } from './avatarStudio'
import { VoiceStudio } from './voiceStudio'
import type { LibraryAvatar } from './avatarStudio'
import { AvatarPreview, VoiceSample, toSpec } from './preview'
import { Messages, Section, useResource, useTask, when } from './ui'

type CourseRecord = Course & {
  archived_at: string | null; students: number; published: number; sessions: number; live: number;
  avatar_id: number | null; voice_en: string | null; voice_it: string | null; professor_ids: number[]; owner: number;
}
type Voice = { id: string; label: string; default: boolean }
type Voices = { available: boolean; en: Voice[]; it: Voice[] }
const TABS = ['Details', 'Avatar and voice', 'Workspace'] as const

export function Courses({ actor, refreshCourses, uploadMiB }: { actor: Actor; refreshCourses: () => Promise<void>; uploadMiB: number }) {
  const { data: records, error, reload } = useResource<CourseRecord[]>('/admin/courses')
  const { data: accounts } = useResource<Account[]>('/accounts')
  const library = useResource<LibraryAvatar[]>('/admin/avatars', 0)
  const task = useTask()
  const [selected, setSelected] = useState<number | null>(null)
  const [tab, setTab] = useState<typeof TABS[number]>('Details')
  const [search, setSearch] = useState('')
  const [showArchived, setShowArchived] = useState(false)
  const [view, setView] = useState<'courses' | 'studio' | 'voices'>('courses')
  if (!records || !accounts) return <><Messages error={error} />{!error && <p role="status">Loading courses…</p>}</>
  const professors = accounts.filter(row => row.role === 'professor').sort((a, b) => accountLabel(a).localeCompare(accountLabel(b)))
  const names = new Map(professors.map(row => [row.id, accountLabel(row)]))
  const course = records.find(row => row.id === selected) ?? null
  const query = search.trim().toLocaleLowerCase()
  const visible = records.filter(row => (showArchived || !row.archived_at) && row.title.toLocaleLowerCase().includes(query))

  async function refresh() { await Promise.all([reload(), refreshCourses()]) }

  function act(path: string, method: string, message: string, confirmText?: string, after?: () => void) {
    if (confirmText && !confirm(confirmText)) return
    void task.run(async () => { await api(path, method); after?.(); await refresh(); return message })
  }

  return <>
    <div className="tabs" role="tablist" aria-label="Course administration">
      <button role="tab" aria-selected={view === 'courses'} aria-current={view === 'courses' ? 'page' : undefined} onClick={() => setView('courses')}>Courses</button>
      <button role="tab" aria-selected={view === 'studio'} aria-current={view === 'studio' ? 'page' : undefined} onClick={() => setView('studio')}>Avatar studio</button>
      <button role="tab" aria-selected={view === 'voices'} aria-current={view === 'voices' ? 'page' : undefined} onClick={() => setView('voices')}>Voice studio</button>
    </div>
    <Messages error={error || task.error} notice={task.notice} />
    {view === 'voices' ? <VoiceStudio /> : view === 'studio' ? <AvatarStudio library={library} /> : <div className="split">
      <Section title="Course list" actions={<button className="secondary" onClick={() => { setSelected(null); setTab('Details') }}>New course</button>}>
        <label>Search courses<input type="search" value={search} onChange={e => setSearch(e.target.value)} /></label>
        <label className="check"><input type="checkbox" checked={showArchived} onChange={e => setShowArchived(e.target.checked)} /> Show archived courses</label>
        <ul className="rows directory-list tall">{visible.map(row => <li key={row.id} className={row.id === selected ? 'selected' : ''}>
          <span>{row.title}{row.archived_at && <span className="badge">Archived</span>}{row.synthetic && <span className="badge">Synthetic</span>}
            <small>Lead · {names.get(row.owner) ?? '—'} · {row.students} {row.students === 1 ? 'student' : 'students'} · {row.published} published</small></span>
          <button className="secondary small" onClick={() => { setSelected(row.id); if (row.archived_at) setTab('Details') }}
            aria-label={'Manage ' + row.title}>Manage</button>
        </li>)}</ul>
        {!visible.length && <p className="muted">No courses match.</p>}
      </Section>
      <div>
        {course && <div className="tabs" role="tablist" aria-label={course.title}>
          {TABS.map(name => <button key={name} role="tab" aria-selected={tab === name} aria-current={tab === name ? 'page' : undefined}
            disabled={!!course.archived_at && name !== 'Details'} onClick={() => setTab(name)}>{name}</button>)}
        </div>}
        {(!course || tab === 'Details') && <Section title={course ? course.title : 'Create a course'}>
          {course?.archived_at && <p className="notice">Archived on {when(course.archived_at)}. Restore it to edit it or make it visible again.</p>}
          {!course?.archived_at && <CourseForm key={course ? course.id + JSON.stringify(course.professor_ids) + course.owner : 'new'}
            course={course} professors={professors} working={task.working}
            save={data => task.run(async () => {
              const row = await api<Course>(course ? '/courses/' + course.id : '/courses', course ? 'PUT' : 'POST', data)
              setSelected(row.id); await refresh()
              return course ? 'Course updated.' : 'Course created.'
            })} />}
          {course && <>
            <dl className="facts"><div><dt>Sessions</dt><dd>{course.sessions}</dd></div><div><dt>Live now</dt><dd>{course.live}</dd></div>
              <div><dt>Students</dt><dd>{course.students}</dd></div><div><dt>Published questions</dt><dd>{course.published}</dd></div></dl>
            <div className="toolbar">
              {course.archived_at
                ? <button className="secondary" disabled={task.working} onClick={() => act(`/admin/courses/${course.id}/restore`, 'POST', 'Course restored.')}>Restore course</button>
                : <button className="secondary" disabled={task.working} onClick={() => act('/courses/' + course.id, 'DELETE', 'Course archived.',
                  `Archive ${course.title}? It disappears from course lists and can be restored later.`)}>Archive course</button>}
              <button className="danger" disabled={task.working} onClick={() => act(`/admin/courses/${course.id}/record`, 'DELETE', 'Course deleted.',
                `Permanently delete ${course.title}? This cannot be undone. Courses with questions, sources or practice history can only be archived.`,
                () => setSelected(null))}>Delete permanently</button>
            </div>
          </>}
        </Section>}
        {course && !course.archived_at && tab === 'Avatar and voice' &&
          <Presentation key={course.id} course={course} library={library.data ?? []} saved={refresh} openStudio={() => setView('studio')}
            openVoices={() => setView('voices')} />}
        {course && !course.archived_at && tab === 'Workspace' &&
          <Professor key={course.id} actor={actor} course={course} refreshCourses={refresh} uploadMiB={uploadMiB} />}
      </div>
    </div>}
  </>
}

function CourseForm({ course, professors, working, save }: {
  course: CourseRecord | null; professors: Account[]; working: boolean;
  save: (data: { title: unknown; owner: number; professor_ids: number[] }) => Promise<void>;
}) {
  const [owner, setOwner] = useState(course?.owner ?? 0)
  const [additional, setAdditional] = useState(course?.professor_ids ?? [])
  const [search, setSearch] = useState('')
  const query = search.trim().toLocaleLowerCase()
  const active = professors.filter(row => !row.disabled)
  const matching = active.filter(row => [row.display_name, row.username].some(value => value?.toLocaleLowerCase().includes(query)))
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const title = new FormData(event.currentTarget).get('title')
    void save({ title, owner, professor_ids: additional.filter(id => id !== owner && active.some(row => row.id === id)) })
  }
  return <form onSubmit={submit}><fieldset disabled={working}>
    <label>Course title<input name="title" defaultValue={course?.title} required /></label>
    <label>Lead professor<select required value={owner || ''} onChange={e => setOwner(Number(e.target.value))}>
      <option value="">Choose a professor</option>
      {professors.filter(row => !row.disabled || row.id === owner).map(row => <option key={row.id} value={row.id} disabled={row.disabled}>
        {accountLabel(row)}{row.disabled ? ' (inactive)' : ''}</option>)}
    </select></label>
    <fieldset><legend>Additional professors</legend>
      <label>Find professors<input type="search" value={search} onChange={e => setSearch(e.target.value)} /></label>
      <div className="directory-list">{matching.filter(row => row.id !== owner).map(row => <label className="check" key={row.id}>
        <input type="checkbox" checked={additional.includes(row.id)}
          onChange={e => { const on = e.target.checked; setAdditional(ids => on ? [...ids, row.id] : ids.filter(id => id !== row.id)) }} />
        {accountLabel(row)}</label>)}</div>
      {!matching.length && <p className="muted">No active professors match.</p>}
    </fieldset>
    <p className="muted">Enroll students from Accounts, or from the course workspace.</p>
    <button>{course ? 'Save course' : 'Create course'}</button>
  </fieldset></form>
}

function Presentation({ course, library, saved, openStudio, openVoices }: {
  course: CourseRecord; library: LibraryAvatar[]; saved: () => Promise<void>; openStudio: () => void; openVoices: () => void;
}) {
  const { data: voices, error } = useResource<Voices>('/admin/voices')
  const task = useTask()
  const [avatarId, setAvatarId] = useState<number | null>(course.avatar_id)
  const [voiceEn, setVoiceEn] = useState(course.voice_en ?? '')
  const [voiceIt, setVoiceIt] = useState(course.voice_it ?? '')
  const ready = library.filter(row => row.state === 'ready')
  const chosen = ready.find(row => row.id === avatarId) ?? null
  const spec: AvatarSpec | null = chosen ? toSpec(chosen) : null
  return <Section title="Avatar and voice">
    <Messages error={error || task.error} notice={task.notice} />
    <p>Students see this avatar and hear these voices in spoken practice for <strong>{course.title}</strong>.
      Students are told when the avatar is AI-generated or an animated photo, and when the voice is a custom voice modelled on a real person.</p>
    <div className="presentation">
      <fieldset className="avatar-grid"><legend>Avatar</legend>
        <label className="avatar-choice"><input type="radio" name="avatar" checked={avatarId === null} onChange={() => setAvatarId(null)} />
          <Avatar spec={null} activity="idle" viseme={() => ({ open: 0, wide: 0, round: 0 })} size={84} /><span>Default examiner</span></label>
        {ready.map(row => <label key={row.id} className="avatar-choice">
          <input type="radio" name="avatar" checked={avatarId === row.id} onChange={() => setAvatarId(row.id)} />
          <Avatar spec={toSpec(row)} activity="idle" viseme={() => ({ open: 0, wide: 0, round: 0 })} size={84} />
          <span>{row.name}<small>{row.style}</small></span></label>)}
      </fieldset>
      <div className="preview-column">
        <AvatarPreview spec={spec} voice={voiceEn} language="en" />
        <button className="secondary" onClick={openStudio}>Create avatars in the studio</button>
      </div>
    </div>
    {voices && !voices.available && <p className="notice">The speech model is not installed, so voices cannot be listed. Run <code>./aiuto models</code> on the host.</p>}
    {voices?.available && <div className="grid">
      <VoicePicker label="English voice" language="en" voices={voices.en} value={voiceEn} change={setVoiceEn} />
      <VoicePicker label="Italian voice" language="it" voices={voices.it} value={voiceIt} change={setVoiceIt} />
    </div>}
    <div className="toolbar">
      <button disabled={task.working} onClick={() => void task.run(async () => {
        await api(`/admin/courses/${course.id}/presentation`, 'PUT', { avatar_id: avatarId, voice_en: voiceEn || null, voice_it: voiceIt || null })
        await saved()
        return 'Avatar and voices saved for this course.'
      })}>Save avatar and voices</button>
      <button className="secondary" onClick={openVoices}>Create voices from speech samples</button>
    </div>
  </Section>
}

function VoicePicker({ label, language, voices, value, change }: {
  label: string; language: 'en' | 'it'; voices: Voice[]; value: string; change: (value: string) => void;
}) {
  const fallback = voices.find(row => row.default)
  return <div>
    <label>{label}<select value={value} onChange={e => change(e.target.value)}>
      <option value="">Default{fallback ? ` (${fallback.label})` : ''}</option>
      {voices.map(row => <option key={row.id} value={row.id}>{row.label}</option>)}
    </select></label>
    <VoiceSample voice={value || fallback?.id || ''} language={language} />
  </div>
}

