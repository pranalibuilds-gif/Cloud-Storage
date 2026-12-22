import { useRef, useState, type FormEvent } from 'react'
import {
  Cloud,
  FileImage,
  Grid2X2,
  HardDrive,
  List,
  LogOut,
  Search,
  Share2,
  Star,
  Trash2,
  Activity,
} from 'lucide-react'
import { NavLink, Outlet, useNavigate, useSearchParams } from 'react-router-dom'
import { useAuth } from '../hooks/useAuth'
import { getErrorMessage } from '../api/client'

export type DriveView = 'grid' | 'list'

export interface DriveOutletContext {
  view: DriveView
}

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`
  const units = ['KB', 'MB', 'GB', 'TB']
  let value = bytes / 1024
  let unitIndex = 0
  while (value >= 1024 && unitIndex < units.length - 1) {
    value /= 1024
    unitIndex += 1
  }
  return `${value.toFixed(value >= 10 ? 0 : 1)} ${units[unitIndex]}`
}

export function DriveLayout() {
  const { user, logout } = useAuth()
  const navigate = useNavigate()
  const [searchParams] = useSearchParams()
  const [view, setView] = useState<DriveView>('grid')
  const [logoutError, setLogoutError] = useState('')
  const searchInputRef = useRef<HTMLInputElement>(null)

  function applySearch(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const params = new URLSearchParams()
    const searchText = searchInputRef.current?.value.trim() ?? ''
    const category = searchParams.get('category') ?? ''
    if (searchText.trim()) params.set('q', searchText.trim())
    if (category) params.set('category', category)
    navigate(`/drive${params.size ? `?${params.toString()}` : ''}`)
  }

  async function handleLogout() {
    setLogoutError('')
    try {
      await logout()
      navigate('/login', { replace: true })
    } catch (error) {
      setLogoutError(getErrorMessage(error))
    }
  }

  const usagePercent = user
    ? Math.min(100, Math.round((user.used_bytes / user.quota_limit_bytes) * 100))
    : 0

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <NavLink className="brand" to="/drive">
          <span className="brand-mark"><Cloud size={21} /></span>
          <span>cloud<span className="brand-light">nest</span></span>
        </NavLink>

        <NavLink className="create-button" to="/drive?newFolder=1">
          <span className="create-plus">+</span> New
        </NavLink>

        <nav aria-label="Drive navigation" className="main-nav">
          <NavLink className={({ isActive }) => `nav-link${isActive ? ' active' : ''}`} end to="/drive">
            <HardDrive size={18} /> My Drive
          </NavLink>
          <NavLink className={({ isActive }) => `nav-link${isActive ? ' active' : ''}`} to="/shared">
            <Share2 size={18} /> Shared with me
          </NavLink>
          <NavLink className={({ isActive }) => `nav-link${isActive ? ' active' : ''}`} to="/starred">
            <Star size={18} /> Starred
          </NavLink>
          <NavLink className={({ isActive }) => `nav-link${isActive ? ' active' : ''}`} to="/trash">
            <Trash2 size={18} /> Trash
          </NavLink>
          <NavLink className={({ isActive }) => `nav-link${isActive ? ' active' : ''}`} to="/workspace">
            <Activity size={18} /> Activity & quota
          </NavLink>
        </nav>

        <div className="sidebar-bottom">
          <div className="storage-card">
            <div className="storage-icon"><FileImage size={17} /></div>
            <div className="storage-heading">
              <strong>Storage</strong>
              <span>{formatBytes(user?.used_bytes ?? 0)} of {formatBytes(user?.quota_limit_bytes ?? 0)}</span>
            </div>
            <div aria-label={`${usagePercent}% storage used`} className="storage-track">
              <span style={{ width: `${usagePercent}%` }} />
            </div>
            <small>{usagePercent}% used</small>
          </div>
          <div className="user-card">
            <div className="avatar">{(user?.full_name || user?.email || 'U')[0]?.toUpperCase()}</div>
            <div className="user-details">
              <strong>{user?.full_name || 'My account'}</strong>
              <span>{user?.email}</span>
            </div>
            <button aria-label="Sign out" className="icon-button" onClick={() => void handleLogout()} title="Sign out" type="button">
              <LogOut size={17} />
            </button>
          </div>
          {logoutError && <p className="sidebar-error">{logoutError}</p>}
        </div>
      </aside>

      <main className="workspace">
        <header className="topbar">
          <div className="mobile-brand"><Cloud size={19} /> cloud<span>nest</span></div>
          <form className="search-bar" onSubmit={applySearch}>
            <Search aria-hidden="true" size={18} />
            <input
              aria-label="Search files and folders"
              defaultValue={searchParams.get('q') ?? ''}
              key={searchParams.toString()}
              placeholder="Search in Drive"
              ref={searchInputRef}
            />
            <select
              aria-label="Filter by file type"
              value={searchParams.get('category') ?? ''}
              onChange={(event) => {
                const nextCategory = event.target.value
                const params = new URLSearchParams()
                const searchText = searchInputRef.current?.value.trim() ?? ''
                if (searchText.trim()) params.set('q', searchText.trim())
                if (nextCategory) params.set('category', nextCategory)
                navigate(`/drive${params.size ? `?${params.toString()}` : ''}`)
              }}
            >
              <option value="">All types</option>
              <option value="image">Images</option>
              <option value="pdf">PDFs</option>
              <option value="video">Videos</option>
              <option value="audio">Audio</option>
              <option value="document">Documents</option>
            </select>
            <button aria-label="Run search" className="search-submit" type="submit"><Search size={16} /></button>
          </form>
          <div aria-label="View options" className="view-switch">
            <button aria-label="Grid view" aria-pressed={view === 'grid'} className={view === 'grid' ? 'selected' : ''} onClick={() => setView('grid')} type="button"><Grid2X2 size={17} /></button>
            <button aria-label="List view" aria-pressed={view === 'list'} className={view === 'list' ? 'selected' : ''} onClick={() => setView('list')} type="button"><List size={18} /></button>
          </div>
        </header>
        <div className="mobile-user">
          <span>{user?.full_name || user?.email}</span>
          <button className="icon-button" onClick={() => void handleLogout()} type="button"><LogOut size={17} /></button>
        </div>
        <Outlet context={{ view } satisfies DriveOutletContext} />
      </main>
    </div>
  )
}
