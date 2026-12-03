import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { api } from '../api'
import { Messages, Section, useResource, useTask } from './ui'

type Values = {
  appearance: { theme: string; name: string; tagline: string };
  auth: { password_login: boolean; providers: Record<string, boolean> };
  smtp: { enabled: boolean; host: string; port: number; security: string; username: string; from_address: string;
    from_name: string; password_set: boolean };
  email: { password_reset: boolean; invitations: boolean; notifications: boolean };
  configured_providers: Record<string, string>; logo: boolean;
}
const THEMES = [
  ['parthenope', 'Parthenope', 'Navy masthead, serif headings'],
  ['classic', 'Classic', 'Light masthead, green accents, rounded panels'],
  ['high-contrast', 'High contrast', 'Black and white with square corners'],
] as const
const PROVIDER_NAMES: Record<string, string> = { microsoft: 'Microsoft Entra ID', google: 'Google Workspace' }

export function Settings({ reloadSite }: { reloadSite: () => void }) {
  const { data, error, reload } = useResource<Values>('/admin/settings')
  const task = useTask()
  const [preview, setPreview] = useState('')
  // Leaving Settings drops an unsaved theme preview.
  useEffect(() => () => reloadSite(), [reloadSite])
  if (!data) return <><Messages error={error} />{!error && <p role="status">Loading settings…</p>}</>

  function save(section: string, values: unknown, extra: Record<string, unknown> = {}, message = 'Settings saved.') {
    return task.run(async () => {
      await api('/admin/settings/' + section, 'PUT', { values, ...extra })
      await reload()
      reloadSite()
      return message
    })
  }

  function appearance(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    void save('appearance', { theme: form.get('theme'), name: form.get('name'), tagline: form.get('tagline') }, {}, 'Appearance saved.')
      .then(() => setPreview(''))
  }

  function logo(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = event.currentTarget
    void task.run(async () => {
      await api('/admin/settings/logo', 'POST', new FormData(form))
      form.reset(); await reload(); reloadSite()
      return 'Logo updated.'
    })
  }

  function signIn(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    void save('auth', { password_login: form.has('password_login'),
      providers: Object.fromEntries(['microsoft', 'google'].map(name => [name, form.has('provider_' + name)])) },
    {}, 'Sign-in settings saved.')
  }

  function smtp(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    const password = String(form.get('password') ?? '')
    void save('smtp', {
      enabled: form.has('enabled'), host: form.get('host'), port: Number(form.get('port')), security: form.get('security'),
      username: form.get('username'), from_address: form.get('from_address'), from_name: form.get('from_name'),
    }, { password: password || null, clear_password: form.has('clear_password') }, 'SMTP settings saved.')
  }

  function emailUse(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    void save('email', { password_reset: form.has('password_reset'), invitations: form.has('invitations'),
      notifications: form.has('notifications') }, {}, 'Email features saved.')
  }

  function testEmail(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const recipient = new FormData(event.currentTarget).get('recipient')
    void task.run(async () => { await api('/admin/settings/smtp/test', 'POST', { recipient }); return 'Test message accepted by the SMTP server.' })
  }

  const configured = Object.keys(data.configured_providers)
  return <>
    <Messages error={error || task.error} notice={task.notice} />
    <nav className="subnav" aria-label="Settings sections">
      <a href="#settings-appearance">Appearance</a><a href="#settings-branding">Logo and tagline</a>
      <a href="#settings-sign-in">Authentication</a><a href="#settings-smtp">SMTP</a>
    </nav>
    <div id="settings-appearance"><Section title="Appearance and theme">
      <form onSubmit={appearance}><fieldset disabled={task.working}>
        <fieldset className="themes"><legend>Theme</legend>
          {THEMES.map(([id, label, description]) => <label key={id} className={'theme-choice theme-' + id}>
            <input type="radio" name="theme" value={id} defaultChecked={data.appearance.theme === id}
              onChange={() => { setPreview(id); document.documentElement.dataset.theme = id }} />
            <span className="swatch" aria-hidden="true"><i /><i /><i /></span>
            <span><strong>{label}</strong><small>{description}</small></span>
          </label>)}
        </fieldset>
        {preview && <p className="muted" role="status">Previewing the {preview} theme. Save to apply it for everyone.</p>}
        <div id="settings-branding" className="grid">
          <label>Site name<input name="name" required maxLength={60} defaultValue={data.appearance.name} /></label>
          <label>Tagline<small>Shown on the sign-in page. Leave empty to hide it.</small>
            <input name="tagline" maxLength={160} defaultValue={data.appearance.tagline} /></label>
        </div>
        <button>Save appearance</button>
      </fieldset></form>
    </Section></div>
    <Section title="Logo">
      <p>{data.logo ? 'An uploaded logo is shown in the top bar.' : 'No logo is uploaded. The top bar shows the first letter of the site name, or the logo from the deployment’s branding folder.'}</p>
      <form className="inline" onSubmit={logo}>
        <label>PNG, WebP or JPEG, up to 1 MiB<input name="file" type="file" accept="image/png,image/webp,image/jpeg" required /></label>
        <button disabled={task.working}>Upload logo</button>
        {data.logo && <button type="button" className="secondary" disabled={task.working} onClick={() => void task.run(async () => {
          await api('/admin/settings/logo', 'DELETE'); await reload(); reloadSite(); return 'Logo removed.'
        })}>Remove logo</button>}
      </form>
    </Section>
    <div id="settings-sign-in"><Section title="Authentication mode">
      <form onSubmit={signIn}><fieldset disabled={task.working}>
        <label className="check"><input type="checkbox" name="password_login" defaultChecked={data.auth.password_login} /> Password sign-in</label>
        {['microsoft', 'google'].map(name => <label key={name} className="check">
          <input type="checkbox" name={'provider_' + name} defaultChecked={data.auth.providers[name]} disabled={!configured.includes(name)} />
          {PROVIDER_NAMES[name]} {configured.includes(name) ? '' : <small>(not configured in the deployment)</small>}
        </label>)}
        <p className="muted">Client IDs and secrets for institutional sign-in stay in the deployment’s private <code>.env</code>. Password sign-in can be turned off only while an enabled provider is linked to an active administrator.</p>
        <button>Save sign-in settings</button>
      </fieldset></form>
    </Section></div>
    <div id="settings-smtp"><Section title="SMTP email">
      <form onSubmit={smtp}><fieldset disabled={task.working}>
        <label className="check"><input type="checkbox" name="enabled" defaultChecked={data.smtp.enabled} /> Send email</label>
        <div className="grid">
          <label>SMTP host<input name="host" defaultValue={data.smtp.host} placeholder="smtp.example.edu" /></label>
          <label>Port<input name="port" type="number" min={1} max={65535} defaultValue={data.smtp.port} /></label>
          <label>Encryption<select name="security" defaultValue={data.smtp.security}>
            <option value="starttls">STARTTLS (usually port 587)</option><option value="tls">TLS (usually port 465)</option>
            <option value="none">None (local relay only)</option></select></label>
        </div>
        <div className="grid">
          <label>Username<input name="username" autoComplete="off" defaultValue={data.smtp.username} /></label>
          <label>Password<small>{data.smtp.password_set ? 'A password is stored. Leave blank to keep it.' : 'No password is stored.'}</small>
            <input name="password" type="password" autoComplete="new-password" /></label>
        </div>
        {data.smtp.password_set && <label className="check"><input type="checkbox" name="clear_password" /> Remove the stored password</label>}
        <div className="grid">
          <label>Sender address<input name="from_address" type="email" defaultValue={data.smtp.from_address} placeholder="aiuto@example.edu" /></label>
          <label>Sender name<input name="from_name" maxLength={80} defaultValue={data.smtp.from_name} /></label>
        </div>
        <p className="muted">The password is encrypted in the database with a key derived from the deployment’s database password and is never shown again.</p>
        <button>Save SMTP settings</button>
      </fieldset></form>
      <form className="inline" onSubmit={testEmail}>
        <label>Send a test message to<input name="recipient" type="email" required /></label>
        <button className="secondary" disabled={task.working || !data.smtp.enabled}>Send test</button>
      </form>
    </Section></div>
    <Section title="Email features">
      <form onSubmit={emailUse}><fieldset disabled={task.working}>
        <label className="check"><input type="checkbox" name="password_reset" defaultChecked={data.email.password_reset} /> Password reset links from the sign-in page</label>
        <label className="check"><input type="checkbox" name="invitations" defaultChecked={data.email.invitations} /> Invitations for new accounts</label>
        <label className="check"><input type="checkbox" name="notifications" defaultChecked={data.email.notifications} /> Notify staff when generation jobs finish or fail</label>
        <p className="muted">Email goes only to accounts with an address. Reset links last 1 hour and invitations 7 days, and each works once.</p>
        <button>Save email features</button>
      </fieldset></form>
    </Section>
  </>
}
