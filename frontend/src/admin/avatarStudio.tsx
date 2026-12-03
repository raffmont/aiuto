import { useEffect, useState } from 'react'
import type { FormEvent, PointerEvent } from 'react'
import { api } from '../api'
import type { Mouth } from '../avatar'
import { AvatarPreview, toSpec } from './preview'
import { Messages, Section, useTask, when } from './ui'

export type LibraryAvatar = {
  id: number; name: string; style: 'stylized' | 'cartoon' | 'photorealistic'; origin: 'procedural' | 'generated' | 'uploaded';
  prompt: string | null; seed: number | null; config: { palette?: string; shape?: string; redrawn?: boolean };
  mouth: (Mouth & { adjusted?: boolean; score?: number }) | null;
  consent: { subject: string | null; confirmed_by: string; confirmed_at: string } | null;
  state: 'pending' | 'ready' | 'failed'; job_id: number | null; created_at: string; has_image: boolean;
  error: string | null; job_state: string | null; course_ids: number[];
}
type Library = { data: LibraryAvatar[] | null; error: string; reload: () => Promise<void> }
const STYLES = [
  ['photorealistic', 'Photorealistic', 'A studio portrait photograph'],
  ['cartoon', 'Cartoon', 'A 2D animated character'],
  ['stylized', 'Stylized 3D', 'A smooth, simplified 3D character'],
] as const
const PALETTES = ['teal', 'blue', 'amber', 'violet', 'slate']

export function AvatarStudio({ library }: { library: Library }) {
  const task = useTask()
  const [selected, setSelected] = useState<number | null>(null)
  const pending = library.data?.some(row => row.state === 'pending')
  useEffect(() => {
    if (!pending) return
    const timer = setInterval(() => void library.reload(), 5000)
    return () => clearInterval(timer)
  }, [pending, library.reload])
  const avatar = library.data?.find(row => row.id === selected) ?? null

  function generate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = event.currentTarget
    const values = new FormData(form)
    const seed = String(values.get('seed') ?? '').trim()
    void task.run(async () => {
      const row = await api<LibraryAvatar>('/admin/avatars/generate', 'POST', {
        name: values.get('name'), style: values.get('style'), description: values.get('description'), seed: seed ? Number(seed) : null,
      })
      form.reset(); await library.reload(); setSelected(row.id)
      return 'Avatar queued. Generation takes about a minute when the GPU is free and no oral session is live.'
    })
  }

  function upload(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = event.currentTarget
    const values = new FormData(form)
    values.set('redraw', values.get('redraw') ? 'true' : 'false')
    values.set('consent', values.get('consent') ? 'true' : 'false')
    void task.run(async () => {
      const row = await api<LibraryAvatar>('/admin/avatars/upload', 'POST', values)
      form.reset(); await library.reload(); setSelected(row.id)
      return values.get('redraw') === 'true'
        ? 'Picture uploaded. Redrawing takes about a minute when the GPU is free and no oral session is live.'
        : 'Picture uploaded. The portrait is ready in a few seconds.'
    })
  }

  function procedural(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = event.currentTarget
    const values = new FormData(form)
    void task.run(async () => {
      const row = await api<LibraryAvatar>('/admin/avatars/procedural', 'POST', {
        name: values.get('name'), palette: values.get('palette'), shape: values.get('shape') })
      form.reset(); await library.reload(); setSelected(row.id)
      return 'Stylized character created.'
    })
  }

  return <>
    <Messages error={library.error || task.error} notice={task.notice} />
    <div className="split">
      <Section title="Avatar library">
        {!library.data ? <p role="status">Loading avatars…</p> : <ul className="avatar-library">
          {library.data.map(row => <li key={row.id} className={row.id === selected ? 'selected' : ''}>
            <button className="tile" onClick={() => setSelected(row.id)} aria-label={'Open ' + row.name}>
              {row.has_image ? <img src={`/api/avatars/${row.id}/image`} alt="" />
                : <span className={'tile-placeholder ' + (row.config.palette ?? '')} aria-hidden="true" />}
              <span>{row.name}<small>{row.style} · {row.state === 'ready' ? (row.course_ids.length ? `${row.course_ids.length} course(s)` : 'unused') : row.state}</small></span>
            </button>
          </li>)}
        </ul>}
      </Section>
      <div>
        {avatar ? <AvatarDetail key={avatar.id + ':' + avatar.state} avatar={avatar} reload={library.reload} close={() => setSelected(null)} /> : <>
          <Section title="Generate an avatar">
            <p>The local image model (SDXL base 1.0) draws a front-facing portrait, and a face detector locates the mouth for lip sync.
              Nothing leaves this server.</p>
            <form onSubmit={generate}><fieldset disabled={task.working}>
              <label>Name<input name="name" required maxLength={80} placeholder="Professor Rossi" /></label>
              <fieldset><legend>Style</legend>{STYLES.map(([id, label, description], index) => <label key={id} className="check">
                <input type="radio" name="style" value={id} defaultChecked={index === 0} required /> {label} <small>&nbsp;· {description}</small></label>)}
              </fieldset>
              <label>Description<small>Describe an imaginary character, for example “a friendly middle-aged engineer with short grey hair and glasses”.
                Do not describe real, identifiable people.</small>
                <textarea name="description" required minLength={3} maxLength={300} /></label>
              <label>Seed (optional)<small>Reuse a seed to reproduce an image.</small><input name="seed" type="number" min={0} max={2147483647} /></label>
              <button>Generate avatar</button>
            </fieldset></form>
          </Section>
          <Section title="Create an avatar from a picture">
            <p>Upload a front-facing portrait. AIuto crops it around the face and finds the mouth for lip sync. It can also
              redraw the picture in a style with the local image model. The original picture is deleted once the avatar is ready.</p>
            <form onSubmit={upload}><fieldset disabled={task.working}>
              <label>Name<input name="name" required maxLength={80} /></label>
              <label>Picture<small>JPEG, PNG or WebP, up to 10 MiB, one face looking at the camera with closed lips.</small>
                <input name="file" type="file" accept="image/jpeg,image/png,image/webp" required /></label>
              <label>Person in the picture (optional)<input name="subject" maxLength={120} placeholder="Prof. Maria Rossi" /></label>
              <fieldset><legend>Style</legend>{STYLES.map(([id, label], index) => <label key={id} className="check">
                <input type="radio" name="style" value={id} defaultChecked={index === 0} required /> {label}</label>)}
              </fieldset>
              <label className="check"><input type="checkbox" name="redraw" /> Redraw the picture in this style with the image model</label>
              <label>Description for the redraw (optional)<small>For example “a friendly professor with glasses”. Without it, the picture alone guides the redraw.</small>
                <textarea name="description" maxLength={300} /></label>
              <label className="check"><input type="checkbox" name="consent" required /> The person in the picture agreed to be used as an
                animated avatar in AIuto, or I hold the rights to this picture.</label>
              <button>Upload picture</button>
            </fieldset></form>
          </Section>
          <Section title="Create a stylized character">
            <p>A lightweight 3D character drawn in the browser. It needs no GPU and is ready at once.</p>
            <form onSubmit={procedural}><fieldset disabled={task.working}>
              <label>Name<input name="name" required maxLength={80} /></label>
              <div className="grid">
                <label>Colour<select name="palette">{PALETTES.map(name => <option key={name}>{name}</option>)}</select></label>
                <label>Head shape<select name="shape"><option value="round">Round</option><option value="square">Square</option></select></label>
              </div>
              <button>Create character</button>
            </fieldset></form>
          </Section>
        </>}
      </div>
    </div>
  </>
}

