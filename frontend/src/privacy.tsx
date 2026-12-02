import { useState } from 'react'
import { api } from './api'
import type { Actor, SiteSettings } from './api'

export function Privacy({ settings, actor }: { settings: SiteSettings; actor: Actor | null }) {
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  const [pending, setPending] = useState(false)
  const [confirm, setConfirm] = useState(false)

  async function withdraw() {
    setPending(true); setMessage(''); setError('')
    try {
      await api('/privacy/transcripts', 'DELETE')
      setMessage('Stored answer transcripts deleted. Transcript retention has been turned off for existing sessions.')
      setConfirm(false)
    } catch (reason) { setError((reason as Error).message) }
    finally { setPending(false) }
  }

  return <details className="privacy">
    <summary>Privacy and your data</summary>
    <div className="privacy-body">
      <h2>Privacy and your data</h2>
      <p>{settings.controller ? <>Data controller <strong>{settings.controller}</strong>.</> : 'Your institution administers this service.'}
        {' '}{settings.contact ? <>Privacy contact <a href={'mailto:' + encodeURIComponent(settings.contact).replace('%40', '@')}>{settings.contact}</a>.</>
          : 'Contact your institution’s privacy office for data protection requests.'}</p>
      <p>AIuto keeps your account, course membership, practice feedback and activity records to operate the service.
        Microsoft or Google sign-in sends you to the configured provider and stores a linked account identifier.
        The app uses cookies for sign-in and session security.</p>
      <p>Audio is processed locally and discarded. Typed answers and transcribed speech are processed locally to generate
        formative feedback. {settings.transcript_days > 0
          ? 'With your permission, answer transcripts can be kept for up to ' + settings.transcript_days + ' days.'
          : 'Answer transcripts are not retained.'}
        {' '}Practice records are kept for {settings.practice_days} days and audit records for {settings.audit_days} days.</p>
      <p>Contact the privacy office to request access, correction, erasure, restriction or portability, to object to processing,
        or to ask how to lodge a complaint with a supervisory authority.</p>
      {settings.privacy_notice && <p><a href={settings.privacy_notice}>Institutional privacy notice</a></p>}
      {actor && <a className="button secondary" href="/api/privacy/export" download>Download my data (JSON)</a>}
      {actor?.role === 'student' && <form onSubmit={event => { event.preventDefault(); void withdraw() }}>
        <label className="check"><input type="checkbox" checked={confirm} onChange={event => setConfirm(event.target.checked)} />
          Withdraw transcript consent and delete all stored answer transcripts</label>
        <button className="secondary" disabled={!confirm || pending}>Delete my transcripts</button>
      </form>}
      {message && <p role="status">{message}</p>}
      {error && <p role="alert" className="error">{error}</p>}
    </div>
  </details>
}
