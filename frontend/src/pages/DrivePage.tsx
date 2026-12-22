import { useEffect, useMemo, useState, type FormEvent } from 'react'
import { useDropzone } from 'react-dropzone'
import { useNavigate, useOutletContext, useSearchParams } from 'react-router-dom'
import { useQueryClient } from '@tanstack/react-query'
import {
  ArrowDownWideNarrow,
  Check,
  ChevronRight,
  Download,
  Ellipsis,
  FileAudio,
  FileImage,
  FileText,
  FileVideo,
  Folder,
  FolderPlus,
  HardDriveUpload,
  LoaderCircle,
  MoreHorizontal,
  Plus,
  Search,
  Share2,
  Star,
  Trash2,
  Upload,
  History,
  Tag,
  X,
} from 'lucide-react'
import { driveApi } from '../api/drive'
import { getErrorMessage } from '../api/client'
import type { DriveOutletContext } from '../components/DriveLayout'
import { Modal } from '../components/Modal'
import { PreviewModal } from '../components/PreviewModal'
import { ShareModal } from '../components/ShareModal'
import { TagManager, VersionModal } from '../components/V2Panels'
import {
  useCreateFolder,
  useFolder,
  useSearch,
  useSharedWithMe,
  useToggleStar,
  useTrashItem,
  useTags,
  useUploadFile,
} from '../hooks/useDrive'
import { useAuth } from '../hooks/useAuth'
import type {
  FileItem,
  FolderItem,
  ResourceType,
  SearchCategory,
  SearchItem,
  SharedResource,
} from '../types/api'

interface DriveEntry {
  id: string
  name: string
  resource_type: ResourceType
  updated_at: string
  is_starred: boolean
  mime_type: string | null
  size_bytes: number | null
  owner_id?: string
  file?: FileItem
}

interface UploadTask {
  id: string
  name: string
  progress: number
  status: 'preparing' | 'uploading' | 'verifying' | 'done' | 'error'
  error?: string
  multipartUploadId?: string
}

interface PreviewState {
  file: FileItem
  previewUrl: string
  downloadUrl: string
}

const categories: SearchCategory[] = ['image', 'pdf', 'video', 'audio', 'document', 'other']

function formatBytes(bytes: number | null): string {
  if (bytes === null) return ''
  if (bytes < 1024) return `${bytes} B`
  const units = ['KB', 'MB', 'GB']
  let value = bytes / 1024
  let index = 0
  while (value >= 1024 && index < units.length - 1) {
    value /= 1024
    index += 1
  }
  return `${value.toFixed(value >= 10 ? 0 : 1)} ${units[index]}`
}

function fromSearch(item: SearchItem): DriveEntry {
  const isFile = item.resource_type === 'file'
  const file: FileItem | undefined = isFile
    ? {
        id: item.id,
        name: item.name,
        mime_type: item.mime_type ?? 'application/octet-stream',
        size_bytes: item.size_bytes ?? 0,
        folder_id: item.folder_id,
        status: 'active',
        is_starred: item.is_starred,
        created_at: item.updated_at,
        updated_at: item.updated_at,
      }
    : undefined
  return {
    id: item.id,
    name: item.name,
    resource_type: item.resource_type,
    updated_at: item.updated_at,
    is_starred: item.is_starred,
    mime_type: item.mime_type,
    size_bytes: item.size_bytes,
    owner_id: item.owner_id,
    file,
  }
}

function fromShared(item: SharedResource): DriveEntry {
  const isFile = item.resource_type === 'file'
  const file: FileItem | undefined = isFile
    ? {
        id: item.resource_id,
        name: item.name,
        mime_type: item.mime_type ?? 'application/octet-stream',
        size_bytes: item.size_bytes ?? 0,
        folder_id: item.folder_id,
        status: 'active',
        is_starred: false,
        created_at: '',
        updated_at: '',
      }
    : undefined
  return {
    id: item.resource_id,
    name: item.name,
    resource_type: item.resource_type,
    updated_at: '',
    is_starred: false,
    mime_type: item.mime_type,
    size_bytes: item.size_bytes,
    owner_id: item.owner_id,
    file,
  }
}

function iconFor(entry: DriveEntry) {
  if (entry.resource_type === 'folder') return <Folder className="folder-icon" size={25} />
  const mime = entry.mime_type ?? ''
  if (mime.startsWith('image/')) return <FileImage className="file-icon image-icon" size={23} />
  if (mime.startsWith('video/')) return <FileVideo className="file-icon video-icon" size={23} />
  if (mime.startsWith('audio/')) return <FileAudio className="file-icon audio-icon" size={23} />
  return <FileText className="file-icon" size={23} />
}

