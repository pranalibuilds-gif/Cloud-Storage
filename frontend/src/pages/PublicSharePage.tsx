import { useState, type FormEvent } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { useParams } from 'react-router-dom'
import { Cloud, Download, FileImage, FileText, Folder, LoaderCircle, LockKeyhole, X } from 'lucide-react'
import { driveApi } from '../api/drive'
import { getErrorMessage } from '../api/client'
import { PreviewModal } from '../components/PreviewModal'
import { usePublicResource } from '../hooks/useDrive'
import type { FileItem, FolderItem } from '../types/api'

export function PublicSharePage() {
  const { token = '' } = useParams()
  const queryClient = useQueryClient()
  const [folderId, setFolderId] = useState<string | undefined>()
  const [password, setPassword] = useState('')
  const [passwordError, setPasswordError] = useState('')
  const [actionError, setActionError] = useState('')
  const [preview, setPreview] = useState<{ file: FileItem; previewUrl: string; downloadUrl: string } | null>(null)

  const resourceQuery = usePublicResource(token, folderId)

  async function submitPassword(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setPasswordError('')
    try {
      await driveApi.verifyPublicPassword(token, password)
      setPassword('')
      await queryClient.invalidateQueries({ queryKey: ['public-resource', token] })
    } catch (error) {
      setPasswordError(getErrorMessage(error))
    }
  }

  async function accessFile(file: FileItem, previewOnly: boolean) {
    setActionError('')
    try {
      if (previewOnly) {
        const [previewAccess, downloadAccess] = await Promise.all([
          driveApi.publicFileAccess(token, file.id, true),
          driveApi.publicFileAccess(token, file.id),
        ])
        setPreview({ file, previewUrl: previewAccess.url, downloadUrl: downloadAccess.url })
      } else {
        const access = await driveApi.publicFileAccess(token, file.id)
        const anchor = document.createElement('a')
        anchor.href = access.url
        anchor.target = '_blank'
        anchor.rel = 'noreferrer'
        anchor.click()
      }
    } catch (error) {
      setActionError(getErrorMessage(error))
    }
  }

  const resource = resourceQuery.data
  const isLocked = resource?.requires_password
  const folders = resource?.folders ?? []
  const files = resource?.files ?? []

  return (
    <main className="public-page">
      <header className="public-topbar">
        <a className="brand" href="/"><span className="brand-mark"><Cloud size={21} /></span><span>cloud<span className="brand-light">nest</span></span></a>
        <span className="public-badge"><LockKeyhole size={14} /> Shared securely</span>
      </header>

      <section className="public-content">
        {resourceQuery.isLoading ? (
          <div className="loading-panel"><LoaderCircle className="spin" size={25} /><span>Opening shared files…</span></div>
        ) : resourceQuery.error ? (
          <div className="empty-panel error-panel public-error">
            <div className="empty-icon"><X size={23} /></div>
            <h1>This link isn’t available</h1>
            <p>{getErrorMessage(resourceQuery.error)}</p>
            <span className="muted">The link may have expired, been revoked, or the item may have been removed.</span>
          </div>
        ) : isLocked ? (
          <div className="password-card">
            <div className="lock-emblem"><LockKeyhole size={22} /></div>
            <div className="eyebrow">PRIVATE LINK</div>
            <h1>This share is password protected</h1>
            <p>Enter the password to view “{resource.resource_name}”.</p>
            <form className="auth-form" onSubmit={(event) => void submitPassword(event)}>
              <label htmlFor="public-password">Password</label>
              <input autoFocus id="public-password" onChange={(event) => setPassword(event.target.value)} required type="password" value={password} />
              {passwordError && <p className="form-error">{passwordError}</p>}
              <button className="button button-primary auth-submit" type="submit">Continue</button>
            </form>
          </div>
        ) : resource ? (
          <>
            <div className="public-heading">
              <div className="eyebrow">SHARED WITH YOU</div>
              <h1>{resource.folder?.name ?? resource.file?.name ?? resource.resource_name}</h1>
              {resource.resource_type === 'folder' && (
                <div className="breadcrumbs public-breadcrumbs">
                  {resource.breadcrumbs.map((crumb: FolderItem, index) => (
                    <span className="breadcrumb-part" key={crumb.id}>
                      {index > 0 && <span className="breadcrumb-arrow">/</span>}
                      <button onClick={() => setFolderId(crumb.id)} type="button">{crumb.name}</button>
                    </span>
                  ))}
                </div>
              )}
            </div>

            {actionError && <div className="inline-alert"><span>{actionError}</span></div>}
            {resource.file ? (
              <article className="public-file-card">
                <div className="public-file-icon"><FileText size={28} /></div>
                <div><strong>{resource.file.name}</strong><span>{resource.file.mime_type} · {(resource.file.size_bytes / 1024 / 1024).toFixed(1)} MB</span></div>
                <button className="button button-secondary" onClick={() => void accessFile(resource.file!, false)} type="button"><Download size={16} /> Download</button>
                <button className="button button-primary" onClick={() => void accessFile(resource.file!, true)} type="button"><FileImage size={16} /> Preview</button>
              </article>
            ) : (
              <section className="public-list">
                <div className="public-list-head"><span>Name</span><span>Type</span><span>Size</span><span>Action</span></div>
                {folders.map((folder: FolderItem) => (
                  <button className="public-item" key={folder.id} onClick={() => setFolderId(folder.id)} type="button">
                    <span className="public-item-name"><Folder className="folder-icon" size={20} /><strong>{folder.name}</strong></span>
                    <span>Folder</span><span>—</span><span className="public-open">Open</span>
                  </button>
                ))}
                {files.map((file: FileItem) => (
                  <div className="public-item" key={file.id}>
                    <span className="public-item-name"><FileText size={19} /><strong>{file.name}</strong></span>
                    <span>{file.mime_type}</span><span>{(file.size_bytes / 1024 / 1024).toFixed(1)} MB</span>
                    <span className="public-item-actions">
                      <button aria-label={`Preview ${file.name}`} className="icon-button" onClick={() => void accessFile(file, true)} type="button"><FileImage size={16} /></button>
                      <button aria-label={`Download ${file.name}`} className="icon-button" onClick={() => void accessFile(file, false)} type="button"><Download size={16} /></button>
                    </span>
                  </div>
                ))}
                {!folders.length && !files.length && <div className="empty-public">This folder is empty.</div>}
              </section>
            )}
          </>
        ) : null}
      </section>
      <footer className="public-footer">Shared with Cloudnest · Files stay under the owner’s control</footer>
      {preview && <PreviewModal downloadUrl={preview.downloadUrl} file={preview.file} onClose={() => setPreview(null)} previewUrl={preview.previewUrl} />}
    </main>
  )
}
