import { useEffect, useState } from 'react'
import type { Actor, Course } from '../api'
import { Accounts } from './accounts'
import { Analytics } from './analytics'
import { Computation } from './computation'
import { Courses } from './courses'
import { Dashboard } from './dashboard'
import { Moodle } from './moodle'
import { Settings } from './settings'

export const SECTIONS = [
  ['dashboard', 'Dashboard'], ['settings', 'Settings'], ['accounts', 'Accounts'], ['courses', 'Courses'],
  ['moodle', 'Moodle integration'], ['computation', 'Computation'], ['analytics', 'Analytics'],
] as const
export type SectionId = typeof SECTIONS[number][0]

function current(): SectionId {
  const name = location.hash.replace(/^#\/?/, '').split('/')[0]
  return (SECTIONS.find(([id]) => id === name)?.[0]) ?? 'dashboard'
}

export function useAdminSection() {
  const [section, setSection] = useState<SectionId>(current)
  useEffect(() => {
    const change = () => setSection(current())
    window.addEventListener('hashchange', change)
    return () => window.removeEventListener('hashchange', change)
  }, [])
  return section
}

/** Top-bar menu for administrators. Each item is a link, so sections can be bookmarked and opened in new tabs. */
export function AdminMenu({ section }: { section: SectionId }) {
  return <nav className="admin-menu" aria-label="Administration">
    <ul>{SECTIONS.map(([id, label]) => <li key={id}>
      <a href={'#/' + id} aria-current={section === id ? 'page' : undefined}>{label}</a>
    </li>)}</ul>
  </nav>
}

export function AdminConsole({ actor, section, courses, refreshCourses, updateIdentity, reloadSite, uploadMiB }: {
  actor: Actor; section: SectionId; courses: Course[]; refreshCourses: () => Promise<void>;
  updateIdentity: (actor: Actor) => void; reloadSite: () => void; uploadMiB: number;
}) {
  const title = SECTIONS.find(([id]) => id === section)?.[1] ?? 'Dashboard'
  useEffect(() => { document.getElementById('admin-title')?.focus({ preventScroll: true }) }, [section])
  return <div className="admin-console">
    <div className="course-head"><div><p className="muted">Administration</p>
      <h1 id="admin-title" tabIndex={-1}>{title}</h1></div></div>
    {section === 'dashboard' && <Dashboard />}
    {section === 'settings' && <Settings reloadSite={reloadSite} />}
    {section === 'accounts' && <Accounts actor={actor} courses={courses} refreshCourses={refreshCourses} updateIdentity={updateIdentity} />}
    {section === 'courses' && <Courses actor={actor} refreshCourses={refreshCourses} uploadMiB={uploadMiB} />}
    {section === 'moodle' && <Moodle courses={courses} />}
    {section === 'computation' && <Computation />}
    {section === 'analytics' && <Analytics courses={courses} />}
  </div>
}
