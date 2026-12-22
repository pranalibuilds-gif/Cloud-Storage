import { useEffect, useState, type ChangeEvent, type FormEvent } from 'react'
import { Download, History, RotateCcw, Tag, Upload } from 'lucide-react'
import { driveApi } from '../api/drive'
import { getErrorMessage } from '../api/client'
import { useVersions } from '../hooks/useDrive'
import type { FileItem, FileVersionItem, TagItem } from '../types/api'
import { Modal } from './Modal'

export function VersionModal({ file, onClose }: { file: FileItem; onClose: () => void }) {
  const versions = useVersions(file.id)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  async function uploadNewVersion(event: ChangeEvent<HTMLInputElement>) {
    const selected = event.target.files?.[0]
    if (!selected) return
    setBusy(true)
    setError('')
    try {
      const initialized = await driveApi.initVersion(
        file.id,
        selected.size,
        selected.type || 'application/octet-stream',
      )
      await fetch(initialized.upload_url, {
        method: 'PUT',
        body: selected,
        headers: { 'Content-Type': selected.type || 'application/octet-stream' },
      })
      await driveApi.completeVersion(file.id, initialized.version_id)
      await versions.refetch()
    } catch (caught) {
      setError(getErrorMessage(caught))
    } finally {
      setBusy(false)
    }
  }

  async function restore(version: FileVersionItem) {
    setBusy(true)
    setError('')
    try {
      await driveApi.restoreVersion(file.id, version.id)
      await versions.refetch()
    } catch (caught) {
      setError(getErrorMessage(caught))
    } finally {
      setBusy(false)
    }
  }

  async function access(version: FileVersionItem, preview: boolean) {
    try {
      const result = await driveApi.versionAccess(file.id, version.id, preview)
      window.open(result.url, '_blank', 'noopener,noreferrer')
    } catch (caught) {
      setError(getErrorMessage(caught))
    }
  }

  return (
    <Modal title={`Version history — ${file.name}`} onClose={onClose} wide>
      {error && <p className="form-error">{error}</p>}
      <label className="button button-secondary">
        <Upload size={15} /> Upload new version
        <input
          aria-label="Upload new version"
          className="visually-hidden"
          disabled={busy}
          onChange={(event) => void uploadNewVersion(event)}
          type="file"
        />
      </label>
      <div className="v2-list">
        {versions.isLoading && <p className="muted">Loading versions…</p>}
        {(versions.data ?? []).map((version) => (
          <div className="v2-row" key={version.id}>
            <History size={16} />
            <div>
              <strong>Version {version.version_number}</strong>
              <span>{new Date(version.created_at).toLocaleString()} · {formatBytes(version.size_bytes)}</span>
            </div>
            <button className="icon-button" onClick={() => void access(version, false)} title="Download" type="button">
              <Download size={16} />
            </button>
            <button className="icon-button" onClick={() => void restore(version)} title="Restore" type="button">
              <RotateCcw size={16} />
            </button>
          </div>
        ))}
        {!versions.isLoading && !versions.data?.length && <p className="muted">No prior versions yet.</p>}
      </div>
    </Modal>
  )
}

export function TagManager({ file, onClose }: { file: FileItem; onClose: () => void }) {
  const [tags, setTags] = useState<TagItem[]>([])
  const [attached, setAttached] = useState<string[]>([])
  const [name, setName] = useState('')
  const [error, setError] = useState('')

  useEffect(() => {
    void driveApi.listTags().then(setTags).catch((caught) => setError(getErrorMessage(caught)))
  }, [])

  async function submit(event: FormEvent) {
    event.preventDefault()
    setError('')
    try {
      const tag = await driveApi.createTag(name)
      setTags((current) => [...current, tag])
      setName('')
    } catch (caught) {
      setError(getErrorMessage(caught))
    }
  }

  async function toggle(tag: TagItem) {
    setError('')
    try {
      if (attached.includes(tag.id)) await driveApi.detachTag(file.id, tag.id)
      else await driveApi.attachTag(file.id, tag.id)
      setAttached((current) => current.includes(tag.id)
        ? current.filter((id) => id !== tag.id)
        : [...current, tag.id])
    } catch (caught) {
      setError(getErrorMessage(caught))
    }
  }

  return (
    <Modal title={`Tags — ${file.name}`} onClose={onClose}>
      {error && <p className="form-error">{error}</p>}
      <form className="inline-form" onSubmit={(event) => void submit(event)}>
        <input aria-label="Tag name" maxLength={100} onChange={(event) => setName(event.target.value)} placeholder="New workspace tag" value={name} />
        <button className="button button-primary" disabled={!name.trim()} type="submit"><Tag size={15} /> Create</button>
      </form>
      <div className="v2-list">
        {tags.map((tag) => (
          <label className="v2-checkbox" key={tag.id}>
            <input checked={attached.includes(tag.id)} onChange={() => void toggle(tag)} type="checkbox" />
            <span>{tag.name}</span>
          </label>
        ))}
      </div>
    </Modal>
  )
}

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`
  const units = ['KB', 'MB', 'GB', 'TB']
  let value = bytes / 1024
  let index = 0
  while (value >= 1024 && index < units.length - 1) {
    value /= 1024
    index += 1
  }
  return `${value.toFixed(value >= 10 ? 0 : 1)} ${units[index]}`
}
