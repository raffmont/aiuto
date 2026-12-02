import { useEffect, useRef, useState } from 'react'

type Activity = 'idle' | 'speaking' | 'listening' | 'evaluating'

export function Avatar({ activity, voiceLevel }: { activity: Activity; voiceLevel: () => number }) {
  const canvas = useRef<HTMLCanvasElement>(null)
  const current = useRef({ activity, voiceLevel })
  const [webgl, setWebgl] = useState(false)

  useEffect(() => { current.current = { activity, voiceLevel } }, [activity, voiceLevel])
  useEffect(() => {
    const target = canvas.current
    if (!target || !target.getContext('webgl2')) return
    const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)')
    let mounted = true
    let dispose: (() => void) | undefined
    void import('three').then(three => {
      if (!mounted) return
      const renderer = new three.WebGLRenderer({ canvas: target, alpha: true, antialias: true })
      const scene = new three.Scene()
      const camera = new three.OrthographicCamera(-1.28, 1.28, 1.28, -1.28, .1, 10)
      camera.position.z = 5
      renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2))
      renderer.setSize(130, 130, false)
      scene.add(new three.HemisphereLight(0xfffdf1, 0x85a69a, 2.2))
      const light = new three.DirectionalLight(0xfff1cc, 2)
      light.position.set(-2, 3, 5)
      scene.add(light)

      const avatar = new three.Group()
      scene.add(avatar)
      const geometry = new three.SphereGeometry(1, 32, 24)
      const shell = new three.MeshStandardMaterial({ color: 0x146858, roughness: .36 })
      const trim = new three.MeshStandardMaterial({ color: 0x06463a, roughness: .5 })
      const face = new three.MeshBasicMaterial({ color: 0xcdf2d6 })
      function ellipse(material: typeof shell | typeof face, size: [number, number, number],
        location: [number, number, number]) {
        const part = new three.Mesh(geometry, material)
        part.scale.set(...size)
        part.position.set(...location)
        avatar.add(part)
        return part
      }

      ellipse(shell, [.83, .72, .55], [0, .04, 0])
      ellipse(trim, [.63, .43, .23], [0, .02, .38])
      ellipse(shell, [.16, .22, .21], [-.77, .05, -.02])
      ellipse(shell, [.16, .22, .21], [.77, .05, -.02])
      const left = ellipse(face, [.076, .105, .02], [-.23, .15, .586])
      const right = ellipse(face, [.076, .105, .02], [.23, .15, .586])
      const mouth = ellipse(face, [.135, .035, .02], [0, -.16, .596])
      renderer.setAnimationLoop(time => {
        const state = current.current.activity
        const fixed = reduceMotion.matches
        const blink = !fixed && time % 4900 > 4780
        left.scale.y = right.scale.y = blink ? .011 : .105
        mouth.scale.y = state === 'speaking' && !fixed ? .029 + .167 * current.current.voiceLevel() : .035
        avatar.rotation.z = state === 'listening' && !fixed ? .055 : 0
        renderer.render(scene, camera)
      })
      dispose = () => {
        renderer.setAnimationLoop(null)
        geometry.dispose()
        shell.dispose()
        trim.dispose()
        face.dispose()
        renderer.dispose()
        renderer.forceContextLoss()
      }
      setWebgl(true)
    }).catch(() => { if (mounted) setWebgl(false) })
    return () => { mounted = false; dispose?.() }
  }, [])

  return <div className={'avatar ' + activity} aria-hidden="true">
    <canvas className={webgl ? 'avatar-canvas visible' : 'avatar-canvas'} ref={canvas} width="130" height="130" />
    {!webgl && <div className="face"><i /><i /><span /></div>}
  </div>
}

export async function speechEnvelope(audio: Blob) {
  const parts: number[] = []
  const data = new DataView(await audio.arrayBuffer())
  if (data.byteLength < 44 || data.getUint32(0) !== 0x52494646) return parts
  const samplesPerSlice = Math.round(data.getUint32(24, true) / 50)
  if (samplesPerSlice === 0 || data.getUint16(34, true) !== 16) return parts
  let offset = 12
  while (offset + 8 < data.byteLength) {
    const length = data.getUint32(offset + 4, true)
    if (data.getUint32(offset) === 0x64617461) {
      const end = Math.min(offset + 8 + length, data.byteLength)
      for (let start = offset + 8; start + 1 < end; start += samplesPerSlice * 2) {
        let peak = 0
        for (let i = start; i + 1 < end && i < start + samplesPerSlice * 2; i += 4) {
          peak = Math.max(peak, Math.abs(data.getInt16(i, true)) / 32768)
        }
        parts.push(Math.min(1, peak * 2.5))
      }
      return parts
    }
    offset += 8 + length + (length % 2)
  }
  return parts
}
