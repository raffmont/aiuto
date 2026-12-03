import { useEffect, useRef, useState } from 'react'

export type Activity = 'idle' | 'speaking' | 'listening' | 'evaluating'
/** Mouth shape for one 10 ms frame: open (jaw drop), wide (spread lips, as in "ee") and round (as in "oo"). */
export type Viseme = { open: number; wide: number; round: number }
export type Mouth = { x: number; y: number; width: number; face_height: number; eyes?: number[][] }
export type AvatarSpec = {
  id: number; name: string; style: 'stylized' | 'cartoon' | 'photorealistic'; origin: 'procedural' | 'generated' | 'uploaded';
  config: { palette?: string; shape?: string; redrawn?: boolean }; mouth: Mouth | null; image: string | null;
  /** True for a portrait (generated or uploaded) animated with a mouth warp. */
  generated: boolean;
  /** What students are told: drawn by the image model, or a real picture animated by AIuto. */
  label?: 'generated' | 'animated' | null;
}

const closed: Viseme = { open: 0, wide: 0, round: 0 }
export const FRAME_RATE = 100
const PALETTES: Record<string, [number, number, number]> = {
  teal: [0x146858, 0x06463a, 0xcdf2d6], blue: [0x1d4f91, 0x0d2f5e, 0xd8e8ff], amber: [0xa8620c, 0x6b3b04, 0xfff0cf],
  violet: [0x5b3c8f, 0x37215e, 0xece0ff], slate: [0x3d4b5c, 0x232d38, 0xe3e9f0],
}

/**
 * Derive mouth shapes from the synthesized speech itself, so the animation stays aligned with what is heard.
 * Loudness drives the jaw. The balance of low, middle and high frequencies selects rounded vowels, spread
 * vowels and fricatives. Works for any voice and language because it needs no phoneme timing.
 */
export async function speechVisemes(audio: Blob): Promise<Viseme[]> {
  const data = new DataView(await audio.arrayBuffer())
  if (data.byteLength < 44 || data.getUint32(0) !== 0x52494646) return []
  let rate = 0, bits = 0, channels = 1, offset = 12
  while (offset + 8 <= data.byteLength) {
    const id = data.getUint32(offset), length = data.getUint32(offset + 4, true)
    if (id === 0x666d7420) { // "fmt "
      channels = data.getUint16(offset + 10, true)
      rate = data.getUint32(offset + 12, true)
      bits = data.getUint16(offset + 22, true)
    } else if (id === 0x64617461 && rate && (bits === 16 || bits === 32)) { // "data"
      const end = Math.min(offset + 8 + length, data.byteLength)
      const step = (bits / 8) * channels
      const count = Math.floor((end - offset - 8) / step)
      const samples = new Float32Array(count)
      for (let i = 0; i < count; i++) {
        const at = offset + 8 + i * step
        samples[i] = bits === 16 ? data.getInt16(at, true) / 32768 : data.getFloat32(at, true)
      }
      return analyse(samples, rate)
    }
    offset += 8 + length + (length % 2)
  }
  return []
}

export function analyse(samples: Float32Array, rate: number): Viseme[] {
  const hop = Math.round(rate / FRAME_RATE), size = hop * 2
  // One-pole filters split the signal into bands below ~900 Hz and above ~3 kHz.
  const lowCoefficient = Math.exp(-2 * Math.PI * 900 / rate)
  const highCoefficient = Math.exp(-2 * Math.PI * 3000 / rate)
  const low = new Float32Array(samples.length), high = new Float32Array(samples.length)
  let l = 0, h = 0, previous = 0
  for (let i = 0; i < samples.length; i++) {
    l = (1 - lowCoefficient) * samples[i] + lowCoefficient * l
    low[i] = l
    h = highCoefficient * (h + samples[i] - previous)
    previous = samples[i]
    high[i] = h
  }
  const frames: Viseme[] = []
  let state = { ...closed }
  for (let start = 0; start < samples.length; start += hop) {
    let total = 0, lowEnergy = 0, highEnergy = 0, crossings = 0
    const end = Math.min(start + size, samples.length)
    for (let i = start; i < end; i++) {
      total += samples[i] * samples[i]
      lowEnergy += low[i] * low[i]
      highEnergy += high[i] * high[i]
      if (i > start && (samples[i] >= 0) !== (samples[i - 1] >= 0)) crossings++
    }
    const n = Math.max(1, end - start)
    const decibels = 10 * Math.log10(total / n + 1e-10)
    const level = Math.min(1, Math.max(0, (decibels + 48) / 34))
    const lowShare = lowEnergy / (total + 1e-10), highShare = highEnergy / (total + 1e-10)
    const midShare = Math.max(0, 1 - lowShare - highShare)
    const fricative = Math.min(1, Math.max(0, (highShare - 0.3) * 3 + (crossings / n - 0.12) * 4))
    const target: Viseme = level < 0.06 ? closed : {
      open: level * (1 - 0.65 * fricative),
      round: Math.min(1, Math.max(0, (lowShare - 0.72) * 4)) * (1 - fricative),
      wide: Math.min(1, Math.max(0, (midShare - 0.18) * 3 + fricative * 0.5)),
    }
    // Open quickly and close a little more slowly, as lips do.
    const blend = (from: number, to: number) => from + (to - from) * (to > from ? 0.65 : 0.35)
    state = { open: blend(state.open, target.open), wide: blend(state.wide, target.wide), round: blend(state.round, target.round) }
    frames.push(state)
  }
  return frames
}

