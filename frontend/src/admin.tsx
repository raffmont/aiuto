import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { api } from './api'
import type { Actor, Course } from './api'

type Account = { id: number; username: string; display_name: string | null; role: string; disabled: boolean }
const roles = ['professor', 'student', 'auditor', 'administrator']

function accountLabel(account: Account) {
  return account.display_name ? `${account.display_name} (${account.username})` : account.username
}

function matchesProfessor(account: Account, query: string) {
  return [account.display_name, account.username].some(value => value?.toLocaleLowerCase().includes(query))
}

function CourseFields({ course, professors }: { course: Course | null; professors: Account[] }) {
  const [owner, setOwner] = useState(course?.owner ?? 0)
  const [additional, setAdditional] = useState(course?.professor_ids ?? [])
  const [search, setSearch] = useState('')
  const query = search.trim().toLocaleLowerCase()
  const matching = professors.filter(account => !account.disabled && matchesProfessor(account, query))
  const available = matching.filter(account => account.id !== owner)
  return <>
    <label>Course title<input name="title" defaultValue={course?.title} required /></label>
    <label>Find professors by name or username
      <input type="search" value={search} onChange={event => setSearch(event.target.value)} />
    </label>
    <label>Lead professor<select name="owner" required value={owner || ''} onChange={event => setOwner(Number(event.target.value))}>
      <option value="">Choose a professor</option>
      {professors.filter(account => account.id === owner || matching.includes(account)).map(account =>
        <option key={account.id} value={account.id} disabled={account.disabled}>
          {accountLabel(account)}{account.disabled ? ' (inactive)' : ''}
        </option>)}
    </select></label>
    <fieldset><legend>Additional professors</legend>
      {additional.filter(id => id !== owner && professors.some(account => account.id === id && !account.disabled)).map(id =>
        <input key={id} type="hidden" name="professor" value={id} />)}
      {available.length ? available.map(account => <label className="check" key={account.id}>
        <input type="checkbox" checked={additional.includes(account.id)}
          onChange={event => {
            const checked = event.target.checked
            setAdditional(ids => checked ? [...ids, account.id] : ids.filter(id => id !== account.id))
          }} /> {accountLabel(account)}
      </label>) : <p>{query ? 'No other active professors match this search.' : 'No other active professors are available.'}</p>}
    </fieldset>
  </>
}

