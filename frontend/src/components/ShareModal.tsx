import { useState, type FormEvent } from 'react'
import { Copy, Link2, LoaderCircle, Mail, Trash2, Users } from 'lucide-react'
import { getErrorMessage } from '../api/client'
import { Modal } from './Modal'
import type { ResourceType, ShareRole } from '../types/api'
import {
  useCreatePublicLink,
  usePublicLinks,
  useRevokePublicLink,
  useRevokeShare,
  useShareResource,
  useShares,
} from '../hooks/useDrive'

interface ShareModalProps {
  resourceType: ResourceType
  resourceId: string
  resourceName: string
  onClose: () => void
}

function visitorUrl(publicUrl?: string): string {
  if (!publicUrl) return ''
  const token = new URL(publicUrl, window.location.origin).pathname.split('/').filter(Boolean).at(-1)
  return token ? `${window.location.origin}/public/${token}` : publicUrl
}

export function ShareModal({
  resourceType,
  resourceId,
  resourceName,
  onClose,
}: ShareModalProps) {
  const [email, setEmail] = useState('')
  const [role, setRole] = useState<ShareRole>('viewer')
  const [password, setPassword] = useState('')
  const [expiresAt, setExpiresAt] = useState('')
  const [notice, setNotice] = useState('')
  const [createdUrl, setCreatedUrl] = useState('')
  const [error, setError] = useState('')
  const sharesQuery = useShares(resourceType, resourceId)
  const linksQuery = usePublicLinks(resourceType, resourceId)
  const updateShare = useShareResource()
  const createLink = useCreatePublicLink()
  const revokeShareMutation = useRevokeShare()
  const revokeLinkMutation = useRevokePublicLink()

  async function submitShare(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setError('')
    setNotice('')
    try {
      await updateShare.mutateAsync({ type: resourceType, id: resourceId, email, role })
      setEmail('')
      setNotice('Access updated.')
    } catch (cause) {
      setError(getErrorMessage(cause))
    }
  }

  async function submitLink(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setError('')
    setNotice('')
    try {
      const created = await createLink.mutateAsync({
        type: resourceType,
        id: resourceId,
        password: password || undefined,
        expiresAt: expiresAt ? new Date(expiresAt).toISOString() : undefined,
      })
      setPassword('')
      setExpiresAt('')
      setCreatedUrl(visitorUrl(created.public_url))
      setNotice('Link created. Copy it now; the server does not show it again.')
    } catch (cause) {
      setError(getErrorMessage(cause))
    }
  }

  async function copyCreatedLink() {
    try {
      await navigator.clipboard.writeText(createdUrl)
      setNotice('Public link copied.')
    } catch (cause) {
      setError(getErrorMessage(cause))
    }
  }

  async function revokeShare(id: string) {
    setError('')
    try {
      await revokeShareMutation.mutateAsync(id)
    } catch (cause) {
      setError(getErrorMessage(cause))
    }
  }

  async function revokeLink(id: string) {
    setError('')
    try {
      await revokeLinkMutation.mutateAsync(id)
    } catch (cause) {
      setError(getErrorMessage(cause))
    }
  }

  const loading = sharesQuery.isLoading || linksQuery.isLoading

  return (
    <Modal title={`Share “${resourceName}”`} onClose={onClose} wide>
      <div className="share-columns">
        <section className="share-section">
          <div className="section-title"><Users size={17} /> People with access</div>
          {loading ? <p className="muted">Loading access…</p> : (
            <div className="share-list">
              {sharesQuery.data?.length ? sharesQuery.data.map((share) => (
                <div className="share-row" key={share.id}>
                  <div className="avatar avatar-small">{share.shared_with_email[0]?.toUpperCase()}</div>
                  <div className="share-person">
                    <strong>{share.shared_with_email}</strong>
                    <span>{share.role === 'editor' ? 'Editor' : 'Viewer'}</span>
                  </div>
                  <select
                    aria-label={`Role for ${share.shared_with_email}`}
                    value={share.role}
                    onChange={(event) => {
                      const nextRole = event.target.value as ShareRole
                      setError('')
                      setNotice('')
                      updateShare.mutate(
                        { type: resourceType, id: resourceId, email: share.shared_with_email, role: nextRole },
                        {
                          onSuccess: () => setNotice('Access updated.'),
                          onError: (cause) => setError(getErrorMessage(cause)),
                        },
                      )
                    }}
                  >
                    <option value="viewer">Viewer</option>
                    <option value="editor">Editor</option>
                  </select>
                  <button
                    aria-label={`Remove ${share.shared_with_email}`}
                    className="icon-button subtle-danger"
                    onClick={() => void revokeShare(share.id)}
                    type="button"
                  >
                    <Trash2 size={16} />
                  </button>
                </div>
              )) : <p className="muted">Only you have access right now.</p>}
            </div>
          )}
          <form className="share-form" onSubmit={(event) => void submitShare(event)}>
            <label htmlFor="share-email">Invite by email</label>
            <div className="inline-form">
              <input
                autoComplete="email"
                id="share-email"
                onChange={(event) => setEmail(event.target.value)}
                placeholder="name@example.com"
                required
                type="email"
                value={email}
              />
              <select aria-label="Share role" onChange={(event) => setRole(event.target.value as ShareRole)} value={role}>
                <option value="viewer">Viewer</option>
                <option value="editor">Editor</option>
              </select>
              <button className="button button-primary" disabled={updateShare.isPending} type="submit">
                {updateShare.isPending ? <LoaderCircle className="spin" size={16} /> : <Mail size={16} />}
                Send
              </button>
            </div>
          </form>
        </section>

        <section className="share-section">
          <div className="section-title"><Link2 size={17} /> Public links</div>
          <p className="muted">Anyone with a link can view this {resourceType}. You can add a password or expiry.</p>
          <form className="share-form" onSubmit={(event) => void submitLink(event)}>
            <label htmlFor="link-password">Optional password</label>
            <input
              id="link-password"
              minLength={8}
              onChange={(event) => setPassword(event.target.value)}
              placeholder="At least 8 characters"
              type="password"
              value={password}
            />
            <label htmlFor="link-expiry">Optional expiration</label>
            <input
              id="link-expiry"
              onChange={(event) => setExpiresAt(event.target.value)}
              type="datetime-local"
              value={expiresAt}
            />
            <button className="button button-primary" disabled={createLink.isPending} type="submit">
              {createLink.isPending ? <LoaderCircle className="spin" size={16} /> : <Link2 size={16} />}
              Create public link
            </button>
          </form>
          <div className="share-list public-link-list">
            {linksQuery.data?.map((link) => (
              <div className="share-row" key={link.id}>
                <div className="share-person">
                  <strong>{link.has_password ? 'Password protected link' : 'Anyone with the link'}</strong>
                  <span>{link.expires_at ? `Expires ${new Date(link.expires_at).toLocaleDateString()}` : 'No expiration'}</span>
                </div>
                <button aria-label="Revoke public link" className="icon-button subtle-danger" onClick={() => void revokeLink(link.id)} type="button">
                  <Trash2 size={16} />
                </button>
              </div>
            ))}
            {!linksQuery.data?.length && <p className="muted">No public links have been created.</p>}
          </div>
        </section>
      </div>
      {(error || notice) && <p className={error ? 'form-error' : 'form-success'}>{error || notice}</p>}
      {createdUrl && (
        <div className="created-link">
          <input aria-label="New public link" readOnly value={createdUrl} />
          <button className="button button-secondary" onClick={() => void copyCreatedLink()} type="button"><Copy size={15} /> Copy link</button>
        </div>
      )}
    </Modal>
  )
}