/** The viseme to show at a playback time, shown 30 ms early because people read lips slightly ahead of sound. */
export function visemeAt(frames: Viseme[], seconds: number): Viseme {
  return frames[Math.floor((seconds + 0.03) * FRAME_RATE)] ?? closed
}

export const PORTRAIT_VERTEX = `varying vec2 vUv; void main() { vUv = uv; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }`
/**
 * Mouth warp for a generated portrait. The opening is lens-shaped: widest at the centre of the lips and closed at
 * the corners. The lower lip and chin move down by the same amount as the opening so the skin does not tear, the
 * upper lip lifts slightly, and the gap shows a shaded mouth interior with a soft row of upper teeth. With the
 * mouth closed the image is untouched.
 */
export const PORTRAIT_FRAGMENT = `
precision highp float;
uniform sampler2D map; uniform vec2 mouth; uniform float mouthWidth; uniform float face;
uniform float uOpen; uniform float uWide; uniform float uRound; uniform vec4 eyes; uniform float blink;
varying vec2 vUv;
void main() {
  vec2 p = vec2(vUv.x, 1.0 - vUv.y);
  float halfWidth = mouthWidth * 0.5 * (1.0 + 0.12 * uWide - 0.22 * uRound);
  float dx = (p.x - mouth.x) / halfWidth;
  float lens = sqrt(max(0.0, 1.0 - dx * dx));
  float skin = 1.0 - smoothstep(0.7, 1.6, abs(dx));
  float below = p.y - mouth.y;
  float near = (1.0 - smoothstep(0.0, face * 0.14, abs(below))) * skin;
  float scale = 1.0 + (0.12 * uWide - 0.22 * uRound) * near;
  vec2 s = vec2(mouth.x + (p.x - mouth.x) / scale, p.y);
  float jaw = face * 0.085 * uOpen;
  float drop = jaw * mix(lens, 1.0, 0.25) * skin;
  float lift = face * 0.02 * uOpen * lens;
  float edge = max(0.0012, face * 0.006);
  float gap = 0.0;
  if (below >= 0.0) {
    s.y = p.y - drop * (1.0 - smoothstep(0.0, face * 0.5, below));
    gap = smoothstep(-edge, edge, mouth.y - s.y);
  } else {
    s.y = p.y + lift * (1.0 - smoothstep(0.0, face * 0.12, -below));
    gap = smoothstep(-edge, edge, s.y - mouth.y);
  }
  gap *= smoothstep(0.0, 0.25, lens) * smoothstep(0.0, 0.003, drop + lift);
  for (int i = 0; i < 2; i++) {
    vec2 eye = i == 0 ? eyes.xy : eyes.zw;
    vec2 radius = vec2(face * 0.13, face * 0.055);
    vec2 d = (p - eye) / radius;
    float lid = -1.0 + 2.0 * blink;
    if (eye.x > 0.0 && blink > 0.0 && dot(d, d) < 1.0 && d.y < lid) s = vec2(p.x, eye.y - radius.y * 1.25);
  }
  vec4 color = texture2D(map, vec2(s.x, 1.0 - s.y));
  float top = mouth.y - lift, bottom = mouth.y + drop;
  float depth = clamp((p.y - top) / max(bottom - top, 1e-4), 0.0, 1.0);
  float centre = (1.0 - abs(depth - 0.5) * 2.0) * lens;
  vec3 rim = color.rgb * vec3(0.55, 0.32, 0.32);
  vec3 inside = mix(rim, vec3(0.13, 0.03, 0.04), smoothstep(0.0, 0.6, centre));
  float teethLine = top + face * 0.016 * uOpen;
  float teeth = (1.0 - smoothstep(teethLine - edge, teethLine + edge, p.y)) * smoothstep(0.35, 0.6, lens)
    * smoothstep(0.25, 0.5, uOpen);
  inside = mix(inside, vec3(0.86, 0.83, 0.78) * (0.85 + 0.15 * lens), teeth * 0.9);
  gl_FragColor = vec4(mix(color.rgb, inside, gap), color.a);
}`

