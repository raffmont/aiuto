import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { api } from '../api'
import { VoiceSample } from './preview'
import { Messages, Section, useResource, useTask, when } from './ui'

type Voice = { id: string; label: string; default: boolean; custom?: boolean }
export type CustomVoice = {
  id: number; name: string; base_en: string; base_it: string; tau: number; speech_seconds: number; created_at: string;
  consent: { subject: string | null; confirmed_by: string; confirmed_at: string }; course_ids: number[];
}
type Voices = { available: boolean; en: Voice[]; it: Voice[]; custom: CustomVoice[] }
type Recording = { blob: Blob; seconds: number }

const SCRIPT = {
  en: 'Good morning, and welcome to today’s practice session. I will ask you a few questions about the course. ' +
    'Take your time before answering, and explain your reasoning step by step. If a question is unclear, ask me to repeat it. ' +
    'Let us begin with the first topic: what happens inside the processor when an instruction is executed?',
  it: 'Buongiorno e benvenuti alla sessione di esercitazione di oggi. Vi farò alcune domande sul corso. ' +
    'Prendetevi il tempo necessario prima di rispondere e spiegate il ragionamento passo dopo passo. ' +
    'Cominciamo dal primo argomento: che cosa succede nel processore quando viene eseguita un’istruzione?',
}

/** Custom course voices made from speech samples of a consenting speaker. */
export function VoiceStudio() {
  const { data, error, reload } = useResource<Voices>('/admin/voices')
  const task = useTask()
  const [selected, setSelected] = useState<number | null>(null)
  const [recordings, setRecordings] = useState<Recording[]>([])
  const voice = data?.custom.find(row => row.id === selected) ?? null

  function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = event.currentTarget
    const values = new FormData(form)
    values.set('consent', values.get('consent') ? 'true' : 'false')
    const files = values.getAll('files').filter(file => file instanceof File && file.size > 0)
    values.delete('files')
    files.forEach(file => values.append('files', file))
    recordings.forEach((row, index) => values.append('files', row.blob, `recording-${index + 1}.webm`))
    if (!values.getAll('files').length) { task.setError('Upload or record at least one speech sample.'); return }
    void task.run(async () => {
      const row = await api<CustomVoice>('/admin/voices/custom', 'POST', values)
      form.reset(); setRecordings([]); await reload(); setSelected(row.id)
      return `Voice created from ${row.speech_seconds} s of speech. Play the samples to check it.`
    })
  }

  if (!data) return <><Messages error={error} />{!error && <p role="status">Loading voices…</p>}</>
  return <>
    <Messages error={error || task.error} notice={task.notice} />
    <div className="split">
      <Section title="Custom voices">
        {!data.custom.length ? <p className="muted">No custom voices yet.</p> : <ul className="rows">
          {data.custom.map(row => <li key={row.id} className={row.id === selected ? 'selected' : ''}>
            <span>{row.name}<small>{row.consent.subject} · {row.speech_seconds} s of speech · {row.course_ids.length ? `${row.course_ids.length} course(s)` : 'unused'}</small></span>
            <button className="secondary small" onClick={() => setSelected(row.id)} aria-label={'Open ' + row.name}>Open</button>
          </li>)}
        </ul>}
      </Section>
      <div>
        {voice ? <VoiceDetail key={voice.id} voice={voice} voices={data} reload={reload} close={() => setSelected(null)} />
          : <Section title="Create a voice from speech samples">
            <p>The local voice converter (OpenVoice V2) learns the timbre of a speaker from a few recordings. In spoken practice,
              the course questions are read in a base voice and converted to that timbre, in English and Italian. Only a short
              numeric voice profile is stored; the recordings are discarded after analysis. Nothing leaves this server.</p>
            {!data.available && <p className="notice">The speech model is not installed. Run <code>./aiuto models</code> on the host.</p>}
            <form onSubmit={create}><fieldset disabled={task.working || !data.available}>
              <label>Voice name<input name="name" required maxLength={80} placeholder="Prof. Rossi" /></label>
              <label>Speaker<small>The person whose voice is in the samples.</small><input name="speaker" required maxLength={120} /></label>
              <label>Speech samples<small>One or more recordings (WAV, MP3, M4A, OGG or WebM), 30 to 60 seconds of clear speech in total
                with no music or other voices. At least 10 seconds of speech are needed.</small>
                <input name="files" type="file" accept="audio/*,.wav,.mp3,.m4a,.ogg,.webm" multiple /></label>
              <Recorder recordings={recordings} setRecordings={setRecordings} />
              <label className="check"><input type="checkbox" name="consent" required /> The speaker agreed to have a synthetic voice made from
                these recordings and used to read questions to students in AIuto.</label>
              <button>{task.working ? 'Analysing the samples…' : 'Create voice'}</button>
              {task.working && <small role="status">The first voice also measures the base voices, which can take a minute.</small>}
            </fieldset></form>
          </Section>}
      </div>
    </div>
  </>
}

