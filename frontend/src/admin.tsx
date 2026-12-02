import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { api } from './api'
import type { Actor, Course } from './api'

type Account = { id: number; username: string; role: string; disabled: boolean }
type ManagedCourse = Course & { owner: number; professor_ids: number[] }
const roles = ['professor', 'student', 'auditor', 'administrator']

function CourseFields({ course, accounts }: { course: ManagedCourse | null; accounts: Account[] }) {
  const [owner, setOwner] = useState(course?.owner ?? 0)
  const [additional, setAdditional] = useState(course?.professor_ids ?? [])
  const professors = accounts.filter(account => account.role === 'professor')
  const available = professors.filter(account => !account.disabled && account.id !== owner)
  return <>
    <div className="grid">
      <label>Course title<input name="title" defaultValue={course?.title} required /></label>
      <label>Lead professor<select name="owner" required value={owner || ''} onChange={event => setOwner(Number(event.target.value))}>
        <option value="">Choose a professor</option>
        {professors.filter(account => !account.disabled || account.id === course?.owner).map(account =>
          <option key={account.id} value={account.id} disabled={account.disabled}>{account.username}{account.disabled ? ' (inactive)' : ''}</option>)}
      </select></label>
    </div>
    {available.length > 0 && <fieldset><legend>Additional professors</legend>
      {available.map(account => <label className="check" key={account.id}>
        <input type="checkbox" name="professor" value={account.id} checked={additional.includes(account.id)}
          onChange={event => {
            const checked = event.target.checked
            setAdditional(ids => checked ? [...ids, account.id] : ids.filter(id => id !== account.id))
          }} /> {account.username}
      </label>)}
    </fieldset>}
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
  const [course, setCourse] = useState<ManagedCourse | null>(null)
  const [working, setWorking] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [accountForm, setAccountForm] = useState(0)
  const selectedAccount = accounts?.find(account => account.id === accountId)
  const selectedCourse = course?.id === courseId ? course : null

  async function refreshAccounts() { setAccounts(await api<Account[]>('/accounts')) }

  useEffect(() => {
    if (open) void refreshAccounts().catch(e => setError(e.message))
  }, [open])

  useEffect(() => {
    if (!courseId) return
    const controller = new AbortController()
    void api<ManagedCourse>('/courses/' + courseId, 'GET', undefined, controller.signal).then(setCourse)
      .catch(e => { if (!controller.signal.aborted) setError(e.message) })
    return () => controller.abort()
  }, [courseId])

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
      username: values.get('username'), role: values.get('role'), password: values.get('password') || null,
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
      return accountId ? 'Account updated.' : 'Account created.'
    })
  }

  function deactivateAccount(account: Account) {
    if (!window.confirm('Deactivate ' + account.username + '? This ends their current sessions.')) return
    void run(async () => {
      await api('/accounts/' + account.id, 'DELETE')
      setAccounts(previous => previous?.map(row => row.id === account.id ? { ...row, disabled: true } : row) ?? null)
      setAccountForm(value => value + 1)
      return 'Account deactivated.'
    })
  }

  function saveCourse(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const values = new FormData(event.currentTarget)
    const data = { title: values.get('title'), owner: Number(values.get('owner')), professor_ids: values.getAll('professor').map(Number) }
    void run(async () => {
      const row = await api<Course>(courseId ? '/courses/' + courseId : '/courses', courseId ? 'PUT' : 'POST', data)
      if (courseId) setCourse(await api<ManagedCourse>('/courses/' + row.id))
      else setCourseId(row.id)
      await refreshCourses()
      selectCourse(row.id)
      return courseId ? 'Course updated.' : 'Course created.'
    })
  }

  function archiveCourse(course: ManagedCourse) {
    if (!window.confirm('Archive ' + course.title + '? It will disappear from course lists.')) return
    void run(async () => {
      await api('/courses/' + course.id, 'DELETE')
      setCourseId(0)
      setCourse(null)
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
        <label>Account<select value={accountId} disabled={working} onChange={event => setAccountId(Number(event.target.value))}>
          <option value={0}>New account</option>
          {accounts.map(account => <option key={account.id} value={account.id}>{account.username} · {account.role}{account.disabled ? ' (inactive)' : ''}</option>)}
        </select></label>
        <form key={accountId + ':' + accountForm} onSubmit={saveAccount}>
          <fieldset disabled={working}>
            <label>Username<input name="username" defaultValue={selectedAccount?.username} required /></label>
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
        <label>Course to manage<select value={courseId} disabled={working} onChange={event => setCourseId(Number(event.target.value))}>
          <option value={0}>New course</option>
          {courses.map(item => <option key={item.id} value={item.id}>{item.title}</option>)}
        </select></label>
        {courseId && !selectedCourse ? <p role="status">{error ? 'Course unavailable.' : 'Loading course…'}</p> :
          <form onSubmit={saveCourse}>
            <fieldset disabled={working}>
              <CourseFields key={selectedCourse ? JSON.stringify(selectedCourse) : 'new'} course={selectedCourse} accounts={accounts} />
              <div className="toolbar">
                <button>{courseId ? 'Save course' : 'Create course'}</button>
                {selectedCourse && <button type="button" className="secondary" onClick={() => archiveCourse(selectedCourse)}>Archive course</button>}
              </div>
            </fieldset>
          </form>}
      </section>
    </div> : !error && <p role="status">Loading accounts…</p>)}
  </details>
}
