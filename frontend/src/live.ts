import { api } from './api'
import type { Exam } from './api'
import { analyse } from './avatar'
import type { Viseme } from './avatar'

export type LiveActivity = 'speaking' | 'listening' | 'transcribing' | 'evaluating' | 'idle'
export type LiveEvent =
  | { type: 'exam'; exam: Exam }
  | { type: 'activity'; activity: LiveActivity }
  | { type: 'notice'; notice: string }
  | { type: 'error'; detail: string }
  | { type: 'timing'; response_ms: number }
  | { type: 'closed' }
type Settings = { ice: RTCConfiguration; stop_seconds: number; barge_in: boolean }
type Command = 'sync' | 'interrupt' | 'submit' | 'pause'

const closed: Viseme = { open: 0, wide: 0, round: 0 }
const CONNECT_TIMEOUT = 8000

/**
 * The streaming examiner: one WebRTC call through the deployment's TURN relay. The microphone is sent continuously;
 * the server detects the end of each answer (Silero VAD) and streams the examiner's speech sentence by sentence.
 * Commands and exam state travel on the data channel. The HTTP control endpoints stay the source of truth: after
 * using one, call `send('sync')` so the server re-reads the session and drops speech for the old revision.
 */
export class LiveExaminer {
  private peer: RTCPeerConnection
  private channel: RTCDataChannel
  private analyser: AnalyserNode | null = null
  private source: MediaStreamAudioSourceNode | null = null
  private samples = new Float32Array(1024)
  private mouth: Viseme = closed
  private ended = false

  private constructor(private exam: number, settings: Settings, private player: HTMLAudioElement,
    private context: AudioContext, private onEvent: (event: LiveEvent) => void) {
    this.peer = new RTCPeerConnection(settings.ice)
    this.channel = this.peer.createDataChannel('aiuto', { ordered: true })
    this.channel.onmessage = message => {
      if (this.ended || typeof message.data !== 'string') return
      let data: unknown
      try { data = JSON.parse(message.data) } catch { return }
      if (data && typeof data === 'object' && 'type' in data) this.onEvent(data as LiveEvent)
    }
    this.peer.ontrack = event => {
      const stream = event.streams[0] ?? new MediaStream([event.track])
      this.player.srcObject = stream
      void this.player.play().catch(() => undefined)
      this.source?.disconnect()
      this.source = this.context.createMediaStreamSource(stream)
      this.analyser = this.context.createAnalyser()
      this.analyser.fftSize = 1024
      this.source.connect(this.analyser)
    }
    this.peer.onconnectionstatechange = () => {
      if (['failed', 'closed'].includes(this.peer.connectionState) && !this.ended) {
        this.ended = true
        this.onEvent({ type: 'closed' })
      }
    }
  }

  /** Settings for the exam, or an Error with the server's reason (for example, missing speech models: 503). */
  static async settings(exam: number, signal: AbortSignal) {
    return api<Settings>('/exams/' + exam + '/live', 'GET', undefined, signal)
  }

  static async connect(exam: number, microphone: MediaStream, player: HTMLAudioElement, context: AudioContext,
    onEvent: (event: LiveEvent) => void, signal: AbortSignal): Promise<LiveExaminer> {
    const settings = await LiveExaminer.settings(exam, signal)
    const live = new LiveExaminer(exam, settings, player, context, onEvent)
    try {
      // Audio first: the server expects the microphone on the first transceiver.
      for (const track of microphone.getAudioTracks()) live.peer.addTransceiver(track, { direction: 'sendrecv', streams: [microphone] })
      await live.peer.setLocalDescription(await live.peer.createOffer())
      await live.gathered(signal)
      const offer = live.peer.localDescription
      if (!offer) throw new Error('The browser could not start the call.')
      const answer = await api<RTCSessionDescriptionInit>('/exams/' + exam + '/live', 'POST',
        { sdp: offer.sdp, type: offer.type }, signal)
      await live.peer.setRemoteDescription({ sdp: answer.sdp, type: answer.type })
      await live.opened(signal)
      return live
    } catch (reason) {
      live.close(false)
      throw reason
    }
  }

  private gathered(signal: AbortSignal) {
    // Relay candidates come from the TURN service on the same host, so gathering finishes quickly.
    return new Promise<void>((resolve, reject) => {
      if (this.peer.iceGatheringState === 'complete') { resolve(); return }
      const timer = setTimeout(resolve, 2500)
      this.peer.onicegatheringstatechange = () => {
        if (this.peer.iceGatheringState === 'complete') { clearTimeout(timer); resolve() }
      }
      signal.addEventListener('abort', () => { clearTimeout(timer); reject(new DOMException('Canceled', 'AbortError')) }, { once: true })
    })
  }

  private opened(signal: AbortSignal) {
    return new Promise<void>((resolve, reject) => {
      if (this.channel.readyState === 'open') { resolve(); return }
      const timer = setTimeout(() => reject(new Error('The audio relay did not answer.')), CONNECT_TIMEOUT)
      this.channel.onopen = () => { clearTimeout(timer); resolve() }
      signal.addEventListener('abort', () => { clearTimeout(timer); reject(new DOMException('Canceled', 'AbortError')) }, { once: true })
    })
  }

  send(command: Command) {
    if (this.channel.readyState === 'open') this.channel.send(JSON.stringify({ type: command }))
  }

  /** Mouth shape for the examiner's voice at this moment, from the received audio. */
  viseme(): Viseme {
    if (!this.analyser) return closed
    this.analyser.getFloatTimeDomainData(this.samples)
    const frames = analyse(this.samples, this.context.sampleRate)
    const target = frames[frames.length - 1] ?? closed
    const blend = (from: number, to: number) => from + (to - from) * (to > from ? 0.6 : 0.3)
    this.mouth = { open: blend(this.mouth.open, target.open), wide: blend(this.mouth.wide, target.wide), round: blend(this.mouth.round, target.round) }
    return this.mouth
  }

  /** Ends the call; with `notify`, tells the server so it frees the pipeline at once. */
  close(notify = true) {
    if (!this.ended) this.ended = true
    this.channel.onmessage = null
    this.peer.ontrack = null
    this.peer.onconnectionstatechange = null
    this.source?.disconnect()
    this.source = null
    this.analyser = null
    this.player.pause()
    this.player.srcObject = null
    this.peer.getTransceivers().forEach(transceiver => { try { transceiver.stop() } catch { /* already stopped */ } })
    this.peer.close()
    if (notify) void api('/exams/' + this.exam + '/live', 'DELETE').catch(() => undefined)
  }
}