function AvatarDetail({ avatar, reload, close }: { avatar: LibraryAvatar; reload: () => Promise<void>; close: () => void }) {
  const task = useTask()
  const [mouth, setMouth] = useState<Mouth | null>(avatar.mouth)
  const [palette, setPalette] = useState(avatar.config.palette ?? 'teal')
  const [shape, setShape] = useState(avatar.config.shape ?? 'round')
  const [language, setLanguage] = useState<'en' | 'it'>('en')
  const preview = toSpec({ ...avatar, mouth: mouth as LibraryAvatar['mouth'], config: { palette, shape } })

  function place(event: PointerEvent<HTMLDivElement>) {
    if (!mouth || event.buttons !== 1 && event.type !== 'pointerdown') return
    const box = event.currentTarget.getBoundingClientRect()
    setMouth({ ...mouth, x: clamp((event.clientX - box.left) / box.width, .05, .95), y: clamp((event.clientY - box.top) / box.height, .05, .95) })
  }

  function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const name = new FormData(event.currentTarget).get('name')
    void task.run(async () => {
      await api('/admin/avatars/' + avatar.id, 'PUT', {
        name, mouth: avatar.origin !== 'procedural' && mouth ? { x: mouth.x, y: mouth.y, width: mouth.width, face_height: mouth.face_height } : null,
        palette: avatar.origin === 'procedural' ? palette : null, shape: avatar.origin === 'procedural' ? shape : null,
      })
      await reload()
      return 'Avatar saved.'
    })
  }

  return <Section title={avatar.name} actions={<button className="secondary" onClick={close}>Back to the studio</button>}>
    <Messages error={task.error} notice={task.notice} />
    <p className="muted">{avatar.style} · {ORIGINS[avatar.origin === 'uploaded' && avatar.config.redrawn ? 'redrawn' : avatar.origin]} · created {when(avatar.created_at)}
      {avatar.seed !== null && <> · seed <span className="code">{avatar.seed}</span></>}</p>
    {avatar.prompt && <p>“{avatar.prompt}”</p>}
    {avatar.consent && <p className="muted">Consent confirmed by {avatar.consent.confirmed_by} on {when(avatar.consent.confirmed_at)}
      {avatar.consent.subject && <> for {avatar.consent.subject}</>}.</p>}
    {avatar.state === 'pending' && <p className="notice" role="status">Waiting for the avatar generator ({avatar.job_state ?? 'queued'}). It runs when no oral session is live and enough GPU memory is free. This page updates by itself.</p>}
    {avatar.state === 'failed' && <>
      <p className="error">{avatar.origin === 'uploaded' ? 'Processing' : 'Generation'} failed{avatar.error ? ': ' + avatar.error : '.'}</p>
      <button disabled={task.working} onClick={() => void task.run(async () => {
        await api(`/admin/avatars/${avatar.id}/retry`, 'POST'); await reload(); return 'Queued again.'
      })}>{avatar.origin === 'generated' || avatar.config.redrawn ? 'Retry with a new seed' : 'Retry'}</button>
    </>}
    {avatar.state === 'ready' && <div className="studio">
      {avatar.origin !== 'procedural' && mouth && <div>
        <p id="mouth-help">Click or drag on the portrait to place the centre of the lips. Adjust the width until the corners of the mouth match.</p>
        <div className="calibrate" onPointerDown={place} onPointerMove={place} aria-describedby="mouth-help">
          <img src={`/api/avatars/${avatar.id}/image`} alt={`Portrait of ${avatar.name}`} draggable={false} />
          <span className="mouth-marker" style={{ left: mouth.x * 100 + '%', top: mouth.y * 100 + '%', width: mouth.width * 100 + '%' }} aria-hidden="true" />
        </div>
        <div className="grid">
          <label>Horizontal position<input type="range" min={5} max={95} step={0.1} value={mouth.x * 100}
            onChange={e => setMouth({ ...mouth, x: Number(e.target.value) / 100 })} /></label>
          <label>Vertical position<input type="range" min={5} max={95} step={0.1} value={mouth.y * 100}
            onChange={e => setMouth({ ...mouth, y: Number(e.target.value) / 100 })} /></label>
          <label>Mouth width<input type="range" min={2} max={40} step={0.1} value={mouth.width * 100}
            onChange={e => setMouth({ ...mouth, width: Number(e.target.value) / 100 })} /></label>
          <label>Jaw movement<input type="range" min={15} max={80} step={0.5} value={mouth.face_height * 100}
            onChange={e => setMouth({ ...mouth, face_height: Number(e.target.value) / 100 })} /></label>
        </div>
        {avatar.mouth?.adjusted === false && <small>Mouth found automatically by the face detector (confidence {avatar.mouth.score}).</small>}
      </div>}
      {avatar.origin === 'procedural' && <div className="grid">
        <label>Colour<select value={palette} onChange={e => setPalette(e.target.value)}>{PALETTES.map(name => <option key={name}>{name}</option>)}</select></label>
        <label>Head shape<select value={shape} onChange={e => setShape(e.target.value)}><option value="round">Round</option><option value="square">Square</option></select></label>
      </div>}
      <div>
        <label>Sample language<select value={language} onChange={e => setLanguage(e.target.value as 'en' | 'it')}>
          <option value="en">English</option><option value="it">Italian</option></select></label>
        <AvatarPreview spec={preview} voice="" language={language} />
      </div>
    </div>}
    <form onSubmit={save}><fieldset disabled={task.working}>
      <label>Name<input name="name" required maxLength={80} defaultValue={avatar.name} /></label>
      <div className="toolbar">
        <button disabled={avatar.state === 'pending'}>Save avatar</button>
        <button type="button" className="danger" onClick={() => {
          if (!confirm(`Delete ${avatar.name}? Courses must use another avatar first.`)) return
          void task.run(async () => { await api('/admin/avatars/' + avatar.id, 'DELETE'); await reload(); close() })
        }}>Delete avatar</button>
      </div>
      {avatar.course_ids.length > 0 && <small>Used by {avatar.course_ids.length} active course(s).</small>}
    </fieldset></form>
  </Section>
}

const ORIGINS = { generated: 'generated', uploaded: 'uploaded picture', redrawn: 'redrawn from a picture', procedural: 'drawn in the browser' }
const clamp = (value: number, low: number, high: number) => Math.min(high, Math.max(low, value))
