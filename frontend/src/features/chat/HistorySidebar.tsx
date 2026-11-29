import type { RefObject } from 'react'
import type { RequestState } from '../../shared/api'
import type { RequirementRevision } from '../../shared/contracts'
import { legacyDialog, type Thread } from './history'

export function HistorySidebar({
  historyOpen,
  historyError,
  history,
  selected,
  deleting,
  metadata,
  catalogTrigger,
  onNewChat,
  onSelectChat,
  onDeleteChat,
  onOpenCatalog,
}: {
  historyOpen: boolean
  historyError: string
  history: Thread[]
  selected: string
  deleting: string | null
  metadata: RequestState<RequirementRevision>
  catalogTrigger: RefObject<HTMLButtonElement | null>
  onNewChat: () => void
  onSelectChat: (id: string) => void
  onDeleteChat: (id: string, title: string) => void
  onOpenCatalog: () => void
}) {
  return (
    <aside className={'history-rail' + (historyOpen ? ' expanded' : '')} aria-label="История чатов">
      <button className="new-chat" onClick={onNewChat}><span aria-hidden="true">＋</span> Новый чат</button>
      <h2 className="panel-label">История чатов</h2>
      {historyError && <p className="rail-empty" role="alert">{historyError}</p>}
      <div className="history-scroll">
        {history.length ? history.map(t => {
          const title = t.id === legacyDialog ? 'Ранее загруженные файлы' : t.drafting
            ? t.drafting.label ?? 'Формирование документа' : t.turns[0]?.question ?? t.firstFilename ?? 'Диалог'
          return (
            <div className="history-row" key={t.id}>
              <button
                aria-current={t.id === selected ? 'true' : undefined}
                disabled={deleting === t.id}
                className="thread-link"
                title={title}
                onClick={() => onSelectChat(t.id)}
              >{title}</button>
              <button
                type="button"
                className="thread-delete"
                title="Удалить диалог"
                aria-label={`Удалить диалог «${title}»`}
                disabled={deleting !== null}
                onClick={() => onDeleteChat(t.id, title)}
              >×</button>
            </div>
          )
        }) : <p className="rail-empty">Здесь появятся ваши диалоги.</p>}
      </div>
      <button
        ref={catalogTrigger}
        type="button"
        className="source-card"
        aria-haspopup="dialog"
        onClick={onOpenCatalog}
      >
        <span className="book-cover" aria-hidden="true">117</span>
        <span>
          <small>Нормативная база</small>
          <strong>Приказ ФСТЭК № 117</strong>
          <small>{metadata.state === 'ready' ? 'Пунктов: ' + metadata.data.requirement_count : 'Каталог требований'} · Для чтения</small>
        </span>
      </button>
    </aside>
  )
}
