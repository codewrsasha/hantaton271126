import type { RefObject } from 'react'
import type { AnalysisRun } from '../../shared/contracts'
import { locationLabel } from '../../shared/locationLabel'
import { AnswerAttachment, ChatAnalysis } from '../analysis/ChatAnalysis'
import type { Exchange } from './history'

function citationHref(citation: Exchange['citations'][number]) {
  if (citation.source_url && /^https:\/\/publication\.pravo\.gov\.ru\/document\/\d+$/.test(citation.source_url)) {
    return citation.source_url
  }
  return '#requirements?' + new URLSearchParams({ requirement: citation.id, revision: citation.revision, clause: citation.clause })
}

export function MessageStream({
  streamRef,
  emptyChat,
  hasFiles,
  hasStaged,
  canCheck,
  canSend,
  currentJob,
  serverAnalyzing,
  analysis,
  busy,
  editingDocumentId,
  turns,
  waiting,
  onAttachClick,
  onAnalyzeExisting,
  onSuggestion,
  onStartDrafting,
  onRetryAnalysis,
  onOpenDocument,
}: {
  streamRef: RefObject<HTMLDivElement | null>
  emptyChat: boolean
  hasFiles: boolean
  hasStaged: boolean
  canCheck: boolean
  canSend: boolean
  currentJob: { id: string; stage: 'upload' | 'analysis' } | null
  serverAnalyzing: boolean
  analysis: AnalysisRun | undefined
  busy: boolean
  editingDocumentId: string | undefined
  turns: Exchange[]
  waiting: string | null
  onAttachClick: () => void
  onAnalyzeExisting: () => void
  onSuggestion: (item: string) => void
  onStartDrafting: () => void
  onRetryAnalysis: (ids: string[]) => void
  onOpenDocument: (doc: { id: string; filename: string }) => void
}) {
  return (
    <div ref={streamRef} className={'message-stream' + (emptyChat ? ' is-empty' : '')} aria-live="polite">
      {emptyChat && (
        <div className={'welcome' + (!hasFiles && !hasStaged ? ' welcome-modes' : '')}>
          <section aria-labelledby="check-title">
            <h1 id="check-title">Проверка документа</h1>
            <p>Прикрепите PDF или DOCX для предварительной проверки по приказу ФСТЭК № 117.</p>
            <div className="suggestions">
              <button type="button" className="welcome-action" disabled={!canCheck} onClick={onAttachClick}>Прикрепить файл</button>
              {hasFiles && !hasStaged && (
                <button type="button" disabled={!canCheck} onClick={onAnalyzeExisting}>Проверить загруженные файлы</button>
              )}
              {['Пункт 1', 'Управление доступом', 'Классы защищённости'].map(item => (
                <button type="button" key={item} disabled={!canSend} onClick={() => onSuggestion(item)}>{item}</button>
              ))}
            </div>
          </section>
          {!hasFiles && !hasStaged && (
            <section aria-labelledby="draft-title">
              <h2 id="draft-title">Формирование документа</h2>
              <p>Выберите вид документа и ответьте на вопросы. Готовый черновик можно отредактировать и сохранить.</p>
              <div className="suggestions">
                <button type="button" className="welcome-action" onClick={onStartDrafting}>Начать формирование</button>
              </div>
            </section>
          )}
        </div>
      )}
      {(currentJob || serverAnalyzing) && (
        <div className="transcript">
          <p className="analysis-progress" role="status">
            {currentJob?.stage === 'upload' ? 'Загрузка и извлечение текста…' : 'Модель разбирает найденные фрагменты. Это может занять несколько минут.'}
          </p>
        </div>
      )}
      {analysis && !currentJob && !serverAnalyzing && (
        <ChatAnalysis
          run={analysis}
          busy={busy}
          editingDocumentId={editingDocumentId}
          onRetry={onRetryAnalysis}
          onOpen={onOpenDocument}
        />
      )}
      {(turns.length > 0 || waiting) && (
        <div className="transcript">
          {turns.map((turn, index) => (
            <div key={index} className="exchange">
              <p className="user-message">{turn.question}</p>
              <div className="response">
                <strong>{turn.generated === false ? 'Инспектор' : turn.document_evidence ? 'Инспектор · ФСТЭК' : 'Поиск по приказу'}</strong>
                {turn.attachment && (
                  <AnswerAttachment
                    filename={turn.attachment.filename}
                    format={turn.attachment.format}
                    disabled={busy}
                    onOpen={() => { if (turn.attachment) onOpenDocument(turn.attachment) }}
                  />
                )}
                {turn.modelError && <p>{turn.modelError}</p>}
                {turn.answer && <p className="chat-answer">{turn.answer}</p>}
                {turn.document_note && <p className="muted">{turn.document_note}</p>}
                {turn.citations.map((c, i) => (
                  <div className="citation" key={c.id}>
                    <a href={citationHref(c)} rel="noreferrer">{turn.document_evidence ? `[Н${i + 1}] ` : ''}{c.clause}</a>
                    <blockquote>{c.quote}</blockquote>
                    <small>{c.id} · Ред. {c.revision}</small>
                  </div>
                ))}
                {turn.document_evidence?.map((item, i) => (
                  <div className="citation" key={i}>
                    <span className="evidence-file">[Д{i + 1}] {item.filename}</span>
                    <blockquote>{item.excerpt}</blockquote>
                    <small>{locationLabel(item.location)}</small>
                  </div>
                ))}
              </div>
            </div>
          ))}
          {waiting && (
            <div className="exchange">
              <p className="user-message">{waiting}</p>
              <div className="response" role="status">Модель готовит ответ…</div>
            </div>
          )}
        </div>
      )}
    </div>
  )
}