type Props = { spec: AvatarSpec | null; activity: Activity; viseme: () => Viseme; size?: number }

/** Speaking avatar: the procedural stylized character, or a generated or uploaded portrait animated with a mouth warp. */
export function Avatar({ spec, activity, viseme, size = 130 }: Props) {
  const portrait = spec?.origin !== 'procedural' && spec?.image && spec.mouth
  return <div className={'avatar ' + activity + (portrait ? ' portrait' : '')} style={{ width: size + 2, height: size + 2 }} aria-hidden="true">
    {portrait ? <Portrait key={spec.id} spec={spec} activity={activity} viseme={viseme} size={size} />
      : <Character key={spec?.id ?? 0} spec={spec} activity={activity} viseme={viseme} size={size} />}
  </div>
}

let webgl2: boolean | undefined
function webgl2Supported() {
  webgl2 ??= !!document.createElement('canvas').getContext('webgl2')
  return webgl2
}

function useLatest<T>(value: T) {
  const ref = useRef(value)
  useEffect(() => { ref.current = value }, [value])
  return ref
}

function Portrait({ spec, activity, viseme, size }: Required<Omit<Props, 'spec'>> & { spec: AvatarSpec }) {
  const canvas = useRef<HTMLCanvasElement>(null)
  const latest = useLatest({ activity, viseme })
  useEffect(() => {
    const target = canvas.current
    const mouth = spec.mouth!
    if (!target) return
    const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)')
    let alive = true
    let dispose: (() => void) | undefined
    const image = new Image()
    image.src = spec.image!
    image.onload = () => {
      if (!alive) return
      if (!webgl2Supported()) { dispose = fallback(target, image, mouth, latest, size, reduceMotion); return }
      void import('three').then(three => {
        if (!alive) return
        const renderer = new three.WebGLRenderer({ canvas: target, alpha: true, antialias: true })
        renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2))
        renderer.setSize(size, size, false)
        const scene = new three.Scene()
        const camera = new three.OrthographicCamera(-.5, .5, .5, -.5, .1, 10)
        camera.position.z = 2
        const texture = new three.Texture(image)
        texture.colorSpace = three.SRGBColorSpace
        texture.needsUpdate = true
        const eyes = mouth.eyes?.length === 2 ? [...mouth.eyes[0], ...mouth.eyes[1]] : [0, 0, 0, 0]
        const uniforms = {
          map: { value: texture }, mouth: { value: new three.Vector2(mouth.x, mouth.y) },
          mouthWidth: { value: mouth.width }, face: { value: mouth.face_height },
          uOpen: { value: 0 }, uWide: { value: 0 }, uRound: { value: 0 },
          eyes: { value: new three.Vector4(eyes[0], eyes[1], eyes[2], eyes[3]) }, blink: { value: 0 },
        }
        const material = new three.ShaderMaterial({ uniforms, vertexShader: PORTRAIT_VERTEX, fragmentShader: PORTRAIT_FRAGMENT })
        const plane = new three.Mesh(new three.PlaneGeometry(1, 1), material)
        scene.add(plane)
        renderer.setAnimationLoop(time => {
          const fixed = reduceMotion.matches
          const shape = latest.current.activity === 'speaking' ? latest.current.viseme() : closed
          uniforms.uOpen.value = shape.open
          uniforms.uWide.value = shape.wide
          uniforms.uRound.value = shape.round
          const phase = time % 5200
          uniforms.blink.value = fixed || phase < 5050 ? 0 : 1 - Math.abs(phase - 5125) / 75
          plane.scale.setScalar(fixed ? 1 : 1 + Math.sin(time / 1400) * .004)
          renderer.render(scene, camera)
        })
        dispose = () => {
          renderer.setAnimationLoop(null)
          texture.dispose(); material.dispose(); plane.geometry.dispose()
          renderer.dispose(); renderer.forceContextLoss()
        }
      }).catch(() => { if (alive) dispose = fallback(target, image, mouth, latest, size, reduceMotion) })
    }
    return () => { alive = false; dispose?.() }
  }, [spec.id, spec.image, JSON.stringify(spec.mouth), size])
  return <canvas className="avatar-canvas visible" ref={canvas} width={size} height={size} />
}