export function Administration({ actor, courses, refreshCourses, selectCourse, updateIdentity }: {
  actor: Actor; courses: Course[]; refreshCourses: () => Promise<void>; selectCourse: (id: number) => void;
  updateIdentity: (actor: Actor) => void;
}) {
  const [open, setOpen] = useState(false)
  const [accounts, setAccounts] = useState<Account[] | null>(null)
  const [accountId, setAccountId] = useState(0)
  const [courseId, setCourseId] = useState(0)
  const [professorSearch, setProfessorSearch] = useState('')
  const [courseSearch, setCourseSearch] = useState('')
  const [working, setWorking] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [accountForm, setAccountForm] = useState(0)
  const selectedAccount = accounts?.find(account => account.id === accountId)
  const selectedCourse = courses.find(course => course.id === courseId) ?? null
  const professors = (accounts ?? []).filter(account => account.role === 'professor')
    .sort((left, right) => accountLabel(left).localeCompare(accountLabel(right)))
  const matchingProfessors = professors.filter(account => matchesProfessor(account, professorSearch.trim().toLocaleLowerCase()))
  const matchingCourses = courses.filter(course => course.title.toLocaleLowerCase().includes(courseSearch.trim().toLocaleLowerCase()))
  const professorLabels = new Map(professors.map(account => [account.id, accountLabel(account)]))

  async function refreshAccounts() { setAccounts(await api<Account[]>('/accounts')) }

  useEffect(() => {
    if (open) void refreshAccounts().catch(e => setError(e.message))
  }, [open])

  async function run(task: () => Promise<string>) {
    setWorking(true); setError(''); setNotice('')
    try { setNotice(await task()) }
    catch (e) { setError((e as Error).message) }
    finally { setWorking(false) }
  }

  function saveAccount(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const values = new FormData(event.currentTarget)
    const data = {
      username: values.get('username'), display_name: String(values.get('display_name') ?? '').trim() || null,
      role: values.get('role'), password: values.get('password') || null,
    }
    void run(async () => {
      const row = accountId ? await api<Account>('/accounts/' + accountId, 'PUT', {
        ...data, disabled: values.has('disabled'),
      }) : await api<Account>('/accounts', 'POST', data)
      setAccounts(previous => [...(previous ?? []).filter(account => account.id !== row.id), row]
        .sort((left, right) => left.username.localeCompare(right.username)))
      if (row.id === actor.id) updateIdentity({ ...actor, username: row.username })
      setAccountId(row.id)
      setAccountForm(value => value + 1)
      if (selectedAccount?.role === 'professor') await refreshCourses()
      return accountId ? 'Account updated.' : 'Account created.'
    })
  }

  function deactivateAccount(account: Account) {
    if (!window.confirm('Deactivate ' + account.username + '? This ends their current sessions.')) return
    void run(async () => {
      await api('/accounts/' + account.id, 'DELETE')
      setAccounts(previous => previous?.map(row => row.id === account.id ? { ...row, disabled: true } : row) ?? null)
      setAccountForm(value => value + 1)
      if (account.role === 'professor') await refreshCourses()
      return 'Account deactivated.'
    })
  }

  function saveCourse(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const values = new FormData(event.currentTarget)
    const data = { title: values.get('title'), owner: Number(values.get('owner')), professor_ids: values.getAll('professor').map(Number) }
    void run(async () => {
      const row = await api<Course>(selectedCourse ? '/courses/' + selectedCourse.id : '/courses', selectedCourse ? 'PUT' : 'POST', data)
      setCourseId(row.id)
      await refreshCourses()
      selectCourse(row.id)
      return selectedCourse ? 'Course updated.' : 'Course created.'
    })
  }

  function archiveCourse(course: Course) {
    if (!window.confirm('Archive ' + course.title + '? It will disappear from course lists.')) return
    void run(async () => {
      await api('/courses/' + course.id, 'DELETE')
      setCourseId(0)
      await refreshCourses()
      return 'Course archived.'
    })
  }

  return <details className="administration" onToggle={event => setOpen(event.currentTarget.open)}>
    <summary>Account and course administration</summary>
    {error && <p className="error" role="alert">{error}</p>}
    {notice && <p role="status">{notice}</p>}
    {open && (accounts ? <div className="grid">
      <section className="panel" aria-labelledby="accounts-heading">
        <h2 id="accounts-heading">Accounts</h2>
        <section aria-labelledby="professors-heading">
          <h3 id="professors-heading">Professors</h3>
          <label>Search the professor list
            <input type="search" value={professorSearch} onChange={event => setProfessorSearch(event.target.value)} />
          </label>
          {matchingProfessors.length ? <ul className="rows directory-list">
            {matchingProfessors.map(account => <li key={account.id}>
              <span>{accountLabel(account)}{account.disabled && <small>Inactive</small>}</span>
              <button type="button" className="secondary" disabled={working} onClick={() => setAccountId(account.id)}
                aria-label={'Edit ' + accountLabel(account)}>Edit</button>
            </li>)}
          </ul> : <p>{professors.length ? 'No professors match this search.' : 'No professor accounts yet.'}</p>}
        </section>
        <label>Account<select value={accountId} disabled={working} onChange={event => setAccountId(Number(event.target.value))}>
          <option value={0}>New account</option>
          {accounts.map(account => <option key={account.id} value={account.id}>{accountLabel(account)} · {account.role}{account.disabled ? ' (inactive)' : ''}</option>)}
        </select></label>
        <form key={accountId + ':' + accountForm} onSubmit={saveAccount}>
          <fieldset disabled={working}>
            <label>Username<input name="username" defaultValue={selectedAccount?.username} required /></label>
            <label>Display name<input name="display_name" maxLength={160} defaultValue={selectedAccount?.display_name ?? ''} /></label>
            <label>Role<select name="role" defaultValue={selectedAccount?.role} aria-disabled={accountId === actor.id}
              onChange={event => { if (accountId === actor.id) event.currentTarget.value = actor.role }}>
              {roles.map(role => <option key={role} disabled={accountId === actor.id && role !== actor.role}>{role}</option>)}
            </select></label>
            <label>{accountId ? 'New password' : 'Password'}
              <small>{accountId ? 'Leave blank to keep the current sign-in settings.' : 'Leave blank for an SSO-only account.'}</small>
              <input name="password" type="password" minLength={14} autoComplete="new-password" />
            </label>
            {selectedAccount && accountId !== actor.id && <label className="check">
              <input key={String(selectedAccount.disabled)} type="checkbox" name="disabled" defaultChecked={selectedAccount.disabled} /> Inactive account
            </label>}
            <div className="toolbar">
              <button>{accountId ? 'Save account' : 'Create account'}</button>
              {selectedAccount && accountId !== actor.id && !selectedAccount.disabled &&
                <button type="button" className="secondary" onClick={() => deactivateAccount(selectedAccount)}>Deactivate account</button>}
            </div>
          </fieldset>
        </form>
      </section>
      <section className="panel" aria-labelledby="courses-heading">
        <h2 id="courses-heading">Courses</h2>
        <label>Search courses
          <input type="search" value={courseSearch} onChange={event => setCourseSearch(event.target.value)} />
        </label>
        {matchingCourses.length ? <ul className="rows directory-list">
          {matchingCourses.map(item => {
            const lead = item.owner === undefined ? undefined : professorLabels.get(item.owner)
            const additional = (item.professor_ids ?? []).map(id => professorLabels.get(id)).filter(Boolean)
            return <li key={item.id}>
              <span>{item.title}{item.synthetic && <small>Synthetic course</small>}
                {lead && <small>Lead professor · {lead}</small>}
                {additional.length > 0 && <small>Additional professors · {additional.join(', ')}</small>}
              </span>
              <button type="button" className="secondary" disabled={working} onClick={() => setCourseId(item.id)}
                aria-label={'Manage ' + item.title}>Manage</button>
            </li>
          })}
        </ul> : <p>{courses.length ? 'No courses match this search.' : 'No active courses yet.'}</p>}
        {selectedCourse && <button type="button" className="secondary" disabled={working}
          onClick={() => setCourseId(0)}>New course</button>}
        <form onSubmit={saveCourse}>
          <fieldset disabled={working}>
            <CourseFields key={selectedCourse ? JSON.stringify(selectedCourse) : 'new'} course={selectedCourse} professors={professors} />
            <div className="toolbar">
              <button>{selectedCourse ? 'Save course' : 'Create course'}</button>
              {selectedCourse && <button type="button" className="secondary" onClick={() => archiveCourse(selectedCourse)}>Archive course</button>}
            </div>
          </fieldset>
        </form>
      </section>
    </div> : !error && <p role="status">Loading accounts…</p>)}
  </details>
}
