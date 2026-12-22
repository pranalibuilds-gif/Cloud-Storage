import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { driveApi, type SearchOptions } from '../api/drive'
import type { FileItem, PublicViewPayload, ResourceType, ShareRole } from '../types/api'

export const driveKeys = {
  folder: (id: string | null) => ['drive', 'folder', id] as const,
  trash: ['drive', 'trash'] as const,
  search: (options: SearchOptions) => ['drive', 'search', options] as const,
  shared: ['drive', 'shared'] as const,
}

export function useFolder(folderId: string | null, enabled = true, sortBy = 'name') {
  return useQuery({
    queryKey: [...driveKeys.folder(folderId), sortBy],
    queryFn: () => driveApi.folder(folderId, sortBy),
    enabled,
  })
}

export function useTrash() {
  return useQuery({ queryKey: driveKeys.trash, queryFn: driveApi.trash })
}

export function useShares(type: ResourceType, id: string) {
  return useQuery({
    queryKey: ['shares', type, id],
    queryFn: () => driveApi.shares(type, id),
    enabled: Boolean(id),
  })
}

export function usePublicLinks(type: ResourceType, id: string) {
  return useQuery({
    queryKey: ['public-links', type, id],
    queryFn: () => driveApi.publicLinks(type, id),
    enabled: Boolean(id),
  })
}

export function usePublicResource(token: string, folderId?: string) {
  return useQuery<PublicViewPayload>({
    queryKey: ['public-resource', token, folderId],
    queryFn: () => driveApi.publicResource(token, folderId),
    enabled: Boolean(token),
    retry: false,
  })
}

export function useSearch(options: SearchOptions, enabled = true) {
  return useQuery({
    queryKey: driveKeys.search(options),
    queryFn: () => driveApi.search(options),
    enabled,
  })
}

export function useSharedWithMe(enabled = true) {
  return useQuery({ queryKey: driveKeys.shared, queryFn: driveApi.sharedWithMe, enabled })
}

export function useInvalidateDrive() {
  const queryClient = useQueryClient()
  return async () => {
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ['drive'] }),
      queryClient.invalidateQueries({ queryKey: ['auth', 'me'] }),
    ])
  }
}

export function useCreateFolder() {
  const invalidate = useInvalidateDrive()
  return useMutation({
    mutationFn: ({ name, parentId }: { name: string; parentId: string | null }) =>
      driveApi.createFolder(name, parentId),
    onSuccess: invalidate,
  })
}

export function useUploadFile() {
  const invalidate = useInvalidateDrive()
  return useMutation({
    mutationFn: async ({
      file,
      folderId,
      onProgress,
      onPhase,
      onUploadId,
    }: {
      file: File
      folderId: string | null
      onProgress: (progress: number) => void
      onPhase: (phase: 'uploading' | 'verifying') => void
      onUploadId?: (uploadId: string) => void
    }): Promise<FileItem> => {
      if (file.size > 100 * 1024 * 1024) {
        onPhase('uploading')
        return driveApi.multipartUpload(file, folderId, onProgress, onUploadId)
      }
      const upload = await driveApi.initUpload(file, folderId)
      onPhase('uploading')
      await driveApi.uploadBlob(upload.upload_url, file, onProgress)
      onPhase('verifying')
      return driveApi.completeUpload(upload.file.id)
    },
    onSuccess: invalidate,
  })
}

export function useToggleStar() {
  const invalidate = useInvalidateDrive()
  return useMutation({
    mutationFn: async ({
      type,
      id,
      starred,
    }: {
      type: ResourceType
      id: string
      starred: boolean
    }) => {
      if (type === 'folder') {
        await driveApi.updateFolder(id, { is_starred: !starred })
      } else {
        await driveApi.updateFile(id, { is_starred: !starred })
      }
    },
    onSuccess: invalidate,
  })
}

export function useTrashItem() {
  const invalidate = useInvalidateDrive()
  return useMutation({
    mutationFn: ({ type, id }: { type: ResourceType; id: string }) =>
      type === 'folder' ? driveApi.trashFolder(id) : driveApi.trashFile(id),
    onSuccess: invalidate,
  })
}

export function useShareResource() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({
      type,
      id,
      email,
      role,
    }: {
      type: ResourceType
      id: string
      email: string
      role: ShareRole
    }) => driveApi.createShare(type, id, email, role),
    onSuccess: async () => {
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['drive'] }),
        queryClient.invalidateQueries({ queryKey: ['shares'] }),
      ])
    },
  })
}

export function useRevokeShare() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: driveApi.revokeShare,
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ['shares'] })
      await queryClient.invalidateQueries({ queryKey: ['drive'] })
    },
  })
}

export function useCreatePublicLink() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({
      type,
      id,
      password,
      expiresAt,
    }: {
      type: ResourceType
      id: string
      password?: string
      expiresAt?: string
    }) => driveApi.createPublicLink(type, id, password, expiresAt),
    onSuccess: async () => {
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['public-links'] }),
        queryClient.invalidateQueries({ queryKey: ['drive'] }),
      ])
    },
  })
}

export function useRevokePublicLink() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: driveApi.revokePublicLink,
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ['public-links'] })
    },
  })
}

export function useRestoreTrashItem() {
  const invalidate = useInvalidateDrive()
  return useMutation({
    mutationFn: ({ type, id }: { type: ResourceType; id: string }) =>
      driveApi.restore(type, id),
    onSuccess: invalidate,
  })
}

export function useDeleteForever() {
  const invalidate = useInvalidateDrive()
  return useMutation({
    mutationFn: ({ type, id }: { type: ResourceType; id: string }) =>
      driveApi.deleteForever(type, id),
    onSuccess: invalidate,
  })
}

export function useEmptyTrash() {
  const invalidate = useInvalidateDrive()
  return useMutation({
    mutationFn: driveApi.emptyTrash,
    onSuccess: invalidate,
  })
}

export function useVersions(fileId: string | null) {
  return useQuery({
    queryKey: ['versions', fileId],
    queryFn: () => driveApi.listVersions(fileId as string),
    enabled: Boolean(fileId),
  })
}

export function useTags(search?: string) {
  return useQuery({
    queryKey: ['tags', search ?? ''],
    queryFn: () => driveApi.listTags(search),
  })
}

export function useQuota() {
  return useQuery({
    queryKey: ['quota', 'me'],
    queryFn: driveApi.quota,
  })
}

export function useActivities(offset = 0) {
  return useQuery({
    queryKey: ['activities', offset],
    queryFn: () => driveApi.activities(50, offset),
  })
}
