import { Download, ExternalLink, FileText } from 'lucide-react'
import { Modal } from './Modal'
import type { FileItem } from '../types/api'

interface PreviewModalProps {
  file: FileItem
  previewUrl: string
  downloadUrl: string
  onClose: () => void
}

export function PreviewModal({
  file,
  previewUrl,
  downloadUrl,
  onClose,
}: PreviewModalProps) {
  const mime = file.mime_type.split(';', 1)[0].trim().toLowerCase()
  const imageTypes = ['image/jpeg', 'image/png', 'image/gif', 'image/webp']
  const isImage = imageTypes.includes(mime)
  const isPdf = mime === 'application/pdf'

  return (
    <Modal title={file.name} onClose={onClose} wide>
      <div className="preview-stage">
        {isImage ? (
          <img alt={file.name} className="preview-image" src={previewUrl} />
        ) : isPdf ? (
          <iframe className="preview-frame" src={previewUrl} title={`Preview of ${file.name}`} />
        ) : (
          <div className="preview-fallback">
            <FileText size={42} />
            <strong>Preview isn’t available for this file</strong>
            <span>Download it to open it on your device.</span>
          </div>
        )}
      </div>
      <footer className="modal-footer">
        <a className="button button-secondary" href={downloadUrl} rel="noreferrer" target="_blank">
          <Download size={16} /> Download
        </a>
        {isPdf && (
          <a className="button button-quiet" href={previewUrl} rel="noreferrer" target="_blank">
            <ExternalLink size={16} /> Open in new tab
          </a>
        )}
      </footer>
    </Modal>
  )
}
