import { api, axios } from './client'
import type {
  FileAccess,
  FileItem,
  FolderItem,
  FolderListing,
  CreatedPublicLink,
  PublicLinkEntry,
  PublicViewPayload,
  ResourceType,
  SearchCategory,
  SearchResponse,
  ShareEntry,
  ShareRole,
  SharedResource,
  TrashPayload,
  UploadInitResponse,
} from '../types/api'

export interface SearchOptions {
  q?: string
  category?: SearchCategory
  starred?: boolean
  sort_by?: 'name' | 'updated_at' | 'size_bytes'
  sort_order?: 'asc' | 'desc'
}

export const driveApi = {
  async folder(folderId: string | null, sortBy = 'name'): Promise<FolderListing> {
    const path = folderId ? `/folders/${folderId}` : '/folders'
    const { data } = await api.get<FolderListing>(path, {
      params: {
        sort_by: sortBy === 'name' ? 'name' : 'updated_at',
        sort_order: 'desc',
      },
    })
    return data
  },
  async createFolder(name: string, parent_id: string | null): Promise<FolderItem> {
    const { data } = await api.post<FolderItem>('/folders', { name, parent_id })
    return data
  },
  async updateFolder(id: string, payload: Partial<Pick<FolderItem, 'name' | 'parent_id' | 'is_starred'>>): Promise<FolderItem> {
    const { data } = await api.patch<FolderItem>(`/folders/${id}`, payload)
    return data
  },
  async trashFolder(id: string): Promise<void> {
    await api.delete(`/folders/${id}`)
  },
  async updateFile(
    id: string,
    payload: Partial<Pick<FileItem, 'name' | 'folder_id' | 'is_starred'>>,
  ): Promise<FileItem> {
    const { data } = await api.patch<FileItem>(`/files/${id}`, payload)
    return data
  },
  async trashFile(id: string): Promise<void> {
    await api.delete(`/files/${id}`)
  },
  async initUpload(file: File, folderId: string | null): Promise<UploadInitResponse> {
    const { data } = await api.post<UploadInitResponse>('/files/init-upload', {
      filename: file.name,
      mime_type: file.type || 'application/octet-stream',
      size_bytes: file.size,
      folder_id: folderId,
    })
    return data
  },
  async uploadBlob(
    url: string,
    file: File,
    onProgress: (progress: number) => void,
  ): Promise<void> {
    await axios.put(url, file, {
      withCredentials: false,
      headers: { 'Content-Type': file.type || 'application/octet-stream' },
      onUploadProgress: (event) => {
        if (event.total) onProgress(Math.round((event.loaded / event.total) * 100))
      },
    })
  },
  async completeUpload(fileId: string): Promise<FileItem> {
    const { data } = await api.post<{ file: FileItem }>(`/files/${fileId}/complete-upload`)
    return data.file
  },
  async fileAccess(fileId: string, preview = false): Promise<FileAccess> {
    const suffix = preview ? 'preview' : 'download'
    const { data } = await api.get<FileAccess>(`/files/${fileId}/${suffix}`)
    return data
  },
  async trash(): Promise<TrashPayload> {
    const { data } = await api.get<TrashPayload>('/trash')
    return data
  },
  async restore(type: ResourceType, id: string): Promise<void> {
    await api.post(`/trash/${type === 'file' ? 'files' : 'folders'}/${id}/restore`)
  },
  async deleteForever(type: ResourceType, id: string): Promise<void> {
    await api.delete(`/trash/${type === 'file' ? 'files' : 'folders'}/${id}`)
  },
  async emptyTrash(): Promise<void> {
    await api.delete('/trash')
  },
  async search(options: SearchOptions): Promise<SearchResponse> {
    const { data } = await api.get<SearchResponse>('/search', {
      params: { limit: 100, ...options },
    })
    return data
  },
  async sharedWithMe(): Promise<SharedResource[]> {
    const { data } = await api.get<{ items: SharedResource[] }>('/shares/shared-with-me')
    return data.items
  },
  async shares(type: ResourceType, id: string): Promise<ShareEntry[]> {
    const { data } = await api.get<{ items: ShareEntry[] }>('/shares', {
      params: { resource_type: type, resource_id: id },
    })
    return data.items
  },
  async createShare(
    resource_type: ResourceType,
    resource_id: string,
    target_email: string,
    role: ShareRole,
  ): Promise<ShareEntry> {
    const { data } = await api.post<ShareEntry>('/shares', {
      resource_type,
      resource_id,
      target_email,
      role,
    })
    return data
  },
  async revokeShare(id: string): Promise<void> {
    await api.delete(`/shares/${id}`)
  },
  async publicLinks(type: ResourceType, id: string): Promise<PublicLinkEntry[]> {
    const { data } = await api.get<{ items: PublicLinkEntry[] }>('/public-links', {
      params: { resource_type: type, resource_id: id },
    })
    return data.items
  },
  async createPublicLink(
    resource_type: ResourceType,
    resource_id: string,
    password?: string,
    expires_at?: string,
  ): Promise<CreatedPublicLink> {
    const { data } = await api.post<CreatedPublicLink>('/public-links', {
      resource_type,
      resource_id,
      password: password || null,
      expires_at: expires_at || null,
    })
    return data
  },
  async revokePublicLink(id: string): Promise<void> {
    await api.delete(`/public-links/${id}`)
  },
  async publicResource(token: string, folderId?: string): Promise<PublicViewPayload> {
    const path = folderId
      ? `/public/${encodeURIComponent(token)}/folders/${folderId}`
      : `/public/${encodeURIComponent(token)}`
    const { data } = await api.get<PublicViewPayload>(path)
    return data
  },
  async verifyPublicPassword(token: string, password: string): Promise<void> {
    await api.post(`/public/${encodeURIComponent(token)}/verify-password`, { password })
  },
  async publicFileAccess(token: string, fileId: string, preview = false): Promise<FileAccess> {
    const suffix = preview ? 'preview' : 'download'
    const { data } = await api.get<FileAccess>(
      `/public/${encodeURIComponent(token)}/files/${fileId}/${suffix}`,
    )
    return data
  },
}
