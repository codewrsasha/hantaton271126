import { useEffect, useRef, useState } from 'react'
import { useApi } from '../../shared/api'
import { answerLimit, unknownAnswer, type DocumentType, type DraftingThread } from './types'

export function DraftingChat({ draft, busy, error, editorOpen, onChange, onGenerate, onOpen }: {
  draft: DraftingThread
  busy: boolean
  error: string
  editorOpen: boolean
  onChange: (draft: DraftingThread) => void
  onGenerate: (draft: DraftingThread) => void
  onOpen: () => void
}) {
  const [refresh, setRefresh] = useState(0)
  const catalog = useApi<DocumentType[]>('/drafting/types', refresh)
  const option = catalog.state === 'ready' ? catalog.data.find(item => item.id === draft.kind) : undefined
  const index = draft.answers.length
  const question = option?.questions[index]
  const [answer, setAnswer] = useState('')
  const input = useRef<HTMLTextAreaElement>(null)
  const stream = useRef<HTMLDivElement>(null)

  useEffect(() => {
    const messages = stream.current
    if (messages) messages.scrollTop = messages.scrollHeight
    if (question && !busy) input.current?.focus()
  }, [question, index, busy, draft.document, error])

  function submit(value: string) {
    if (!option || !question || busy || !value.trim()) return
    const next = { ...draft, answers: [...draft.answers, value.trim()] }
    onChange(next)
    setAnswer('')
    if (next.answers.length === option.questions.length) onGenerate(next)
  }

  function goBack() {
    const previous = draft.answers[index - 1]
    setAnswer(previous === unknownAnswer ? '' : previous)
    onChange({ ...draft, answers: draft.answers.slice(0, -1) })
  }

  return <>
    <div ref={stream} className="message-stream" aria-live="polite">
      <div className="transcript drafting-transcript">
        <div className="response">
          <strong>Инспектор</strong>
          <p>Какой документ нужно подготовить?</p>
        </div>
        {catalog.state === 'loading' && !draft.document && <p role="status">Загружаем виды документов…</p>}
        {catalog.state === 'error' && !draft.document && <div className="response">
          <p role="alert">Не удалось загрузить виды документов.</p>
          <button type="button" className="quiet-button" onClick={() => setRefresh(value => value + 1)}>Повторить</button>
        </div>}
        {catalog.state === 'ready' && !option && !draft.document && <div className="drafting-types" aria-label="Виды документов">
          {catalog.data.map(item => <button type="button" className="quiet-button" key={item.id} onClick={() => {
            setAnswer('')
            onChange({ kind: item.id, label: item.label, answers: [] })
          }}>{item.label}</button>)}
        </div>}
        {draft.label && <p className="user-message">{draft.label}</p>}
        {option && draft.answers.map((value, i) => <div className="exchange" key={i}>
          <div className="response"><strong>Инспектор</strong><p>{option.questions[i]}</p></div>
          <p className="user-message">{value === unknownAnswer ? 'Уточню позже' : value}</p>
        </div>)}
        {question && !draft.document && <div className="response">
          <strong>Инспектор · Вопрос {index + 1} из {option?.questions.length}</strong>
          <p id="drafting-question">{question}</p>
        </div>}
        {busy && <p className="analysis-progress" role="status">Модель формирует черновик…</p>}
        {error && !busy && <p role="alert">{error}</p>}
        {!busy && !draft.document && option && !question && <div className="drafting-actions">
          <button type="button" className="check-submit" onClick={() => onGenerate(draft)}>Сформировать черновик</button>
          <button type="button" className="quiet-button" onClick={goBack}>Изменить последний ответ</button>
        </div>}
        {draft.document && <div className="response drafting-result">
          <strong>Инспектор</strong>
          <p>Черновик готов. В редакторе его можно изменить и сохранить в DOCX.</p>
          {draft.document.used_source_answers && <p>В некоторых разделах использованы исходные ответы без переработки.</p>}
          <div className="drafting-actions">
            <button type="button" className="quiet-button" disabled={editorOpen || busy} onClick={onOpen}>Открыть редактор</button>
            {option && <button type="button" className="quiet-button" disabled={editorOpen || busy} onClick={() => {
              if (window.confirm('Сформировать черновик заново по сохранённым ответам? При успешной генерации текущая версия будет заменена.')) {
                onGenerate(draft)
              }
            }}>Сформировать заново</button>}
          </div>
        </div>}
      </div>
    </div>
    {question && !draft.document && <div className="composer-area">
      <form className="composer drafting-composer" onSubmit={event => { event.preventDefault(); submit(answer) }}>
        <textarea ref={input} value={answer} onChange={event => setAnswer(event.target.value)} rows={2}
          maxLength={answerLimit} aria-label="Ответ на вопрос" aria-describedby="drafting-question" placeholder="Введите ответ…"
          onKeyDown={event => {
            if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
              event.preventDefault()
              submit(answer)
            }
          }} />
        <div className="drafting-actions">
          <button type="submit" disabled={!answer.trim() || busy} className="check-submit">Ответить</button>
          <button type="button" disabled={busy} className="quiet-button" onClick={() => submit(unknownAnswer)}>Уточню позже</button>
          {index > 0 && <button type="button" disabled={busy} className="quiet-button" onClick={goBack}>Назад</button>}
          {index === 0 && <button type="button" className="quiet-button" onClick={() => {
            setAnswer('')
            onChange({ answers: [] })
          }}>Выбрать другой вид</button>}
        </div>
      </form>
    </div>}
  </>
}
