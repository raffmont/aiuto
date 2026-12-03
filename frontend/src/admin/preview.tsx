import { useEffect, useRef, useState } from 'react'
import { binary } from '../api'
import { Avatar, speechVisemes, visemeAt } from '../avatar'
import type { AvatarSpec, Viseme } from '../avatar'
import type { LibraryAvatar } from './avatarStudio'
import { Messages, useTask } from './ui'

export function toSpec(row: LibraryAvatar): AvatarSpec {
  const portrait = row.origin !== 'procedural'
  return { id: row.id, name: row.name, style: row.style, origin: row.origin, config: row.config, mouth: row.mouth,
    image: portrait && row.has_image ? `/api/avatars/${row.id}/image` : null, generated: portrait,
    label: row.origin === 'generated' || row.config.redrawn ? 'generated' : portrait ? 'animated' : null }
}

/** Play a short sample in the chosen voice. */
export function VoiceSample({ voice, language, onAudio }: { voice: string; language: 'en' | 'it'; onAudio?: (blob: Blob) => void }) {
  const task = useTask()
  return <div className="toolbar">
    <button className="secondary small" disabled={!voice || task.working} onClick={() => void task.run(async () => {
      const blob = await binary('/admin/voices/preview', { voice, language })
      if (onAudio) onAudio(blob)
      else { const audio = new Audio(URL.createObjectURL(blob)); await audio.play() }
    })}>{task.working ? 'Synthesizing…' : 'Play sample'}</button>
    <Messages error={task.error} />
  </div>
}

/** Speak a sample sentence with the avatar, to check the lip sync together with the voice. */
export function AvatarPreview({ spec, voice, language }: { spec: AvatarSpec | null; voice: string; language: 'en' | 'it' }) {
  const audio = useRef<HTMLAudioElement>(null)
  const shapes = useRef<Viseme[]>([])
  const [speaking, setSpeaking] = useState(false)
  const [url, setUrl] = useState('')
  useEffect(() => () => { if (url) URL.revokeObjectURL(url) }, [url])
  async function play(blob: Blob) {
    shapes.current = await speechVisemes(blob)
    const next = URL.createObjectURL(blob)
    setUrl(next)
    if (audio.current) {
      audio.current.src = next
      audio.current.onended = () => setSpeaking(false)
      setSpeaking(true)
      await audio.current.play()
    }
  }
  return <div className="avatar-preview">
    <Avatar spec={spec} activity={speaking ? 'speaking' : 'idle'} size={spec?.generated ? 200 : 130}
      viseme={() => visemeAt(shapes.current, audio.current?.currentTime ?? 0)} />
    <audio ref={audio} />
    <VoiceSample voice={voice || (language === 'it' ? 'if_sara' : 'af_heart')} language={language} onAudio={blob => void play(blob)} />
    <small>Plays the sample through the avatar to check the lip sync.</small>
  </div>
}
