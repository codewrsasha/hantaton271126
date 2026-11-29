import type { RefObject } from 'react'

export function Composer({
  canChat,
  canCheck,
  canSend,
  editingOpen,
  staged,
  draft,
  inputRef,
  statusNote,
  onSubmit,
  onDraftChange,
  onEditStaged,
  onRemoveStaged,
  onAttachClick,
}: {
  canChat: boolean
  canCheck: boolean
  canSend: boolean
  editingOpen: boolean
  staged: File[]
  draft: string
  inputRef: RefObject<HTMLTextAreaElement | null>
  statusNote: string
  onSubmit: () => void
  onDraftChange: (value: string) => void
  onEditStaged: (file: File) => void
  onRemoveStaged: () => void
  onAttachClick: () => void
}) {
  return (
    <div className="composer-area">
      {canChat && (
        <form className="composer" onSubmit={e => { e.preventDefault(); onSubmit() }}>
          {staged.map((file, index) => (
            <div className="attachment-card" key={index}>
              <button
                type="button"
                className="attachment-open"
                disabled={!canCheck || editingOpen}
                onClick={() => onEditStaged(file)}
                aria-label={'Редактировать ' + file.name}
              >
                <span className="attachment-icon" aria-hidden="true">{file.name.split('.').pop()?.toUpperCase()}</span>
                <span className="attachment-name" title={file.name}>{file.name}<small>Редактировать документ</small></span>
              </button>
              <button
                type="button"
                className="attachment-remove"
                aria-label={'Убрать ' + file.name}
                disabled={editingOpen}
                onClick={onRemoveStaged}
              >×</button>
            </div>
          ))}
          <textarea
            ref={inputRef}
            rows={2}
            maxLength={1500}
            value={draft}
            aria-label="Сообщение"
            placeholder="Спросите о приказе или приложенном файле…"
            onChange={e => onDraftChange(e.target.value)}
            onKeyDown={e => {
              if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
                e.preventDefault()
                onSubmit()
              }
            }}
          />
          <div className="compose-actions">
            <div>
              <button type="button" className="attach-file" disabled={!canCheck || editingOpen} onClick={onAttachClick}>Прикрепить файл</button>
              <span> PDF / DOCX</span>
            </div>
            <button
              type="submit"
              aria-label={staged.length ? 'Проверить документ' : 'Отправить сообщение'}
              title={staged.length ? 'Проверить документ' : 'Отправить сообщение'}
              disabled={(!draft.trim() && !staged.length) || !canSend}
            >↑</button>
          </div>
        </form>
      )}
      {statusNote && <p className="compose-note" role="status">{statusNote}</p>}
    </div>
  )
}