function Recorder({ recordings, setRecordings }: { recordings: Recording[]; setRecordings: (rows: Recording[]) => void }) {
  const [active, setActive] = useState<MediaRecorder | null>(null)
  const [language, setLanguage] = useState<'en' | 'it'>('en')
  const [problem, setProblem] = useState('')
  const started = useRef(0)
  useEffect(() => () => active?.stream.getTracks().forEach(track => track.stop()), [active])
  const supported = !!navigator.mediaDevices?.getUserMedia && !!window.MediaRecorder && window.isSecureContext

  async function start() {
    setProblem('')
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: false, noiseSuppression: false } })
      const recorder = new MediaRecorder(stream)
      const chunks: Blob[] = []
      recorder.ondataavailable = event => { if (event.data.size) chunks.push(event.data) }
      recorder.onstop = () => {
        stream.getTracks().forEach(track => track.stop())
        setRecordings([...recordings, { blob: new Blob(chunks, { type: recorder.mimeType }), seconds: Math.round((performance.now() - started.current) / 1000) }])
        setActive(null)
      }
      started.current = performance.now()
      recorder.start()
      setActive(recorder)
    } catch (e) { setProblem((e as Error).message) }
  }

  if (!supported) return <p className="muted">Recording in the browser needs HTTPS or localhost. Upload recordings instead.</p>
  return <fieldset><legend>Or record in the browser</legend>
    <label>Reading text<select value={language} onChange={e => setLanguage(e.target.value as 'en' | 'it')}>
      <option value="en">English</option><option value="it">Italian</option></select></label>
    <blockquote>{SCRIPT[language]}</blockquote>
    <div className="toolbar">
      {active ? <button type="button" className="danger" onClick={() => active.stop()}>Stop recording</button>
        : <button type="button" className="secondary" onClick={() => void start()}>Record</button>}
      {active && <span role="status">Recording… read the text above at a natural pace.</span>}
    </div>
    {problem && <p className="error" role="alert">{problem}</p>}
    {recordings.length > 0 && <ul className="rows compact">{recordings.map((row, index) => <li key={index}>
      <span>Recording {index + 1} · about {row.seconds} s</span>
      <button type="button" className="secondary small" onClick={() => setRecordings(recordings.filter((_, other) => other !== index))}>Remove</button>
    </li>)}</ul>}
  </fieldset>
}

function VoiceDetail({ voice, voices, reload, close }: { voice: CustomVoice; voices: Voices; reload: () => Promise<void>; close: () => void }) {
  const task = useTask()
  const [baseEn, setBaseEn] = useState(voice.base_en)
  const [baseIt, setBaseIt] = useState(voice.base_it)
  const [tau, setTau] = useState(voice.tau)
  const changed = baseEn !== voice.base_en || baseIt !== voice.base_it || Math.abs(tau - voice.tau) > 1e-6
  const bases = (language: 'en' | 'it') => voices[language].filter(row => !row.custom)

  function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const name = new FormData(event.currentTarget).get('name')
    void task.run(async () => {
      await api('/admin/voices/custom/' + voice.id, 'PUT', { name, base_en: baseEn, base_it: baseIt, tau })
      await reload()
      return 'Voice saved.'
    })
  }

  return <Section title={voice.name} actions={<button className="secondary" onClick={close}>Back to the studio</button>}>
    <Messages error={task.error} notice={task.notice} />
    <p className="muted">Speaker {voice.consent.subject} · {voice.speech_seconds} s of speech · created {when(voice.created_at)}.
      Consent confirmed by {voice.consent.confirmed_by} on {when(voice.consent.confirmed_at)}.</p>
    <div className="grid">
      <div><strong>English</strong><VoiceSample voice={'custom:' + voice.id} language="en" /></div>
      <div><strong>Italian</strong><VoiceSample voice={'custom:' + voice.id} language="it" /></div>
    </div>
    {changed && <p className="notice">Save to hear the samples with the new settings.</p>}
    <form onSubmit={save}><fieldset disabled={task.working}>
      <label>Name<input name="name" required maxLength={80} defaultValue={voice.name} /></label>
      <div className="grid">
        <label>English base voice<small>Chosen automatically as the closest match. The base voice sets pronunciation and rhythm.</small>
          <select value={baseEn} onChange={e => setBaseEn(e.target.value)}>{bases('en').map(row => <option key={row.id} value={row.id}>{row.label}</option>)}</select></label>
        <label>Italian base voice<small>Chosen automatically as the closest match.</small>
          <select value={baseIt} onChange={e => setBaseIt(e.target.value)}>{bases('it').map(row => <option key={row.id} value={row.id}>{row.label}</option>)}</select></label>
      </div>
      <label>Variation ({tau.toFixed(2)})<small>The converter’s sampling temperature. Lower values sound steadier; higher values add more variation. The default is 0.30.</small>
        <input type="range" min={0.1} max={1} step={0.05} value={tau} onChange={e => setTau(Number(e.target.value))} /></label>
      <div className="toolbar">
        <button>Save voice</button>
        <button type="button" className="danger" onClick={() => {
          if (!confirm(`Delete ${voice.name}? Its voice profile is removed for good. Courses must use another voice first.`)) return
          void task.run(async () => { await api('/admin/voices/custom/' + voice.id, 'DELETE'); await reload(); close() })
        }}>Delete voice</button>
      </div>
      {voice.course_ids.length > 0 && <small>Used by {voice.course_ids.length} active course(s).</small>}
    </fieldset></form>
  </Section>
}
