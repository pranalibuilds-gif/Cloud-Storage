export type ResourceType = 'file' | 'folder'
export type ShareRole = 'viewer' | 'editor'
export type SearchCategory =
  | 'image'
  | 'pdf'
  | 'video'
  | 'audio'
  | 'document'
  | 'other'

export interface UserProfile {
  id: string
  email: string
  full_name: string | null
  used_bytes: number
  quota_limit_bytes: number
  created_at: string
}

export interface FolderItem {
  id: string
  name: string
  parent_id: string | null
  is_starred: boolean
  created_at: string
  updated_at: string
}

export interface FileItem {
  id: string
  name: string
  mime_type: string
  size_bytes: number
  folder_id: string | null
  status: string
  is_starred: boolean
  created_at: string
  updated_at: string
}

export type BreadcrumbItem = FolderItem

export interface FolderListing {
  folder: FolderItem | null
  breadcrumbs: BreadcrumbItem[]
  folders: FolderItem[]
  files: FileItem[]
}

export interface UploadInitResponse {
  file: FileItem
  upload_url: string
  expires_at: string
}

export interface FileAccess {
  url: string
  expires_in: number
  previewable?: boolean
}

export interface ShareEntry {
  id: string
  resource_type: ResourceType
  resource_id: string
  shared_with_id: string
  shared_with_email: string
  role: ShareRole
  created_at: string
}

export interface PublicLinkEntry {
  id: string
  resource_type: ResourceType
  resource_id: string
  resource_name: string
  public_url?: string
  has_password?: boolean
  expires_at: string | null
  created_at: string
}

export interface CreatedPublicLink extends PublicLinkEntry {
  public_url: string
}

export interface PublicViewPayload {
  requires_password: boolean
  resource_type: ResourceType
  resource_name: string
  file: FileItem | null
  folder: FolderItem | null
  breadcrumbs: BreadcrumbItem[]
  folders: FolderItem[]
  files: FileItem[]
}

export interface SearchItem {
  resource_type: ResourceType
  id: string
  name: string
  owner_id: string
  updated_at: string
  is_starred: boolean
  mime_type: string | null
  size_bytes: number | null
  parent_id: string | null
  folder_id: string | null
}

export interface SearchResponse {
  items: SearchItem[]
  total: number
  limit: number
  offset: number
}

export interface SharedResource {
  resource_type: ResourceType
  resource_id: string
  name: string
  role: ShareRole
  owner_id: string
  owner_email: string
  parent_id: string | null
  folder_id: string | null
  mime_type: string | null
  size_bytes: number | null
}

export interface TrashPayload {
  folders: FolderItem[]
  files: FileItem[]
}

export interface ApiDetail {
  code?: string
  maximum_bytes?: number
  quota_bytes?: number
  used_bytes?: number
  requested_bytes?: number
}

export interface FileVersionItem {
  id: string
  file_id: string
  version_number: number
  size_bytes: number
  mime_type: string
  created_by_id: string
  created_at: string
}

export interface MultipartInitResponse {
  upload_id: string
  file: FileItem
  expires_at: string
}

export interface TagItem {
  id: string
  owner_id: string
  name: string
  created_by_id: string
  created_at: string
}

export interface QuotaSummary {
  user_id: string
  used_bytes: number
  quota_limit_bytes: number
  available_bytes: number
  tier: string
}

export interface ActivityItem {
  id: string
  owner_id: string
  actor_type: 'user' | 'system' | 'public_visitor'
  actor_id: string | null
  action: string
  resource_type: string
  resource_id: string | null
  metadata: Record<string, string | number | boolean | null>
  created_at: string
}
