import { X } from 'lucide-react'
import type { PropsWithChildren } from 'react'

interface ModalProps extends PropsWithChildren {
  title: string
  onClose: () => void
  wide?: boolean
}

export function Modal({ title, onClose, wide = false, children }: ModalProps) {
  return (
    <div className="modal-backdrop" onMouseDown={(event) => {
      if (event.target === event.currentTarget) onClose()
    }}>
      <section
        aria-labelledby="modal-title"
        aria-modal="true"
        className={`modal-panel${wide ? ' modal-wide' : ''}`}
        role="dialog"
      >
        <header className="modal-heading">
          <h2 id="modal-title">{title}</h2>
          <button aria-label="Close dialog" className="icon-button" onClick={onClose} type="button">
            <X size={19} />
          </button>
        </header>
        {children}
      </section>
    </div>
  )
}
