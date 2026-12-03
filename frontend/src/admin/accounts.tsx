import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { api } from '../api'
import type { Actor, Course } from '../api'
import { Messages, Section, useResource, useTask } from './ui'

export type Account = { id: number; username: string; display_name: string | null; email: string | null; role: string; disabled: boolean }
type Links = { role: string; course_ids: number[]; led_course_ids: number[] }
const ROLES = ['professor', 'student', 'auditor', 'administrator']

export const accountLabel = (account: Account) =>
  account.display_name ? `${account.display_name} (${account.username})` : account.username

export function Accounts({ actor, courses, refreshCourses, updateIdentity }: {
  actor: Actor; courses: Course[]; refreshCourses: () => Promise<void>; updateIdentity: (actor: Actor) => void;
}) {
  const { data: accounts, error, setData, reload } = useResource<Account[]>('/accounts')
  const task = useTask()
  const [selected, setSelected] = useState(0)
  const [search, setSearch] = useState('')
  const [role, setRole] = useState('')
  const [status, setStatus] = useState('active')
  const [formKey, setFormKey] = useState(0)
  if (!accounts) return <><Messages error={error} />{!error && <p role="status">Loading accounts…</p>}</>
  const account = accounts.find(row => row.id === selected)
  const query = search.trim().toLocaleLowerCase()
  const visible = accounts.filter(row => (!role || row.role === role)
    && (status === 'all' || (status === 'active') !== row.disabled)
    && (!query || [row.username, row.display_name, row.email].some(value => value?.toLocaleLowerCase().includes(query))))

  function replace(row: Account) {
    setData(rows => [...(rows ?? []).filter(item => item.id !== row.id), row].sort((a, b) => a.username.localeCompare(b.username)))
  }

  function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    const data = {
      username: form.get('username'), display_name: String(form.get('display_name') ?? '').trim() || null,
      email: String(form.get('email') ?? '').trim() || null, role: form.get('role'), password: form.get('password') || null,
    }
    void task.run(async () => {
      const row = account
        ? await api<Account>('/accounts/' + account.id, 'PUT', { ...data, disabled: form.has('disabled') })
        : await api<Account>('/accounts', 'POST', { ...data, invite: form.has('invite') })
      replace(row)
      if (row.id === actor.id) updateIdentity({ ...actor, username: row.username })
      setSelected(row.id); setFormKey(value => value + 1)
      if (account?.role === 'professor' || row.role === 'professor') await refreshCourses()
      return account ? 'Account updated.' : form.has('invite') ? 'Account created and invitation queued.' : 'Account created.'
    })
  }

  function deactivate(row: Account) {
    if (!confirm(`Deactivate ${row.username}? This ends their current sessions.`)) return
    void task.run(async () => {
      await api('/accounts/' + row.id, 'DELETE')
      replace({ ...row, disabled: true }); setFormKey(value => value + 1)
      if (row.role === 'professor') await refreshCourses()
      return 'Account deactivated.'
    })
  }

  function reactivate(row: Account) {
    void task.run(async () => {
      replace(await api<Account>('/accounts/' + row.id, 'PUT', { username: row.username, role: row.role, disabled: false }))
      setFormKey(value => value + 1)
      return 'Account reactivated.'
    })
  }

  function remove(row: Account) {
    if (!confirm(`Permanently delete ${row.username}? This cannot be undone. Accounts with recorded activity can only be deactivated.`)) return
    void task.run(async () => {
      await api('/accounts/' + row.id + '/record', 'DELETE')
      setSelected(0); await reload()
      return 'Account deleted.'
    })
  }

  return <>
    <Messages error={error || task.error} notice={task.notice} />
    <div className="split">
      <Section title="Users" actions={<button className="secondary" onClick={() => { setSelected(0); setFormKey(value => value + 1) }}>New account</button>}>
        <div className="filters">
          <label>Search<input type="search" value={search} onChange={e => setSearch(e.target.value)} placeholder="Name, username or email" /></label>
          <label>Role<select value={role} onChange={e => setRole(e.target.value)}><option value="">All roles</option>
            {ROLES.map(name => <option key={name}>{name}</option>)}</select></label>
          <label>Status<select value={status} onChange={e => setStatus(e.target.value)}>
            <option value="active">Active</option><option value="inactive">Inactive</option><option value="all">All</option></select></label>
        </div>
        <p className="muted" role="status">{visible.length} of {accounts.length} accounts</p>
        <ul className="rows directory-list tall">{visible.map(row => <li key={row.id} className={row.id === selected ? 'selected' : ''}>
          <span>{accountLabel(row)}<small>{row.role}{row.email && ' · ' + row.email}{row.disabled && ' · inactive'}</small></span>
          <button type="button" className="secondary small" onClick={() => setSelected(row.id)} aria-label={'Manage ' + accountLabel(row)}>Manage</button>
        </li>)}</ul>
      </Section>
      <div>
        <Section title={account ? 'Manage ' + accountLabel(account) : 'Create an account'}>
          <form key={selected + ':' + formKey} onSubmit={save}><fieldset disabled={task.working}>
            <div className="grid">
              <label>Username<input name="username" required defaultValue={account?.username} autoComplete="off" /></label>
              <label>Display name<input name="display_name" maxLength={160} defaultValue={account?.display_name ?? ''} /></label>
            </div>
            <div className="grid">
              <label>Email<small>Needed for invitations, password reset and notifications.</small>
                <input name="email" type="email" maxLength={254} defaultValue={account?.email ?? ''} /></label>
              <label>Role<select name="role" defaultValue={account?.role ?? 'student'} disabled={account?.id === actor.id}>
                {ROLES.map(name => <option key={name}>{name}</option>)}</select>
                {account?.id === actor.id && <input type="hidden" name="role" value={account.role} />}</label>
            </div>
            <label>{account ? 'New password' : 'Password'}
              <small>{account ? 'Leave blank to keep the current sign-in settings.' : 'At least 14 characters. Leave blank to invite by email or for SSO-only accounts.'}</small>
              <input name="password" type="password" minLength={14} autoComplete="new-password" /></label>
            {!account && <label className="check"><input type="checkbox" name="invite" /> Email an invitation to set the password</label>}
            {account && account.id !== actor.id && <label className="check">
              <input type="checkbox" name="disabled" defaultChecked={account.disabled} /> Inactive account</label>}
            <div className="toolbar">
              <button>{account ? 'Save account' : 'Create account'}</button>
              {account && account.id !== actor.id && (account.disabled
                ? <button type="button" className="secondary" onClick={() => reactivate(account)}>Reactivate</button>
                : <button type="button" className="secondary" onClick={() => deactivate(account)}>Deactivate</button>)}
              {account && !account.disabled && account.email && <button type="button" className="secondary"
                onClick={() => void task.run(async () => { await api('/accounts/' + account.id + '/invite', 'POST'); return 'Invitation queued.' })}>
                Send invitation</button>}
              {account && account.id !== actor.id && <button type="button" className="danger" onClick={() => remove(account)}>Delete permanently</button>}
            </div>
          </fieldset></form>
        </Section>
        {account && ['student', 'professor'].includes(account.role) && !account.disabled &&
          <CourseLinks key={account.id + ':' + account.role} account={account} courses={courses} refreshCourses={refreshCourses} />}
      </div>
    </div>
  </>
}

