import { useState, type FormEvent } from 'react'
import { Activity, Gauge, Tag as TagIcon } from 'lucide-react'
import { driveApi } from '../api/drive'
import { getErrorMessage } from '../api/client'
import { useActivities, useQuota, useTags } from '../hooks/useDrive'

export function WorkspacePage() {
  const [activeTab, setActiveTab] = useState<'activity' | 'quota' | 'tags'>('activity')
  const activities = useActivities()
  const quota = useQuota()
  const tags = useTags()
  const [limitGb, setLimitGb] = useState('')
  const [error, setError] = useState('')
  const [success, setSuccess] = useState('')

  async function submitQuota(event: FormEvent) {
    event.preventDefault()
    setError('')
    setSuccess('')
    const gb = Number(limitGb)
    if (!Number.isFinite(gb) || gb < 0) {
      setError('Enter a valid non-negative storage limit.')
      return
    }
    try {
      await driveApi.updateQuota(Math.round(gb * 1024 * 1024 * 1024))
      setSuccess('Quota updated.')
      await quota.refetch()
    } catch (caught) {
      setError(getErrorMessage(caught))
    }
  }

  return (
    <div className="page-content">
      <div className="content-heading">
        <div className="heading-copy">
          <div className="eyebrow">Workspace controls</div>
          <h1>Activity & quota</h1>
        </div>
      </div>
      <div className="v2-tabs">
        <button className={activeTab === 'activity' ? 'active' : ''} onClick={() => setActiveTab('activity')} type="button"><Activity size={15} /> Activity</button>
        <button className={activeTab === 'quota' ? 'active' : ''} onClick={() => setActiveTab('quota')} type="button"><Gauge size={15} /> Quota</button>
        <button className={activeTab === 'tags' ? 'active' : ''} onClick={() => setActiveTab('tags')} type="button"><TagIcon size={15} /> Tags</button>
      </div>
      {activeTab === 'activity' && (
        <div className="v2-list activity-list">
          {activities.data?.map((item) => (
            <div className="v2-row" key={item.id}>
              <Activity size={16} />
              <div>
                <strong>{item.action}</strong>
                <span>{item.actor_type === 'public_visitor' ? 'Public visitor' : item.actor_type} · {item.resource_type} · {new Date(item.created_at).toLocaleString()}</span>
              </div>
            </div>
          ))}
          {!activities.data?.length && <p className="muted">No activity recorded.</p>}
        </div>
      )}
      {activeTab === 'quota' && (
        <div className="quota-panel">
          {quota.data && (
            <>
              <strong>{formatBytes(quota.data.used_bytes)} used of {formatBytes(quota.data.quota_limit_bytes)}</strong>
              <div className="storage-track"><span style={{ width: `${Math.min(100, quota.data.quota_limit_bytes ? (quota.data.used_bytes / quota.data.quota_limit_bytes) * 100 : 0)}%` }} /></div>
              <small>{quota.data.tier} tier · {formatBytes(quota.data.available_bytes)} available</small>
            </>
          )}
          <form className="modal-form" onSubmit={submitQuota}>
            <label htmlFor="quota-gb">Quota limit (GB)</label>
            <input id="quota-gb" min="0" onChange={(event) => setLimitGb(event.target.value)} step="0.1" type="number" value={limitGb} />
            {error && <p className="form-error">{error}</p>}
            {success && <p className="form-success">{success}</p>}
            <button className="button button-primary" type="submit">Update quota</button>
          </form>
        </div>
      )}
      {activeTab === 'tags' && (
        <div className="v2-list">
          {tags.data?.map((tag) => (
            <div className="v2-row" key={tag.id}><TagIcon size={16} /><div><strong>{tag.name}</strong><span>Workspace tag</span></div></div>
          ))}
          {!tags.data?.length && <p className="muted">No workspace tags yet.</p>}
        </div>
      )}
    </div>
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
