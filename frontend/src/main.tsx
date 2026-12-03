import { createRoot } from 'react-dom/client'
import { useCallback, useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { api, setActor } from './api'
import type { Actor, Course, SiteSettings } from './api'
import { AdminConsole, AdminMenu, useAdminSection } from './admin/console'
import { Privacy } from './privacy'
import { Professor } from './professor'
import { Student } from './student'
import './style.css'

function App() {
  const [actor, setIdentity] = useState<Actor | null>(null)
  const [courses, setCourses] = useState<Course[]>([])
  const [choice, setChoice] = useState<number | null>(null)
  const [error, setError] = useState(() => new URLSearchParams(location.search).get('sso') === 'failed'
    ? 'Academic sign-in could not be completed. Check your institutional account or contact support.' : '')
  const [settings, setSettings] = useState<SiteSettings | null>(null)
  const [logoFailed, setLogoFailed] = useState(false)
  const [settingsError, setSettingsError] = useState('')
  const content = useRef<HTMLElement>(null)
  const focusOnIdentityChange = useRef(false)
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState('')
  const course = courses.find(candidate => candidate.id === choice)
  const adminSection = useAdminSection()
  const [token] = useState(() => {
    const match = location.hash.match(/^#(reset|invite)=([A-Za-z0-9_-]{20,128})$/)
    return match ? { purpose: match[1], value: match[2] } : null
  })
  const [passwordView, setPasswordView] = useState<'sign-in' | 'forgot' | 'set'>(token ? 'set' : 'sign-in')

  function accept(identity: Actor | null) { setActor(identity); setIdentity(identity) }
  async function refreshCourses() {
    const list = await api<Course[]>('/courses')
    setCourses(list)
    setChoice(prev => list.some(c => c.id === prev) ? prev : list[0]?.id ?? null)
  }

  useEffect(() => { void api<Actor>('/me').then(accept).catch(() => accept(null)).finally(() => setLoading(false)) }, [])
  const reloadSite = useCallback(() => {
    void api<SiteSettings>('/site').then(value => {
      document.documentElement.dataset.theme = value.theme
      document.title = value.name + ' · Formative practice'
      setLogoFailed(false)
      setSettings(value)
    }).catch(() => setSettingsError('Unable to load site settings. Reload the page to try again.'))
  }, [])
  useEffect(() => {
    reloadSite()
    if (new URLSearchParams(location.search).has('sso')) history.replaceState(null, '', location.pathname + location.hash)
    if (token) history.replaceState(null, '', location.pathname + location.search)
  }, [])
  useEffect(() => {
    if (actor) void refreshCourses().catch(e => setError(e.message))
    if (focusOnIdentityChange.current) {
      focusOnIdentityChange.current = false
      content.current?.focus()
    }
  }, [actor])

  async function login(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const fields = new FormData(event.currentTarget)
    setBusy(true); setError('')
    try {
      const identity = await api<Actor>('/login', 'POST', { username: fields.get('username'), password: fields.get('password') })
      focusOnIdentityChange.current = true
      accept(identity)
    } catch (e) { setError((e as Error).message) } finally { setBusy(false) }
  }

  async function logout() {
    try { await api('/logout', 'POST'); focusOnIdentityChange.current = true; accept(null); setCourses([]); setChoice(null); setNotice(''); setError('') }
    catch (e) { setError((e as Error).message) }
  }

  function forgot(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const login = new FormData(event.currentTarget).get('login')
    setBusy(true); setError(''); setNotice('')
    void api<{ message: string }>('/password/forgot', 'POST', { login })
      .then(result => { setNotice(result.message); setPasswordView('sign-in') })
      .catch(e => setError(e.message)).finally(() => setBusy(false))
  }

  function setPassword(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const fields = new FormData(event.currentTarget)
    if (fields.get('password') !== fields.get('confirm')) { setError('The two passwords do not match.'); return }
    setBusy(true); setError(''); setNotice('')
    void api('/password/reset', 'POST', { token: token?.value, password: fields.get('password') })
      .then(() => { setNotice('Your password is set. Sign in with it now.'); setPasswordView('sign-in') })
      .catch(e => setError(e.message)).finally(() => setBusy(false))
  }

  function createCourse(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = event.currentTarget
    const title = new FormData(form).get('title')
    setError(''); setNotice('')
    void api<Course>('/courses', 'POST', { title }).then(async result => {
      form.reset()
      await refreshCourses()
      setChoice(result.id)
      setNotice('Course created.')
    }).catch(e => setError(e.message))
  }

  return <>
    <a className="skip" href="#content">Skip to content</a>
    <header className="top"><div className="wrap">
      <a href="/" className="brand">
        {settings?.logo && !logoFailed ? <img src={settings.logo} alt="" className="brand-logo" onError={() => setLogoFailed(true)} />
          : <span className="mark" aria-hidden="true">{Array.from(settings?.name || 'AIuto')[0]}</span>}
        <span>{settings?.name || 'AIuto'}</span>
      </a>
      {actor?.role === 'administrator' && <AdminMenu section={adminSection} />}
      {actor && <div className="identity"><span>{actor.username} <small>{actor.role}</small></span><button className="secondary" onClick={() => void logout()}>Sign out</button></div>}
    </div></header>
    <main ref={content} id="content" tabIndex={-1} className={'wrap ' + (!actor ? 'entry' : '')}>
      {settingsError ? <p role="alert" className="error">{settingsError}</p>
        : loading || !settings ? <p role="status">Loading…</p> : !actor ? <>
        <section className="welcome"><h1>Student tutoring</h1>
          {settings.tagline && <p className="tagline">{settings.tagline}</p>}
          <p>Practice assessments in English and Italian, or manage course material and review questions for formative use.</p>
        </section>
        {passwordView === 'set' ? <section className="panel login">
          <h2>{token?.purpose === 'invite' ? 'Set your password' : 'Choose a new password'}</h2>
          {error && <p role="alert" className="error">{error}</p>}
          <form onSubmit={setPassword}>
            <label>New password<small>At least 14 characters.</small>
              <input name="password" type="password" required minLength={14} autoComplete="new-password" /></label>
            <label>Repeat the password<input name="confirm" type="password" required minLength={14} autoComplete="new-password" /></label>
            <button disabled={busy}>{busy ? 'Saving…' : 'Save password'}</button>
          </form>
          <button className="link" onClick={() => { setError(''); setPasswordView('sign-in') }}>Back to sign in</button>
        </section> : passwordView === 'forgot' ? <section className="panel login"><h2>Reset your password</h2>
          {error && <p role="alert" className="error">{error}</p>}
          <p>Enter your username or email address. If the account has an email address, a link to choose a new password is sent there.</p>
          <form onSubmit={forgot}>
            <label>Username or email<input name="login" required autoComplete="username" /></label>
            <button disabled={busy}>{busy ? 'Sending…' : 'Send reset link'}</button>
          </form>
          <button className="link" onClick={() => { setError(''); setPasswordView('sign-in') }}>Back to sign in</button>
        </section> : <section className="panel login"><h2>Sign in</h2>
          {error && <p role="alert" className="error">{error}</p>}
          {notice && <p role="status" className="success">{notice}</p>}
          <div className="sso-options">{Object.entries(settings.providers).map(([provider, name]) =>
            <form key={provider} action={'/api/sso/' + provider + '/start'} method="post">
              <button className="secondary">Continue with {name}</button>
            </form>)}</div>
          {settings.password_login && <form onSubmit={login}>
            <label>Username<input name="username" required autoComplete="username" /></label>
            <label>Password<input name="password" type="password" required autoComplete="current-password" /></label>
            <button disabled={busy}>{busy ? 'Signing in…' : 'Sign in'}</button>
          </form>}
          {settings.password_reset && <button className="link" onClick={() => { setError(''); setNotice(''); setPasswordView('forgot') }}>
            Forgot your password?</button>}
        </section>}
      </> : actor.role === 'administrator' ? <AdminConsole actor={actor} section={adminSection} courses={courses}
          refreshCourses={refreshCourses} updateIdentity={accept} reloadSite={reloadSite} uploadMiB={settings.upload_mib} />
      : <>
        <div className="course-head"><div><p className="muted">Formative practice</p><h1>{course?.title || 'Courses'}</h1>
          {course?.synthetic && <p className="synthetic">Synthetic demonstration course</p>}</div>
          {courses.length > 0 && <label>Course<select value={choice ?? ''} onChange={e => setChoice(Number(e.target.value))}>
            {courses.map(c => <option key={c.id} value={c.id}>{c.title}</option>)}
          </select></label>}
        </div>
        {error && <p role="alert" className="error">{error}</p>}
        {notice && <p role="status">{notice}</p>}
        {actor.role === 'professor' && <details className="administration">
          <summary>Create a course</summary>
          <form className="inline" onSubmit={createCourse}>
            <input name="title" placeholder="Course title" aria-label="Course title" required />
            <button>Create course</button>
          </form>
        </details>}
        {course ? (actor.role === 'student' ? <Student key={course.id} course={course} /> : <Professor key={course.id} actor={actor} course={course} refreshCourses={refreshCourses} uploadMiB={settings.upload_mib} />)
          : <p>No courses available.</p>}
      </>}
    </main>
    <footer className="wrap"><p>{settings?.name || 'AIuto'} · For formative use only</p>
      {settings?.accessibility_statement && <p><a href={settings.accessibility_statement}>Accessibility statement</a></p>}
      {settings && <Privacy key={actor?.id || 'guest'} settings={settings} actor={actor} />}
    </footer>
  </>
}

createRoot(document.getElementById('root')!).render(<App />)
