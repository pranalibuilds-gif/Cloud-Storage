import { useState } from 'react'
import { AlertTriangle, FileText, Folder, LoaderCircle, RotateCcw, Trash2 } from 'lucide-react'
import { getErrorMessage } from '../api/client'
import {
  useDeleteForever,
  useEmptyTrash,
  useRestoreTrashItem,
  useTrash,
} from '../hooks/useDrive'
import type { ResourceType } from '../types/api'

export function TrashPage() {
  const trashQuery = useTrash()
  const restoreMutation = useRestoreTrashItem()
  const deleteMutation = useDeleteForever()
  const emptyMutation = useEmptyTrash()
  const [error, setError] = useState('')
  const busy = restoreMutation.isPending || deleteMutation.isPending || emptyMutation.isPending

  async function restore(type: ResourceType, id: string) {
    setError('')
    try {
      await restoreMutation.mutateAsync({ type, id })
    } catch (cause) {
      setError(getErrorMessage(cause))
    }
  }

  async function deleteForever(type: ResourceType, id: string, name: string) {
    if (!window.confirm(`Permanently delete “${name}”? This cannot be undone.`)) return
    setError('')
    try {
      await deleteMutation.mutateAsync({ type, id })
    } catch (cause) {
      setError(getErrorMessage(cause))
    }
  }

  async function emptyTrash() {
    if (!window.confirm('Permanently delete everything in Trash? This cannot be undone.')) return
    setError('')
    try {
      await emptyMutation.mutateAsync()
    } catch (cause) {
      setError(getErrorMessage(cause))
    }
  }

  const folders = trashQuery.data?.folders ?? []
  const files = trashQuery.data?.files ?? []

  return (
    <div className="page-content">
      <div className="content-heading">
        <div className="heading-copy">
          <div className="eyebrow">Workspace</div>
          <h1>Trash</h1>
          <p className="page-subtitle">Items in Trash still count toward your storage until permanently deleted.</p>
        </div>
        <button className="button button-danger" disabled={busy || (!folders.length && !files.length)} onClick={() => void emptyTrash()} type="button">
          <Trash2 size={16} /> Empty trash
        </button>
      </div>

      {error && <div className="inline-alert"><span>{error}</span></div>}
      {trashQuery.isLoading ? (
        <div className="loading-panel"><LoaderCircle className="spin" size={25} /><span>Loading Trash…</span></div>
      ) : trashQuery.error ? (
        <div className="empty-panel error-panel">
          <div className="empty-icon"><AlertTriangle size={22} /></div>
          <h3>Couldn’t load Trash</h3>
          <p>{getErrorMessage(trashQuery.error)}</p>
          <button className="button button-secondary" onClick={() => void trashQuery.refetch()} type="button">Try again</button>
        </div>
      ) : folders.length || files.length ? (
        <section className="trash-list">
          <div className="trash-table-head"><span>Name</span><span>Type</span><span>Deleted</span><span>Actions</span></div>
          {[...folders.map((folder) => ({ ...folder, resourceType: 'folder' as const })), ...files.map((file) => ({ ...file, resourceType: 'file' as const }))]
            .map((item) => (
              <article className="trash-row" key={`${item.resourceType}-${item.id}`}>
                <div className="trash-name">{item.resourceType === 'folder' ? <Folder className="folder-icon" size={20} /> : <FileText size={19} />}<strong>{item.name}</strong></div>
                <span className="trash-type">{item.resourceType === 'folder' ? 'Folder' : 'File'}</span>
                <span className="trash-date">{new Date(item.updated_at).toLocaleDateString()}</span>
                <div className="trash-actions">
                  <button className="button button-quiet" disabled={busy} onClick={() => void restore(item.resourceType, item.id)} type="button"><RotateCcw size={15} /> Restore</button>
                  <button aria-label={`Delete ${item.name} forever`} className="icon-button subtle-danger" disabled={busy} onClick={() => void deleteForever(item.resourceType, item.id, item.name)} type="button"><Trash2 size={16} /></button>
                </div>
              </article>
            ))}
        </section>
      ) : (
        <div className="empty-panel">
          <div className="empty-icon"><Trash2 size={22} /></div>
          <h3>Trash is empty</h3>
          <p>Items you move out of your Drive will appear here.</p>
        </div>
      )}
    </div>
  )
}
