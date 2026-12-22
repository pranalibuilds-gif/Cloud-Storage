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
  FileVersionItem,
  MultipartInitResponse,
  TagItem,
  QuotaSummary,
  ActivityItem,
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
  async multipartUpload(
    file: File,
    folderId: string | null,
    onProgress: (progress: number) => void,
    onUploadId?: (uploadId: string) => void,
  ): Promise<FileItem> {
    const { data: initialized } = await api.post<MultipartInitResponse>('/files/multipart/init', {
      filename: file.name,
      mime_type: file.type || 'application/octet-stream',
      size_bytes: file.size,
      folder_id: folderId,
    })
    onUploadId?.(initialized.upload_id)

    const partSize = 64 * 1024 * 1024
    const partCount = Math.ceil(file.size / partSize)
    const completedParts: Array<{ PartNumber: number; ETag: string }> = []
    for (let index = 0; index < partCount; index += 1) {
      const partNumber = index + 1
      const { data: part } = await api.post<{ url: string }>(
        `/files/multipart/${encodeURIComponent(initialized.upload_id)}/part-url`,
        { part_number: partNumber },
      )
      const blob = file.slice(index * partSize, Math.min((index + 1) * partSize, file.size))
      const response = await axios.put(part.url, blob, {
        withCredentials: false,
        headers: { 'Content-Type': file.type || 'application/octet-stream' },
        onUploadProgress: (event) => {
          const bytesBefore = index * partSize
          const loaded = bytesBefore + (event.loaded || 0)
          onProgress(Math.min(100, Math.round((loaded / file.size) * 100)))
        },
      })
      const etag = response.headers.etag
      if (!etag) throw new Error('The object store did not return an ETag for this part.')
      completedParts.push({ PartNumber: partNumber, ETag: String(etag) })
    }

    const { data } = await api.post<{ file: FileItem }>(
      `/files/multipart/${encodeURIComponent(initialized.upload_id)}/complete`,
      { parts: completedParts },
    )
    return data.file
  },
  async abortMultipart(uploadId: string): Promise<void> {
    await api.post(`/files/multipart/${encodeURIComponent(uploadId)}/abort`)
  },
  async listVersions(fileId: string): Promise<FileVersionItem[]> {
    const { data } = await api.get<FileVersionItem[]>(`/files/${fileId}/versions`)
    return data
  },
  async initVersion(fileId: string, size: number, mimeType: string): Promise<{ version_id: string; upload_url: string; expires_at: string }> {
    const { data } = await api.post<{ version_id: string; upload_url: string; expires_at: string }>(
      `/files/${fileId}/versions/init`,
      { size_bytes: size, mime_type: mimeType },
    )
    return data
  },
  async completeVersion(fileId: string, versionId: string): Promise<FileVersionItem> {
    const { data } = await api.post<FileVersionItem>(
      `/files/${fileId}/versions/${versionId}/complete`,
    )
    return data
  },
  async restoreVersion(fileId: string, versionId: string): Promise<FileItem> {
    const { data } = await api.post<FileItem>(`/files/${fileId}/versions/${versionId}/restore`)
    return data
  },
  async versionAccess(fileId: string, versionId: string, preview = false): Promise<FileAccess> {
    const suffix = preview ? 'preview' : 'download'
    const { data } = await api.get<FileAccess>(`/files/${fileId}/versions/${versionId}/${suffix}`)
    return data
  },
  async listTags(search?: string): Promise<TagItem[]> {
    const { data } = await api.get<TagItem[]>('/tags', { params: search ? { search } : undefined })
    return data
  },
  async createTag(name: string): Promise<TagItem> {
    const { data } = await api.post<TagItem>('/tags', { name })
    return data
  },
  async updateTag(id: string, name: string): Promise<TagItem> {
    const { data } = await api.patch<TagItem>(`/tags/${id}`, { name })
    return data
  },
  async deleteTag(id: string): Promise<void> {
    await api.delete(`/tags/${id}`)
  },
  async attachTag(fileId: string, tagId: string): Promise<void> {
    await api.post(`/tags/files/${fileId}/attach`, { tag_id: tagId })
  },
  async detachTag(fileId: string, tagId: string): Promise<void> {
    await api.post(`/tags/files/${fileId}/detach`, { tag_id: tagId })
  },
  async filterByTags(tagIds: string[]): Promise<FileItem[]> {
    const { data } = await api.get<FileItem[]>('/tags/filter/files', {
      params: { tag_id: tagIds },
    })
    return data
  },
  async quota(): Promise<QuotaSummary> {
    const { data } = await api.get<QuotaSummary>('/quotas/me')
    return data
  },
  async updateQuota(limitBytes: number): Promise<QuotaSummary> {
    const { data } = await api.patch<QuotaSummary>('/quotas/me', { quota_limit_bytes: limitBytes })
    return data
  },
  async activities(limit = 50, offset = 0): Promise<ActivityItem[]> {
    const { data } = await api.get<ActivityItem[]>('/activities', { params: { limit, offset } })
    return data
  },
}
