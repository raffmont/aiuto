export type SiteSettings = {
  name: string; tagline: string; theme: string; logo: string | null;
  providers: Record<string, string>; password_login: boolean; password_reset: boolean; controller: string; contact: string;
  privacy_notice: string | null; accessibility_statement: string | null;
  upload_mib: number; transcript_days: number; practice_days: number; audit_days: number;
}
export type Actor = { id: number; username: string; role: string; csrf: string }
export type Course = {
  id: number; title: string; synthetic: boolean; owner?: number; professor_ids?: number[];
  avatar_id?: number | null; voice_en?: string | null; voice_it?: string | null;
}
export type Option = { text: string; fraction: number; feedback: string }
export type Evidence = { source_id: number; quote: string }
export type Item = {
  kind: string; language: string; title: string; prompt: string; answer: string;
  rubric: { name: string; weight: number }[]; options: Option[]; evidence: Evidence[];
  alternatives: string[]; misconceptions: string[]; followups: string[];
  feedback: string; difficulty: string; category: string;
}
export type Version = {
  id: number; status: string; objective_id: number | null; item: Item;
  flags: Record<string, unknown>; published_at: string | null; retired_at: string | null;
}
export type AcademicRecord = {
  id: number; label?: string; description?: string; year_id?: number; topic_id?: number;
  source_ids?: number[]; published?: number;
}
export type Source = { id: number; title: string; provenance: string; scope_only: boolean; sha256: string; body?: string }
export type Job = { id: number; state: string; result: number[]; error: string | null }
export type Dashboard = {
  years: AcademicRecord[]; topics: AcademicRecord[]; objectives: AcademicRecord[]; sources: Source[];
  versions: Version[]; jobs: Job[]; imports: { id: number; name: string; details: { imported: number; flagged: { name: string; type: string }[] } }[];
  analytics: { mode: string; language: string; state: string; sessions: number; turns: number; average: number | null }[];
  audit: { id: number; username: string; action: string; at: string }[];
}
export type Feedback = { position: number; attempt: number; scores: { total: number; criteria: Record<string, number> }; feedback: string }
export type Exam = {
  id: number; course_id: number; mode: 'training' | 'simulation'; language: 'en' | 'it';
  input_mode: 'voice' | 'text'; consent: boolean; state: string; question: string | null; position: number; revision: number; feedback: Feedback[]; notice?: string;
}

let token = ''
export function setActor(actor: Actor | null) { token = actor?.csrf || '' }

export async function api<T>(path: string, method = 'GET', body?: unknown, signal?: AbortSignal): Promise<T> {
  const headers: Record<string, string> = {}
  if (method !== 'GET' && token) headers['X-CSRF-Token'] = token
  if (body instanceof Blob) headers['Content-Type'] = 'application/octet-stream'
  else if (body && !(body instanceof FormData)) headers['Content-Type'] = 'application/json'
  const response = await fetch('/api' + path, {
    method, headers, signal, body: body instanceof FormData || body instanceof Blob ? body : body ? JSON.stringify(body) : undefined,
  })
  if (!response.ok) {
    const error = await response.json().catch(() => ({}))
    throw new Error(typeof error.detail === 'string' ? error.detail : 'Request failed (' + response.status + ')')
  }
  return response.json()
}

export async function download(path: string, filename: string) {
  const response = await fetch('/api' + path)
  if (!response.ok) {
    const error = await response.json().catch(() => ({}))
    throw new Error(typeof error.detail === 'string' ? error.detail : 'Download failed (' + response.status + ')')
  }
  const url = URL.createObjectURL(await response.blob())
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  link.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

export async function binary(path: string, body: unknown): Promise<Blob> {
  const headers: Record<string, string> = { 'Content-Type': 'application/json' }
  if (token) headers['X-CSRF-Token'] = token
  const response = await fetch('/api' + path, { method: 'POST', headers, body: JSON.stringify(body) })
  if (!response.ok) {
    const error = await response.json().catch(() => ({}))
    throw new Error(typeof error.detail === 'string' ? error.detail : 'Request failed (' + response.status + ')')
  }
  return response.blob()
}