function CourseLinks({ account, courses, refreshCourses }: { account: Account; courses: Course[]; refreshCourses: () => Promise<void> }) {
  const [links, setLinks] = useState<Links | null>(null)
  const [chosen, setChosen] = useState<number[]>([])
  const [filter, setFilter] = useState('')
  const task = useTask()
  useEffect(() => {
    void api<Links>(`/accounts/${account.id}/courses`).then(value => { setLinks(value); setChosen(value.course_ids) })
      .catch(e => task.setError((e as Error).message))
  }, [account.id])
  const student = account.role === 'student'
  const query = filter.trim().toLocaleLowerCase()
  return <Section title={student ? 'Course enrollments' : 'Teaching assignments'}>
    <Messages error={task.error} notice={task.notice} />
    {!links ? <p role="status">Loading…</p> : <>
      <p className="muted">{student ? 'The student can practise in the selected courses.'
        : 'The professor teaches the selected courses in addition to the courses they lead. Change the lead professor from Courses.'}</p>
      <label>Filter courses<input type="search" value={filter} onChange={e => setFilter(e.target.value)} /></label>
      <fieldset className="directory-list" disabled={task.working}><legend className="sr-only">Courses</legend>
        {courses.filter(course => !query || course.title.toLocaleLowerCase().includes(query)).map(course => {
          const led = links.led_course_ids.includes(course.id)
          return <label key={course.id} className="check">
            <input type="checkbox" disabled={led} checked={led || chosen.includes(course.id)}
              onChange={e => { const on = e.target.checked; setChosen(ids => on ? [...ids, course.id] : ids.filter(id => id !== course.id)) }} />
            {course.title}{led && <small>&nbsp;(lead professor)</small>}
          </label>
        })}
      </fieldset>
      <button disabled={task.working} onClick={() => void task.run(async () => {
        const value = await api<Links>(`/accounts/${account.id}/courses`, 'PUT', { course_ids: chosen })
        setLinks(value); setChosen(value.course_ids)
        if (!student) await refreshCourses()
        return 'Course links saved.'
      })}>Save course links</button>
    </>}
  </Section>
}