export function DrivePage() {
  const { view } = useOutletContext<DriveOutletContext>()
  const { user } = useAuth()
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const [params, setParams] = useSearchParams()
  const folderId = params.get('folder')
  const query = params.get('q')?.trim() ?? ''
  const category = params.get('category') as SearchCategory | null
  const isSharedPage = window.location.pathname === '/shared'
  const isStarredPage = window.location.pathname === '/starred'
  const sharedFolder = params.get('shared') === '1'
  const isSearch = Boolean(query || category || isStarredPage)
  const searchOptions = useMemo(
    () => ({
      q: query || undefined,
      category: category && categories.includes(category) ? category : undefined,
      starred: isStarredPage || undefined,
      sort_by: (params.get('sort') as 'name' | 'updated_at' | 'size_bytes' | null) ?? 'name',
      sort_order: (params.get('order') as 'asc' | 'desc' | null) ?? 'asc',
    }),
    [category, isStarredPage, params, query],
  )
  const sortBy = searchOptions.sort_by
  const folderQuery = useFolder(folderId, !isSearch && !isSharedPage, sortBy)
  const searchQuery = useSearch(searchOptions, isSearch)
  const sharedQuery = useSharedWithMe(isSharedPage)
  const createFolderMutation = useCreateFolder()
  const uploadFileMutation = useUploadFile()
  const tagsQuery = useTags()
  const toggleStarMutation = useToggleStar()
  const trashItemMutation = useTrashItem()
  const [folderDialog, setFolderDialog] = useState(false)
  const [folderName, setFolderName] = useState('')
  const [folderError, setFolderError] = useState('')
  const [shareTarget, setShareTarget] = useState<DriveEntry | null>(null)
  const [preview, setPreview] = useState<PreviewState | null>(null)
  const [pageError, setPageError] = useState('')
  const [menuId, setMenuId] = useState<string | null>(null)
  const [moveTarget, setMoveTarget] = useState<DriveEntry | null>(null)
  const [moveFolderId, setMoveFolderId] = useState('')
  const [uploads, setUploads] = useState<UploadTask[]>([])
  const [uploadDrawerOpen, setUploadDrawerOpen] = useState(true)
  const [versionTarget, setVersionTarget] = useState<FileItem | null>(null)
  const [tagTarget, setTagTarget] = useState<FileItem | null>(null)
  const [taggedFiles, setTaggedFiles] = useState<FileItem[] | null>(null)

  const invalidate = async () => {
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ['drive'] }),
      queryClient.invalidateQueries({ queryKey: ['auth', 'me'] }),
    ])
  }

  useEffect(() => {
    const tagId = params.get('tag')
    if (!tagId) {
      return
    }
    void driveApi.filterByTags([tagId])
      .then(setTaggedFiles)
      .catch((error) => setPageError(getErrorMessage(error)))
  }, [params])

  const onDrop = async (files: File[]) => {
    if (files.length === 0) return
    setPageError('')
    const batch = files.map((file) => ({
      file,
      id: `${file.name}-${crypto.randomUUID()}`,
    }))
    setUploads((current) => [...current, ...batch.map(({ file, id }) => ({
      id,
      name: file.name,
      progress: 0,
      status: 'preparing' as const,
    }))])
    setUploadDrawerOpen(true)

    for (const { file, id } of batch) {
      const update = (patch: Partial<UploadTask>) => {
        setUploads((current) => current.map((task) => task.id === id ? { ...task, ...patch } : task))
      }
      try {
        update({ status: 'preparing' })
        await uploadFileMutation.mutateAsync({
          file,
          folderId,
          onProgress: (progress) => update({ progress }),
          onPhase: (phase) => {
            if (phase === 'verifying') update({ status: phase, progress: 100 })
            else update({ status: phase })
          },
          onUploadId: (multipartUploadId) => update({ multipartUploadId }),
        })
        update({ status: 'done' })
      } catch (error) {
        update({ status: 'error', error: getErrorMessage(error) })
      }
    }
  }

  const { getRootProps, getInputProps, open, isDragActive } = useDropzone({
    onDrop: (files) => void onDrop(files),
    noClick: true,
    noKeyboard: true,
    multiple: true,
  })

  const folderData = folderQuery.data
  let entries: DriveEntry[] = []
  let breadcrumbs: FolderItem[] = []
  let loading = false
  let loadError: unknown = null

  if (isSearch) {
    loading = searchQuery.isLoading
    loadError = searchQuery.error
    entries = (searchQuery.data?.items ?? []).map(fromSearch)
  } else if (isSharedPage) {
    loading = sharedQuery.isLoading
    loadError = sharedQuery.error
    entries = (sharedQuery.data ?? []).map(fromShared)
  } else {
    loading = folderQuery.isLoading
    loadError = folderQuery.error
    breadcrumbs = folderData?.breadcrumbs ?? []
    entries = [
      ...(folderData?.folders ?? []).map((folder): DriveEntry => ({
        ...folder,
        resource_type: 'folder',
        mime_type: null,
        size_bytes: null,
        owner_id: sharedFolder ? undefined : user?.id,
      })),
      ...(folderData?.files ?? []).map((file): DriveEntry => ({
        ...file,
        resource_type: 'file',
        owner_id: sharedFolder ? undefined : user?.id,
        file,
      })),
    ]
  }

  if (taggedFiles && params.get('tag')) {
    entries = taggedFiles.map((file) => ({
      ...file,
      resource_type: 'file' as const,
      owner_id: user?.id,
      file,
    }))
  }

  if (sortBy === 'size_bytes') {
    entries = [...entries].sort((a, b) => (a.size_bytes ?? 0) - (b.size_bytes ?? 0))
  } else if (sortBy === 'updated_at') {
    entries = [...entries].sort((a, b) => b.updated_at.localeCompare(a.updated_at))
  } else {
    entries = [...entries].sort((a, b) => a.name.localeCompare(b.name))
  }

  const currentFolder = folderData?.folder
  const pageTitle = isSearch
    ? isStarredPage ? 'Starred' : query ? 'Search results' : 'Browse files'
    : isSharedPage ? 'Shared with me' : currentFolder?.name ?? 'My Drive'

  async function createFolder(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setFolderError('')
    try {
      await createFolderMutation.mutateAsync({ name: folderName.trim(), parentId: folderId })
      setFolderName('')
      closeFolderDialog()
    } catch (error) {
      setFolderError(getErrorMessage(error))
    }
  }

  function closeFolderDialog() {
    setFolderDialog(false)
    if (params.get('newFolder') === '1') {
      const next = new URLSearchParams(params)
      next.delete('newFolder')
      setParams(next, { replace: true })
    }
  }

  async function openFolder(entry: DriveEntry) {
    if (entry.resource_type !== 'folder') return
    const next = new URLSearchParams()
    next.set('folder', entry.id)
    if (sharedFolder || isSharedPage) next.set('shared', '1')
    navigate(`/drive?${next.toString()}`)
    setMenuId(null)
  }

  async function openPreview(entry: DriveEntry) {
    if (!entry.file) return
    setPageError('')
    try {
      const [previewAccess, downloadAccess] = await Promise.all([
        driveApi.fileAccess(entry.id, true),
        driveApi.fileAccess(entry.id),
      ])
      setPreview({ file: entry.file, previewUrl: previewAccess.url, downloadUrl: downloadAccess.url })
      setMenuId(null)
    } catch (error) {
      setPageError(getErrorMessage(error))
    }
  }

  async function downloadFile(entry: DriveEntry) {
    setPageError('')
    try {
      const access = await driveApi.fileAccess(entry.id)
      const anchor = document.createElement('a')
      anchor.href = access.url
      anchor.target = '_blank'
      anchor.rel = 'noreferrer'
      anchor.click()
      setMenuId(null)
    } catch (error) {
      setPageError(getErrorMessage(error))
    }
  }

  async function toggleStar(entry: DriveEntry) {
    setPageError('')
    try {
      await toggleStarMutation.mutateAsync({
        type: entry.resource_type,
        id: entry.id,
        starred: entry.is_starred,
      })
      setMenuId(null)
    } catch (error) {
      setPageError(getErrorMessage(error))
    }
  }

  async function renameEntry(entry: DriveEntry) {
    const nextName = window.prompt('Enter a new name', entry.name)?.trim()
    if (!nextName || nextName === entry.name) return
    setPageError('')
    try {
      if (entry.resource_type === 'folder') await driveApi.updateFolder(entry.id, { name: nextName })
      else await driveApi.updateFile(entry.id, { name: nextName })
      await invalidate()
      setMenuId(null)
    } catch (error) {
      setPageError(getErrorMessage(error))
    }
  }

  async function trashEntry(entry: DriveEntry) {
    if (!window.confirm(`Move “${entry.name}” to Trash?`)) return
    setPageError('')
    try {
      await trashItemMutation.mutateAsync({ type: entry.resource_type, id: entry.id })
      setMenuId(null)
    } catch (error) {
      setPageError(getErrorMessage(error))
    }
  }

  async function moveEntry(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!moveTarget) return
    setPageError('')
    try {
      const target = moveFolderId || null
      if (moveTarget.resource_type === 'folder') {
        await driveApi.updateFolder(moveTarget.id, { parent_id: target })
      } else {
        await driveApi.updateFile(moveTarget.id, { folder_id: target })
      }
      setMoveTarget(null)
      await invalidate()
    } catch (error) {
      setPageError(getErrorMessage(error))
    }
  }

  const folderOptions = folderData?.folders.filter((folder) => folder.id !== moveTarget?.id) ?? []
  const shownUploads = uploads.filter((task) => task.status !== 'done' && task.status !== 'error').length
  const canCreate = !isSearch && !isSharedPage
  const showFolderDialog = folderDialog || params.get('newFolder') === '1'

  return (
    <div {...getRootProps({ className: 'drive-content' })}>
      <input {...getInputProps()} />
      {isDragActive && <div className="drop-overlay"><HardDriveUpload size={30} /> Drop to add files to {currentFolder?.name ?? 'My Drive'}</div>}
      <div className="content-heading">
        <div className="heading-copy">
          <div className="eyebrow">{isSearch ? 'Your files' : 'Workspace'}</div>
          <h1>{pageTitle}</h1>
          <div className="breadcrumbs">
            <button onClick={() => navigate('/drive')} type="button">My Drive</button>
            {breadcrumbs.map((item) => (
              <span className="breadcrumb-part" key={item.id}>
                <ChevronRight size={14} />
                <button onClick={() => {
                  const next = new URLSearchParams()
                  next.set('folder', item.id)
                  if (sharedFolder) next.set('shared', '1')
                  navigate(`/drive?${next.toString()}`)
                }} type="button">{item.name}</button>
              </span>
            ))}
            {isSharedPage && <span className="breadcrumb-current"><ChevronRight size={14} /> Shared with me</span>}
            {isStarredPage && <span className="breadcrumb-current"><ChevronRight size={14} /> Starred</span>}
          </div>
        </div>
        <div className="heading-actions">
          {canCreate && (
            <button className="button button-secondary" onClick={() => setFolderDialog(true)} type="button">
              <FolderPlus size={16} /> New folder
            </button>
          )}
          <button className="button button-primary" onClick={open} type="button">
            <Upload size={16} /> Upload files
          </button>
        </div>
      </div>

      <section className="file-section">
        {(tagsQuery.data?.length ?? 0) > 0 && (
          <div className="tag-filter-chips">
            <button
              className={!params.get('tag') ? 'active' : ''}
              onClick={() => {
                const next = new URLSearchParams(params)
                next.delete('tag')
                setParams(next)
              }}
              type="button"
            >All tags</button>
            {tagsQuery.data?.map((tag) => (
              <button
                className={params.get('tag') === tag.id ? 'active' : ''}
                key={tag.id}
                onClick={() => {
                  const next = new URLSearchParams(params)
                  next.set('tag', tag.id)
                  setParams(next)
                }}
                type="button"
              >{tag.name}</button>
            ))}
          </div>
        )}
        <div className="file-section-heading">
          <div>
            <h2>{isSearch ? `${searchQuery.data?.total ?? 0} results` : isSharedPage ? 'Shared items' : 'Files and folders'}</h2>
            <span>{entries.length ? `${entries.length} items` : 'Nothing here yet'}</span>
          </div>
          <label className="sort-control">
            <ArrowDownWideNarrow size={16} />
            <span>Sort by</span>
            <select onChange={(event) => {
              const nextSort = event.target.value
              const next = new URLSearchParams(params)
              next.set('sort', nextSort)
              setParams(next)
            }} value={sortBy}>
              <option value="name">Name</option>
              <option value="updated_at">Last modified</option>
              <option value="size_bytes">Size</option>
            </select>
          </label>
        </div>

        {pageError && <div className="inline-alert"><span>{pageError}</span><button aria-label="Dismiss error" onClick={() => setPageError('')} type="button"><X size={15} /></button></div>}
        {loading ? (
          <div className="loading-panel"><LoaderCircle className="spin" size={25} /><span>Loading your files…</span></div>
        ) : loadError ? (
          <div className="empty-panel error-panel">
            <div className="empty-icon"><X size={23} /></div>
            <h3>Couldn’t load your files</h3>
            <p>{getErrorMessage(loadError)}</p>
            <button className="button button-secondary" onClick={() => void queryClient.invalidateQueries({ queryKey: ['drive'] })} type="button">Try again</button>
          </div>
        ) : entries.length ? (
          <div className={`entry-grid ${view === 'list' ? 'list-view' : ''}`}>
            {entries.map((entry) => (
              <article className={`entry-card ${entry.resource_type === 'folder' ? 'entry-folder' : ''}`} key={`${entry.resource_type}-${entry.id}`}>
                <button className="entry-main" onClick={() => entry.resource_type === 'folder' ? void openFolder(entry) : void openPreview(entry)} type="button">
                  <span className="entry-icon">{iconFor(entry)}</span>
                  <span className="entry-text">
                    <strong title={entry.name}>{entry.name}</strong>
                    <small>{entry.resource_type === 'folder' ? 'Folder' : formatBytes(entry.size_bytes)}{entry.updated_at ? ` · ${new Date(entry.updated_at).toLocaleDateString()}` : ''}</small>
                  </span>
                </button>
                {entry.is_starred && <span aria-label="Starred" className="star-indicator"><Star fill="currentColor" size={13} /></span>}
                <div className="entry-actions">
                  {entry.resource_type === 'file' && (
                    <button aria-label={`Download ${entry.name}`} className="icon-button" onClick={() => void downloadFile(entry)} type="button"><Download size={16} /></button>
                  )}
                  <button aria-expanded={menuId === entry.id} aria-label={`More actions for ${entry.name}`} className="icon-button" onClick={() => setMenuId(menuId === entry.id ? null : entry.id)} type="button"><MoreHorizontal size={18} /></button>
                </div>
                {menuId === entry.id && (
                  <div className="entry-menu">
                    {entry.resource_type === 'file' && <button onClick={() => void openPreview(entry)} type="button"><FileImage size={15} /> Preview</button>}
                    {entry.resource_type === 'file' && entry.file && (
                      <>
                        <button onClick={() => { setVersionTarget(entry.file ?? null); setMenuId(null) }} type="button"><History size={15} /> Version history</button>
                        <button onClick={() => { setTagTarget(entry.file ?? null); setMenuId(null) }} type="button"><Tag size={15} /> Manage tags</button>
                      </>
                    )}
                    <button onClick={() => void toggleStar(entry)} type="button"><Star size={15} /> {entry.is_starred ? 'Remove from starred' : 'Add to starred'}</button>
                    {entry.owner_id === user?.id && (
                      <>
                        <button onClick={() => setShareTarget(entry)} type="button"><Share2 size={15} /> Share</button>
                        <button onClick={() => void renameEntry(entry)} type="button"><Ellipsis size={15} /> Rename</button>
                        <button onClick={() => {
                          setMoveTarget(entry)
                          setMoveFolderId(folderId ?? '')
                          setMenuId(null)
                        }} type="button"><FolderPlus size={15} /> Move to folder</button>
                        <button className="menu-danger" onClick={() => void trashEntry(entry)} type="button"><Trash2 size={15} /> Move to Trash</button>
                      </>
                    )}
                  </div>
                )}
              </article>
            ))}
          </div>
        ) : (
          <div className="empty-panel">
            <div className="empty-icon"><Search size={22} /></div>
            <h3>{isSearch ? 'No matching files' : 'Your drive is ready'}</h3>
            <p>{isSearch ? 'Try another search or clear the selected filters.' : 'Upload your first file or create a folder to get started.'}</p>
            {!isSearch && <button className="button button-primary" onClick={open} type="button"><Upload size={16} /> Upload a file</button>}
          </div>
        )}
      </section>

      {showFolderDialog && (
        <Modal title="Create a folder" onClose={closeFolderDialog}>
          <form className="modal-form" onSubmit={(event) => void createFolder(event)}>
            <label htmlFor="folder-name">Folder name</label>
            <input autoFocus id="folder-name" maxLength={255} onChange={(event) => setFolderName(event.target.value)} placeholder="Untitled folder" required value={folderName} />
            {folderError && <p className="form-error">{folderError}</p>}
            <div className="modal-footer">
              <button className="button button-quiet" onClick={closeFolderDialog} type="button">Cancel</button>
              <button className="button button-primary" disabled={!folderName.trim()} type="submit"><Plus size={16} /> Create</button>
            </div>
          </form>
        </Modal>
      )}

      {moveTarget && (
        <Modal title={`Move “${moveTarget.name}”`} onClose={() => setMoveTarget(null)}>
          <form className="modal-form" onSubmit={(event) => void moveEntry(event)}>
            <label htmlFor="move-location">Destination folder</label>
            <select id="move-location" onChange={(event) => setMoveFolderId(event.target.value)} value={moveFolderId}>
              <option value="">My Drive (root)</option>
              {folderOptions.map((folder) => <option key={folder.id} value={folder.id}>{folder.name}</option>)}
            </select>
            <p className="muted">Choose the root or one of the folders currently shown.</p>
            <div className="modal-footer">
              <button className="button button-quiet" onClick={() => setMoveTarget(null)} type="button">Cancel</button>
              <button className="button button-primary" type="submit">Move</button>
            </div>
          </form>
        </Modal>
      )}

      {shareTarget && (
        <ShareModal
          onClose={() => setShareTarget(null)}
          resourceId={shareTarget.id}
          resourceName={shareTarget.name}
          resourceType={shareTarget.resource_type}
        />
      )}
      {preview && (
        <PreviewModal
          downloadUrl={preview.downloadUrl}
          file={preview.file}
          onClose={() => setPreview(null)}
          previewUrl={preview.previewUrl}
        />
      )}
      {versionTarget && <VersionModal file={versionTarget} onClose={() => setVersionTarget(null)} />}
      {tagTarget && <TagManager file={tagTarget} onClose={() => setTagTarget(null)} />}

      {uploads.length > 0 && uploadDrawerOpen && (
        <aside aria-label="Upload progress" className="upload-drawer">
          <header>
            <div><strong>Uploads</strong><span>{shownUploads ? `${shownUploads} in progress` : 'All uploads finished'}</span></div>
            <button aria-label="Hide uploads" className="icon-button" onClick={() => setUploadDrawerOpen(false)} type="button"><X size={17} /></button>
          </header>
          <div className="upload-list">
            {uploads.map((task) => (
              <div className="upload-item" key={task.id}>
                <div className={`upload-status ${task.status}`}>
                  {task.status === 'done' ? <Check size={15} /> : task.status === 'error' ? <X size={15} /> : <LoaderCircle className="spin" size={15} />}
                </div>
                <div className="upload-copy">
                  <strong title={task.name}>{task.name}</strong>
                  <span>{task.error ?? ({ preparing: 'Preparing', uploading: `Uploading · ${task.progress}%`, verifying: 'Verifying', done: 'Complete', error: 'Could not upload' }[task.status])}</span>
                  {(task.status === 'uploading' || task.status === 'verifying') && <div className="upload-progress"><span style={{ width: `${task.progress}%` }} /></div>}
                </div>
                {task.status === 'error' && <button aria-label={`Dismiss ${task.name}`} className="icon-button" onClick={() => setUploads((current) => current.filter((entry) => entry.id !== task.id))} type="button"><X size={15} /></button>}
                {task.status === 'uploading' && task.multipartUploadId && (
                  <button
                    aria-label={`Abort ${task.name}`}
                    className="icon-button subtle-danger"
                    onClick={() => {
                      void driveApi.abortMultipart(task.multipartUploadId as string).then(() => {
                        setUploads((current) => current.map((entry) => entry.id === task.id
                          ? { ...entry, status: 'error', error: 'Upload aborted' }
                          : entry))
                      }).catch((error) => setPageError(getErrorMessage(error)))
                    }}
                    type="button"
                  ><X size={15} /></button>
                )}
              </div>
            ))}
          </div>
          {!shownUploads && <button className="clear-uploads" onClick={() => setUploads([])} type="button">Clear completed</button>}
        </aside>
      )}
      {uploads.length > 0 && !uploadDrawerOpen && (
        <button className="upload-fab" onClick={() => setUploadDrawerOpen(true)} type="button">
          <Upload size={17} /> {shownUploads ? `${shownUploads} uploading` : 'Uploads complete'}
        </button>
      )}
    </div>
  )
}