/** Without WebGL 2, draw the portrait and an opening mouth on a 2D canvas. */
function fallback(target: HTMLCanvasElement, image: HTMLImageElement, mouth: Mouth,
  latest: { current: { activity: Activity; viseme: () => Viseme } }, size: number, reduceMotion: MediaQueryList) {
  const context = target.getContext('2d')
  if (!context) return undefined
  let frame = 0
  const draw = () => {
    const shape = latest.current.activity === 'speaking' ? latest.current.viseme() : closed
    context.drawImage(image, 0, 0, size, size)
    if (shape.open > 0.05) {
      context.fillStyle = '#2a0709'
      context.beginPath()
      context.ellipse(mouth.x * size, (mouth.y + mouth.face_height * .03 * shape.open) * size,
        mouth.width * size * .45 * (1 + .1 * shape.wide - .25 * shape.round), mouth.face_height * size * .06 * shape.open, 0, 0, Math.PI * 2)
      context.fill()
    }
    if (!reduceMotion.matches || shape.open) frame = requestAnimationFrame(draw)
  }
  draw()
  return () => cancelAnimationFrame(frame)
}

function Character({ spec, activity, viseme, size }: Required<Omit<Props, 'spec'>> & { spec: AvatarSpec | null }) {
  const canvas = useRef<HTMLCanvasElement>(null)
  const latest = useLatest({ activity, viseme })
  const [webgl, setWebgl] = useState(false)
  const palette = PALETTES[spec?.config.palette ?? 'teal'] ?? PALETTES.teal
  const square = spec?.config.shape === 'square'

  useEffect(() => {
    const target = canvas.current
    if (!target || !webgl2Supported()) return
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
      renderer.setSize(size, size, false)
      scene.add(new three.HemisphereLight(0xfffdf1, 0x85a69a, 2.2))
      const light = new three.DirectionalLight(0xfff1cc, 2)
      light.position.set(-2, 3, 5)
      scene.add(light)

      const avatar = new three.Group()
      scene.add(avatar)
      const geometry = square ? new three.BoxGeometry(2, 2, 2, 4, 4, 4) : new three.SphereGeometry(1, 32, 24)
      const shell = new three.MeshStandardMaterial({ color: palette[0], roughness: .36 })
      const trim = new three.MeshStandardMaterial({ color: palette[1], roughness: .5 })
      const face = new three.MeshBasicMaterial({ color: palette[2] })
      const round = new three.SphereGeometry(1, 32, 24)
      function ellipse(material: typeof shell | typeof face, size: [number, number, number],
        location: [number, number, number], shape: typeof geometry = round) {
        const part = new three.Mesh(shape, material)
        part.scale.set(...size)
        part.position.set(...location)
        avatar.add(part)
        return part
      }

      ellipse(shell, square ? [.42, .36, .28] : [.83, .72, .55], [0, .04, 0], geometry)
      ellipse(trim, [.63, .43, .23], [0, .02, .38])
      ellipse(shell, [.16, .22, .21], [-.77, .05, -.02])
      ellipse(shell, [.16, .22, .21], [.77, .05, -.02])
      const left = ellipse(face, [.076, .105, .02], [-.23, .15, .586])
      const right = ellipse(face, [.076, .105, .02], [.23, .15, .586])
      const mouth = ellipse(face, [.135, .035, .02], [0, -.16, .596])
      renderer.setAnimationLoop(time => {
        const state = latest.current.activity
        const fixed = reduceMotion.matches
        const blink = !fixed && time % 4900 > 4780
        left.scale.y = right.scale.y = blink ? .011 : .105
        const shape = state === 'speaking' ? latest.current.viseme() : closed
        mouth.scale.y = .03 + .17 * shape.open
        mouth.scale.x = .135 * (1 + .35 * shape.wide - .45 * shape.round)
        avatar.rotation.z = state === 'listening' && !fixed ? .055 : 0
        renderer.render(scene, camera)
      })
      dispose = () => {
        renderer.setAnimationLoop(null)
        geometry.dispose(); round.dispose()
        shell.dispose(); trim.dispose(); face.dispose()
        renderer.dispose()
        renderer.forceContextLoss()
      }
      setWebgl(true)
    }).catch(() => { if (mounted) setWebgl(false) })
    return () => { mounted = false; dispose?.() }
  }, [palette.join(), square, size])

  return <>
    <canvas className={webgl ? 'avatar-canvas visible' : 'avatar-canvas'} ref={canvas} width={size} height={size} />
    {!webgl && <div className="face" style={{ background: '#' + palette[0].toString(16).padStart(6, '0') }}><i /><i /><span /></div>}
  </>
}
