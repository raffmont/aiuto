import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { api } from './api'
import type { Course, Exam, Item } from './api'
import { Avatar, speechVisemes, visemeAt } from './avatar'
import type { AvatarSpec, Viseme } from './avatar'
import { LiveExaminer } from './live'
import type { LiveEvent } from './live'

type PlayState = 'idle' | 'speaking' | 'listening' | 'evaluating'
type Written = Pick<Item, 'title' | 'prompt' | 'kind' | 'language'> & { options: { text: string }[] }
const final = (state: string) => ['finished', 'stopped', 'error'].includes(state)

export function Student({ course }: { course: Course }) {
  const [exam, setExam] = useState<Exam | null>(null)
  const [activity, setActivity] = useState<PlayState>('idle')
  const [audioPaused, setAudioPaused] = useState(false)
  const [avatar, setAvatar] = useState(true)
  const [error, setError] = useState('')
  const [inputMode, setInputMode] = useState<'voice' | 'text'>('voice')
  const [answer, setAnswer] = useState('')
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState('')
  const questionHeading = useRef<HTMLHeadingElement>(null)
  const focusQuestion = useRef(false)
  const [days, setDays] = useState(0)
  const [written, setWritten] = useState<Written[] | null>(null)
  const [heading, setHeading] = useState('Oral practice')
  const current = useRef<Exam | null>(null)
  const microphone = useRef<MediaStream | null>(null)
  const context = useRef<AudioContext | null>(null)
  const audio = useRef<HTMLAudioElement>(null)
  const pending = useRef(new AbortController())
  const recording = useRef<MediaRecorder | null>(null)
  const localUrl = useRef('')
  const visemes = useRef<Viseme[]>([])
  const [presentation, setPresentation] = useState<AvatarSpec | null>(null)
  const [customVoice, setCustomVoice] = useState<{ en: boolean; it: boolean }>({ en: false, it: false })
  const starting = useRef(false)
  // Streaming examiner (WebRTC). `recorded` is set when it is unavailable, and spoken turns then use recorded answers.
  const live = useRef<LiveExaminer | null>(null)
  const recorded = useRef(false)
  const [responseMs, setResponseMs] = useState<number | null>(null)

  function update(value: Exam | null) { current.current = value; setExam(value) }

  useEffect(() => {
    if (focusQuestion.current) {
      focusQuestion.current = false
      questionHeading.current?.focus()
    }
  }, [exam])

  function cancel() {
    pending.current.abort()
    pending.current = new AbortController()
    if (audio.current && !live.current) {
      audio.current.onended = null
      audio.current.onplaying = null
      audio.current.onpause = null
      audio.current.pause()
      audio.current.removeAttribute('src')
      audio.current.load()
    }
    if (localUrl.current) { URL.revokeObjectURL(localUrl.current); localUrl.current = '' }
    visemes.current = []
    setAudioPaused(false)
    setActivity('idle')
    return pending.current.signal
  }

  function closeLive() {
    live.current?.close()
    live.current = null
  }

  function release() {
    closeLive()
    microphone.current?.getTracks().forEach(track => track.stop())
    microphone.current = null
    if (context.current) void context.current.close()
    context.current = null
  }

  useEffect(() => {
    let alive = true
    const restore = pending.current.signal
    void api<Exam | null>('/exams/active').then(value => {
      if (alive && !restore.aborted && value?.course_id === course.id) update(value)
    }).catch(e => { if (alive && !restore.aborted) setError(e.message) })
    void api<{ avatar: AvatarSpec | null; custom_voice?: { en: boolean; it: boolean } }>('/courses/' + course.id + '/presentation')
      .then(value => { if (alive) { setPresentation(value.avatar); setCustomVoice(value.custom_voice ?? { en: false, it: false }) } })
      .catch(() => { if (alive) setPresentation(null) })
    void api<{ transcript_days: number }>('/exams/policy').then(value => { if (alive) setDays(value.transcript_days) }).catch(e => { if (alive) setError(e.message) })
    return () => { alive = false; cancel(); release() }
  }, [course.id])

  function showError(reason: unknown, signal: AbortSignal) {
    if (!signal.aborted) { setActivity('idle'); setError((reason as Error).message) }
  }

  async function enableMic(signal: AbortSignal) {
    if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) throw new Error('Use a current browser on HTTPS or localhost to access your microphone.')
    if (!microphone.current) {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
      })
      if (signal.aborted) {
        stream.getTracks().forEach(track => track.stop())
        throw new DOMException('Canceled', 'AbortError')
      }
      microphone.current = stream
    }
    if (!context.current) context.current = new AudioContext()
    await context.current.resume()
  }

  function onLive(event: LiveEvent) {
    if (event.type === 'exam') {
      update(event.exam)
      if (final(event.exam.state) && event.exam.state !== 'finished') closeLive()
    } else if (event.type === 'activity') {
      setActivity(event.activity === 'transcribing' ? 'listening' : event.activity)
      if (event.activity === 'listening') setNotice('')
    } else if (event.type === 'notice') setNotice(event.notice)
    else if (event.type === 'error') setError(event.detail)
    else if (event.type === 'timing') setResponseMs(event.response_ms)
    else if (event.type === 'closed') {
      const value = current.current
      live.current?.close(false)
      live.current = null
      setActivity('idle')
      if (value && !final(value.state)) {
        setNotice(value.language === 'it' ? 'Connessione audio persa. Premi Ripeti / riprendi.' : 'Audio connection lost. Press Repeat / resume.')
      } else release()
    }
  }

  /** Opens the streaming examiner for the exam. Returns false, with a notice, when spoken turns must use recorded answers. */
  async function connectLive(value: Exam, signal: AbortSignal) {
    if (live.current) return true
    if (recorded.current || !microphone.current || !context.current || !audio.current) return false
    try {
      const examiner = await LiveExaminer.connect(value.id, microphone.current, audio.current, context.current, onLive, signal)
      if (signal.aborted) { examiner.close(); return true }
      live.current = examiner
      return true
    } catch (reason) {
      if (signal.aborted) throw reason
      recorded.current = true
      setNotice((value.language === 'it' ? 'Risposte registrate: ' : 'Using recorded answers: ') + (reason as Error).message)
      return false
    }
  }

  async function play(value: Exam, signal: AbortSignal, done?: () => void) {
    if (signal.aborted) return
    setActivity('speaking')
    const response = await fetch('/api/exams/' + value.id + '/speech/' + value.revision, { signal, cache: 'no-store' })
    if (!response.ok) throw new Error('Local speech is temporarily unavailable.')
    const wav = await response.blob()
    const shapes = await speechVisemes(wav)
    if (signal.aborted || !audio.current) return
    if (localUrl.current) URL.revokeObjectURL(localUrl.current)
    visemes.current = shapes
    localUrl.current = URL.createObjectURL(wav)
    const player = audio.current
    player.src = localUrl.current
    player.onpause = () => { if (!signal.aborted) setAudioPaused(true) }
    player.onplaying = () => { if (!signal.aborted) setAudioPaused(false) }
    player.onended = () => {
      if (signal.aborted) return
      setActivity('idle')
      done?.()
    }
    await player.play()
  }

  async function listen(value: Exam, signal: AbortSignal) {
    if (!microphone.current || !context.current || signal.aborted) return
    const listening = await api<Exam>('/exams/' + value.id + '/control', 'POST',
      { action: 'listen', revision: value.revision }, signal)
    if (signal.aborted) return
    update(listening)
    const stream = microphone.current
    const recorder = new MediaRecorder(stream)
    const audioContext = context.current
    const input = audioContext.createMediaStreamSource(stream)
    const meter = audioContext.createAnalyser()
    meter.fftSize = 1024
    input.connect(meter)
    const windowSamples = new Float32Array(meter.fftSize)
    const chunks: Blob[] = []
    let frame = 0
    function dispose() {
      signal.removeEventListener('abort', abortRecording)
      cancelAnimationFrame(frame)
      input.disconnect()
      if (recording.current === recorder) recording.current = null
    }
    function abortRecording() {
      recorder.ondataavailable = null
      recorder.onstop = null
      if (recorder.state === 'recording') recorder.stop()
      dispose()
    }
    recorder.ondataavailable = event => { if (event.data.size) chunks.push(event.data) }
    recorder.onstop = () => {
      dispose()
      if (signal.aborted) return
      const data = new Blob(chunks, { type: recorder.mimeType })
      setActivity('evaluating')
      setNotice('')
      void api<Exam>('/exams/' + listening.id + '/answer?revision=' + listening.revision, 'POST', data, signal).then(async next => {
        if (signal.aborted) return
        update(next)
        if (next.state === 'listening') {
          setNotice(next.notice || '')
          await listen(next, signal)
          return
        }
        await renderTurn(next, signal)
      }).catch(e => showError(e, signal))
    }
    try { recorder.start(250) } catch (reason) { dispose(); throw reason }
    recording.current = recorder
    signal.addEventListener('abort', abortRecording, { once: true })
    setActivity('listening')
    const start = performance.now()
    let lastVoice = start
    let hasVoice = false
    function sample(now: number) {
      if (recorder.state !== 'recording' || signal.aborted) return
      meter.getFloatTimeDomainData(windowSamples)
      const energy = Math.sqrt(windowSamples.reduce((sum, item) => sum + item * item, 0) / windowSamples.length)
      if (energy > 0.023) { hasVoice = true; lastVoice = now }
      if ((hasVoice && now - lastVoice > 1450) || (!hasVoice && now - start > 9500) || now - start > 39500) {
        recorder.stop()
      } else {
        frame = requestAnimationFrame(sample)
      }
    }
    frame = requestAnimationFrame(sample)
  }

  async function renderTurn(value: Exam, signal: AbortSignal) {
    if (signal.aborted) return
    if (value.input_mode === 'text') { setActivity('idle'); return }
    if (value.state === 'stopped' || value.state === 'error') { release(); setActivity('idle'); return }
    if (value.state === 'finished') {
      release()
      if (value.feedback.length && value.mode === 'simulation') await play(value, signal)
      else setActivity('idle')
      return
    }
    if (value.state === 'next') { await play(value, signal); return }
    await play(value, signal, () => void listen(value, signal).catch(e => showError(e, signal)))
  }

  async function start(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (starting.current) return
    starting.current = true
    setBusy(true)
    const fields = new FormData(event.currentTarget)
    const signal = cancel()
    setError('')
    try {
      if (inputMode === 'voice') await enableMic(signal)
      const value = await api<Exam>('/courses/' + course.id + '/exams', 'POST', {
        mode: fields.get('mode'), language: fields.get('language'), length: Number(fields.get('length')),
        consent: fields.has('consent'), input_mode: inputMode,
      }, signal)
      if (signal.aborted) return
      focusQuestion.current = true
      update(value)
      recorded.current = false
      if (value.input_mode === 'voice' && await connectLive(value, signal)) {
        if (!signal.aborted) live.current?.send('sync')
        return
      }
      await renderTurn(value, signal)
    } catch (reason) { if (!signal.aborted && !current.current) release(); showError(reason, signal) }
    finally { starting.current = false; setBusy(false) }
  }

  async function control(action: string) {
    const value = current.current
    if (!value) return
    const signal = cancel()
    setBusy(false); setError(''); setNotice('')
    try {
      if (action === 'stop') {
        release()
        const stopped = await api<Exam>('/exams/' + value.id + '/control', 'POST',
          { action: 'stop', revision: value.revision }, signal)
        if (!signal.aborted) update(stopped)
        return
      }
      if (value.input_mode === 'voice') await enableMic(signal)
      if (live.current && action === 'interrupt') { live.current.send('interrupt'); return }
      // The server can advance while a browser request is canceled, so recover its current revision first.
      const server = await api<Exam>('/exams/' + value.id, 'GET', undefined, signal)
      if (signal.aborted) return
      update(server)
      if (final(server.state)) { closeLive(); await renderTurn(server, signal); return }
      if (value.input_mode === 'voice' && await connectLive(server, signal)) {
        if (signal.aborted) return
        if (action === 'interrupt') { live.current?.send('interrupt'); return }
        if (action === 'resume' && (server.state === 'next' || server.state === 'evaluating')) { live.current?.send('sync'); return }
        const command = action === 'resume' ? 'repeat' : action
        const next = await api<Exam>('/exams/' + server.id + '/control', 'POST', { action: command, revision: server.revision }, signal)
        if (signal.aborted) return
        update(next)
        live.current?.send('sync')
        return
      }
      if (action === 'resume' && server.state === 'next') { await renderTurn(server, signal); return }
      if (action === 'interrupt' && server.state === 'next') { await renderTurn(server, signal); return }
      if (action === 'interrupt' && ['ready', 'asking', 'listening', 'follow-up'].includes(server.state)) {
        await listen(server, signal); return
      }
      const command = ['resume', 'interrupt'].includes(action) ? 'repeat' : action
      const next = await api<Exam>('/exams/' + server.id + '/control', 'POST', { action: command, revision: server.revision }, signal)
      if (signal.aborted) return
      if (value.input_mode === 'text') focusQuestion.current = true
      update(next)
      await renderTurn(next, signal)
    } catch (reason) { showError(reason, signal) }
  }

  async function submitText(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const value = current.current
    if (!value || busy || !answer.trim()) return
    const signal = cancel()
    setBusy(true); setError(''); setActivity('evaluating')
    try {
      const next = await api<Exam>('/exams/' + value.id + '/text-answer', 'POST',
        { revision: value.revision, text: answer }, signal)
      if (signal.aborted) return
      setAnswer('')
      focusQuestion.current = true
      update(next)
    } catch (reason) {
      if (!signal.aborted) {
        const latest = await api<Exam>('/exams/' + value.id, 'GET', undefined, signal).catch(() => null)
        if (latest && !signal.aborted) update(latest)
      }
      showError(reason, signal)
    } finally { if (!signal.aborted) { setBusy(false); setActivity('idle') } }
  }

  const it = exam?.language === 'it'
  function toggleAudio() {
    if (live.current) {
      // A live voice cannot be paused in place: pausing stops it, resuming repeats the turn from the start.
      if (audioPaused) { setAudioPaused(false); live.current.send('sync') } else { setAudioPaused(true); live.current.send('pause') }
      return
    }
    const player = audio.current
    const signal = pending.current.signal
    if (!player?.src) return
    if (player.paused) void player.play().catch(reason => showError(reason, signal))
    else player.pause()
  }

  const stateLabel = activity === 'listening' ? (it ? 'In ascolto' : 'Listening')
    : activity === 'speaking' ? audioPaused ? (it ? 'Audio in pausa' : 'Audio paused') : (it ? 'Sto parlando' : 'Speaking')
    : activity === 'evaluating' || exam?.state === 'evaluating' ? (it ? 'Valutazione in corso' : 'Evaluating') : (it ? 'Pronto' : 'Ready')

  return <>
    <nav className="tabs" aria-label="Course practice">
      <button aria-current={heading === 'Oral practice' ? 'page' : undefined} onClick={() => setHeading('Oral practice')}>Oral practice</button>
      <button aria-current={heading === 'Written preview' ? 'page' : undefined} onClick={() => {
        cancel(); release(); setBusy(false); setError(''); setNotice('')
        setHeading('Written preview')
        void api<Written[]>('/courses/' + course.id + '/written').then(setWritten).catch(e => setError(e.message))
      }}>Written preview</button>
    </nav>
    <audio ref={audio} preload="none" />
    {error && <p className="error" role="alert">{error}</p>}
    {notice && <p role="status">{notice}</p>}
    {heading === 'Written preview' ? <section className="panel"><h2>Published written questions</h2>
      {!written?.length && <p>{written ? 'No written questions are published.' : 'Loading questions…'}</p>}
      <ol className="preview">{written?.map((q, idx) => <li key={idx} lang={q.language}><h3>{q.title}</h3>
        <p>{q.prompt}</p>{q.options.length > 0 && <ul>{q.options.map(o => <li key={o.text}>{o.text}</li>)}</ul>}</li>)}</ol>
    </section> : <>
      {!exam && <section className="panel">
        <h2>Start a practice session</h2>
        <p>Training gives feedback during practice. Simulation gives feedback when you finish.</p>
        <form onSubmit={start}>
          <div className="grid"><label>Mode<select name="mode"><option value="training">Training</option><option value="simulation">Simulation</option></select></label>
            <label>Language<select name="language"><option value="en">English</option><option value="it">Italiano</option></select></label>
            <label>Questions<input name="length" type="number" defaultValue="3" min="1" max="12" required /></label></div>
          <label>Answer method<select value={inputMode} onChange={e => setInputMode(e.target.value as 'voice' | 'text')}>
            <option value="voice">Speak with microphone</option><option value="text">Type without microphone</option>
          </select></label>
          {inputMode === 'voice' && <label className="check"><input type="checkbox" checked={!avatar} onChange={e => setAvatar(!e.target.checked)} /> Voice only</label>}
          {days > 0 && <label className="check"><input type="checkbox" name="consent" /> Keep a copy of my answers for up to {days} days. I can withdraw this permission from Privacy and your data.</label>}
          <button disabled={busy}>{inputMode === 'voice' ? 'Enable microphone and start' : 'Start typed practice'}</button>
        </form>
      </section>}
      {exam && <section className="panel examiner" lang={exam.language}>
        {exam.input_mode === 'voice' && avatar && !final(exam.state) && <>
          <Avatar spec={presentation} activity={activity} size={presentation?.generated ? 180 : 130}
            viseme={() => live.current ? live.current.viseme() : visemeAt(visemes.current, audio.current?.currentTime || 0)} />
        </>}
        {exam.input_mode === 'voice' && !final(exam.state) && <AiLabel avatar={avatar ? presentation?.label : null}
          voice={customVoice[exam.language === 'it' ? 'it' : 'en']} it={it} />}
        <p className="state" role="status" data-transport={exam.input_mode === 'voice' ? (live.current ? 'live' : 'recorded') : undefined}
          data-response-ms={responseMs ?? undefined}>{final(exam.state) ? (exam.state === 'finished' ? (it ? 'Sessione conclusa' : 'Session finished') : (it ? 'Sessione interrotta' : 'Session stopped')) : stateLabel}</p>
        <h2 ref={questionHeading} tabIndex={-1}>{exam.question || (it ? 'Riepilogo' : 'Session summary')}</h2>
        {(activity === 'speaking' || (live.current && audioPaused)) && <button className="secondary" onClick={toggleAudio}>
          {audioPaused ? (it ? 'Riprendi audio' : 'Resume audio') : (it ? 'Metti in pausa audio' : 'Pause audio')}
        </button>}
        {exam.input_mode === 'text' && ['ready', 'asking', 'follow-up'].includes(exam.state) &&
          <form className="typed-answer" onSubmit={submitText}>
            <label>{it ? 'La tua risposta' : 'Your answer'}
              <textarea required maxLength={4000} value={answer} onChange={event => setAnswer(event.target.value)} />
            </label>
            <button disabled={busy || !answer.trim()}>{it ? 'Invia risposta' : 'Submit answer'}</button>
          </form>}
        {exam.input_mode === 'text' && exam.state === 'evaluating' && !busy &&
          <button onClick={() => void api<Exam>('/exams/' + exam.id).then(update).catch(e => setError(e.message))}>
            {it ? 'Aggiorna stato' : 'Refresh status'}
          </button>}
        {!final(exam.state) ? <div className="toolbar">
          {exam.input_mode === 'voice' && exam.state !== 'next' && <>
            <button onClick={() => void control('resume')}>{it ? 'Ripeti / riprendi' : 'Repeat / resume'}</button>
            <button className="secondary" onClick={() => void control('interrupt')}>{it ? 'Parla ora' : 'Speak now'}</button>
          </>}
          {exam.state === 'next' && <button onClick={() => void control('next')}>{it ? 'Continua' : 'Continue'}</button>}
          {activity === 'listening' && <button className="secondary" onClick={() => {
            if (live.current) live.current.send('submit')
            else if (recording.current?.state === 'recording') recording.current.stop()
          }}>
            {it ? 'Invia risposta' : 'Submit answer'}
          </button>}
          <button className="secondary" onClick={() => void control('stop')}>{it ? 'Interrompi sessione' : 'Stop session'}</button>
        </div> : <button onClick={() => { cancel(); release(); setAnswer(''); setBusy(false); setNotice(''); update(null) }}>{it ? 'Nuova sessione' : 'New session'}</button>}
        {exam.input_mode === 'voice' && <label className="check"><input type="checkbox" checked={!avatar} onChange={e => setAvatar(!e.target.checked)} />{it ? 'Solo voce' : 'Voice only'}</label>}
        {exam.feedback.length > 0 && <div className="feedback"><h3>{it ? 'Feedback formativo' : 'Formative feedback'}</h3>
          {exam.feedback.map(f => <article key={f.position + ':' + f.attempt}>
            <strong>{it ? 'Domanda' : 'Question'} {f.position + 1} · {f.scores.total}/100</strong><p>{f.feedback}</p>
            <ul>{Object.entries(f.scores.criteria).map(([name, value]) => <li key={name}>{name}: {value}</li>)}</ul>
          </article>)}</div>}
        {(days > 0 || exam.consent) && <button className="secondary" onClick={() => void api('/exams/' + exam.id + '/transcripts', 'DELETE')
          .then(() => setNotice(it ? 'Trascrizioni eliminate.' : 'Transcripts deleted.')).catch(e => setError(e.message))}>{it ? 'Elimina trascrizioni' : 'Delete transcripts'}</button>}
      </section>}
    </>}
  </>
}

/** Tells students which parts of the examiner are synthetic: a generated or animated portrait, a custom voice. */
function AiLabel({ avatar, voice, it }: { avatar: AvatarSpec['label']; voice: boolean; it: boolean }) {
  const parts = [
    avatar === 'generated' && (it ? 'Avatar generato con IA' : 'AI-generated avatar'),
    avatar === 'animated' && (it ? 'Foto animata con IA' : 'Photo animated by AI'),
    voice && (it ? 'voce sintetica modellata su una persona reale' : 'synthetic voice modelled on a real person'),
  ].filter(Boolean) as string[]
  if (!parts.length) return null
  const text = parts.join(' · ')
  return <p className="muted ai-label">{text.charAt(0).toUpperCase() + text.slice(1)}</p>
}
