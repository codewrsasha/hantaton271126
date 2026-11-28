import { useEffect, useRef, useState, useSyncExternalStore } from 'react'
import { RequirementsOverlay } from '../features/requirements/Page'
import { AnswerAttachment, ChatAnalysis, documentCorrections, locationLabel } from '../features/analysis/ChatAnalysis'
import { historyKey, legacyDialog, lookup, readHistory } from '../features/chat/history'
import type { Exchange } from '../features/chat/history'
import { DraftingChat } from '../features/drafting/DraftingChat'
import type { DraftingThread, GeneratedDraft } from '../features/drafting/types'
import { uploadDocument } from '../features/documents/upload'
import { AttachmentEditor, type EditorSource } from '../features/documents/AttachmentEditor'
import { getApi, saveApi, useApi } from '../shared/api'
import type { AnalysisRun, ChatStatus, DocumentRecord, Requirement, RequirementRevision } from '../shared/contracts'

function subscribe(update: () => void) {
  window.addEventListener('hashchange', update)
  return () => window.removeEventListener('hashchange', update)
}
const getHash = () => window.location.hash.slice(1)
const workspaceKey = 'fstec.workspace.v1'
const uuidPattern = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i

function readSavedWorkspace(threads: ReturnType<typeof readHistory>): { selected: string; editingFile: EditorSource | null } {
  try {
    const raw = JSON.parse(localStorage.getItem(workspaceKey) ?? 'null') as {
      selected?: unknown
      editingDoc?: { filename?: unknown; documentId?: unknown; dialogId?: unknown } | null
      editingDraft?: unknown
    } | null
    const id = raw?.selected
    if (typeof id !== 'string' || !uuidPattern.test(id)) return { selected: crypto.randomUUID(), editingFile: null }
    const thread = threads.find(t => t.id === id)
    if (!thread && id !== legacyDialog) return { selected: crypto.randomUUID(), editingFile: null }
    const doc = raw?.editingDoc
    if (doc && typeof doc.filename === 'string' && doc.filename
      && typeof doc.documentId === 'string' && uuidPattern.test(doc.documentId)
      && doc.dialogId === id) {
      return { selected: id, editingFile: { filename: doc.filename, documentId: doc.documentId, dialogId: id } }
    }
    if (raw?.editingDraft === true && thread?.drafting?.document) {
      return { selected: id, editingFile: thread.drafting.document }
    }
    return { selected: id, editingFile: null }
  } catch {
    return { selected: crypto.randomUUID(), editingFile: null }
  }
}

function citationHref(citation: Exchange['citations'][number]) {
  if (citation.source_url && /^https:\/\/publication\.pravo\.gov\.ru\/document\/\d+$/.test(citation.source_url)) {
    return citation.source_url
  }
  return '#requirements?' + new URLSearchParams({ requirement: citation.id, revision: citation.revision, clause: citation.clause })
}

export default function App() {
  const hash = useSyncExternalStore(subscribe, getHash)
  const [route, query] = hash.split('?')
  const [threads, setThreads] = useState(readHistory)
  const initialWorkspace = useRef<{ selected: string; editingFile: EditorSource | null } | null>(null)
  initialWorkspace.current ??= readSavedWorkspace(threads)
  const [selected, setSelected] = useState<string>(initialWorkspace.current.selected)
  const activeDialog = useRef(selected)
  const [draft, setDraft] = useState('')
  const [pending, setPending] = useState<{ id: string; question: string } | null>(null)
  const generating = useRef(false)
  const [statusRefresh, setStatusRefresh] = useState(0)
  const [refresh, setRefresh] = useState(0)
  const [archiveRefresh, setArchiveRefresh] = useState(0)
  const [uploadMessage, setUploadMessage] = useState('')
  const [staged, setStaged] = useState<File[]>([])
  const [editingFile, setEditingFile] = useState<EditorSource | null>(initialWorkspace.current.editingFile)
  const draftRequest = useRef<string | null>(null)
  const [draftJob, setDraftJob] = useState<string | null>(null)
  const [draftError, setDraftError] = useState<{ id: string; message: string }>()
  const [editorRun, setEditorRun] = useState<AnalysisRun>()
  const [job, setJob] = useState<{ id: string; stage: 'upload' | 'analysis' } | null>(null)
  const checking = useRef<string | null>(null)
  const [analysisRefresh, setAnalysisRefresh] = useState(0)
  const [historyError, setHistoryError] = useState('')
  const [deleting, setDeleting] = useState<string | null>(null)
  const fileInput = useRef<HTMLInputElement>(null)
  const [historyOpen, setHistoryOpen] = useState(false)
  const [storageError, setStorageError] = useState(false)
  const input = useRef<HTMLTextAreaElement>(null)
  const stream = useRef<HTMLDivElement>(null)
  const catalogTrigger = useRef<HTMLButtonElement>(null)
  const [catalogOpen, setCatalogOpen] = useState(false)
  const model = useApi<ChatStatus>('/chat/status', statusRefresh)
  const entries = useApi<Requirement[]>('/requirements')
  const documents = useApi<DocumentRecord[]>('/documents', refresh, selected)
  const analyses = useApi<AnalysisRun[]>('/analyses?limit=1', analysisRefresh, selected)
  const archived = useApi<DocumentRecord[]>('/documents', archiveRefresh, legacyDialog)
  const metadata = useApi<RequirementRevision>('/requirements/active')
  const thread = threads.find(t => t.id === selected)
  const drafting = thread?.drafting
  const turns = thread?.turns ?? []
  const history = archived.state === 'ready' && archived.data.length && !threads.some(t => t.id === legacyDialog)
    ? [...threads, { id: legacyDialog, turns: [], firstFilename: archived.data[0].filename }]
    : threads
  const legacyCatalog = route === 'requirements'
  const hasFiles = documents.state === 'ready' && documents.data.length > 0
  const analysis = analyses.state === 'ready' ? analyses.data[0] : undefined
  const currentJob = job?.id === selected ? job : null
  const serverAnalyzing = analysis?.state === 'queued' || analysis?.state === 'running'
  const canChat = !currentJob && !serverAnalyzing
  const canSend = canChat && !pending && !job && !editingFile && deleting !== selected
  const canCheck = !pending && !job && !serverAnalyzing && deleting !== selected
  const waiting = pending?.id === selected ? pending.question : null
  const emptyChat = !turns.length && !waiting && !analysis && !currentJob && !serverAnalyzing

  useEffect(() => {
    if (stream.current) stream.current.scrollTop = stream.current.scrollHeight
  }, [thread, waiting])
  useEffect(() => {
    try { localStorage.setItem(historyKey, JSON.stringify(threads)); setStorageError(false) }
    catch { setStorageError(true) }
  }, [threads])
  useEffect(() => {
    try {
      const state = {
        selected,
        editingDoc: editingFile && 'documentId' in editingFile
          ? { filename: editingFile.filename, documentId: editingFile.documentId, dialogId: editingFile.dialogId }
          : null,
        editingDraft: Boolean(editingFile && 'blocks' in editingFile),
      }
      localStorage.setItem(workspaceKey, JSON.stringify(state))
    } catch { /* ignore storage quota errors */ }
  }, [selected, editingFile])
  useEffect(() => { setHistoryOpen(false) }, [hash])
  useEffect(() => {
    if (!serverAnalyzing || currentJob) return
    const controller = new AbortController()
    let timer: ReturnType<typeof setTimeout>
    async function poll() {
      const result = await getApi<AnalysisRun[]>('/analyses?limit=1', controller.signal, selected).catch(() => null)
      if (controller.signal.aborted) return
      const state = result?.[0]?.state
      if (result && state !== 'queued' && state !== 'running') {
        setAnalysisRefresh(value => value + 1)
      } else {
        timer = setTimeout(poll, 2500)
      }
    }
    timer = setTimeout(poll, 2500)
    return () => { controller.abort(); clearTimeout(timer) }
  }, [serverAnalyzing, currentJob, selected])

  function openChat(id: string = crypto.randomUUID()) {
    activeDialog.current = id
    setSelected(id)
    setDraft('')
    setUploadMessage('')
    setStaged([])
    setEditingFile(null)
    setEditorRun(undefined)
    setHistoryOpen(false)
    window.location.hash = 'chat'
    requestAnimationFrame(() => input.current?.focus())
  }

  function startDrafting() {
    const id = crypto.randomUUID()
    openChat(id)
    setThreads(previous => [{ id, turns: [], drafting: { answers: [] } }, ...previous])
  }

  function updateDrafting(id: string, update: (current: DraftingThread) => DraftingThread) {
    setThreads(previous => previous.map(item => item.id === id && item.drafting
      ? { ...item, drafting: update(item.drafting) }
      : item))
  }

  async function generateDraft(data: DraftingThread) {
    if (!data.kind || deleting === selected) return
    const id = selected
    if (draftRequest.current) {
      if (draftRequest.current !== id) setDraftError({ id, message: 'Дождитесь готовности черновика в другом чате.' })
      return
    }
    draftRequest.current = id
    setDraftJob(id)
    setDraftError(undefined)
    try {
      const result = await saveApi<GeneratedDraft>('/drafting/generate', 'POST', { kind: data.kind, answers: data.answers }, id)
      updateDrafting(id, current => ({ ...current, document: result }))
      if (activeDialog.current === id) setEditingFile(result)
    } catch (problem) {
      setDraftError({ id, message: problem instanceof Error ? problem.message : 'Не удалось сформировать черновик.' })
    } finally {
      draftRequest.current = null
      setDraftJob(null)
    }
  }

  async function deleteChat(id: string, title: string) {
    if (deleting) return
    if (pending?.id === id || checking.current === id || draftRequest.current === id || (id === selected && serverAnalyzing)) {
      setHistoryError('Дождитесь завершения работы ассистента перед удалением.')
      return
    }
    if (!window.confirm(`Удалить «${title}»? Диалог, его файлы, проверки и отчёты будут удалены из приложения.`)) return
    setHistoryError('')
    setDeleting(id)
    try {
      await saveApi<void>(`/chat/dialogs/${id}`, 'DELETE')
      setThreads(previous => previous.filter(thread => thread.id !== id))
      if (id === legacyDialog) setArchiveRefresh(value => value + 1)
      if (activeDialog.current === id) {
        openChat()
      } else {
        requestAnimationFrame(() => document.querySelector<HTMLButtonElement>('.new-chat')?.focus())
      }
    } catch (error) {
      setHistoryError(error instanceof Error ? error.message : 'Не удалось удалить диалог.')
    } finally {
      setDeleting(null)
    }
  }

  async function send(raw: string, attachment?: Exchange['attachment']) {
    const question = raw.trim()
    if (!canSend || generating.current || checking.current) return
    if (!attachment && staged.length) {
      await submitForAnalysis(staged, [], question)
      return
    }
    if (!question) return
    const id = selected
    const history = turns.slice(-3).map(turn => ({ question: turn.question.slice(0, 250), answer: turn.answer.slice(0, 400) }))
    generating.current = true
    setPending({ id, question })
    setDraft('')
    input.current?.focus()
    let turn: Exchange
    try {
      turn = await saveApi<Exchange>('/chat/messages', 'POST', { question, history, document_id: attachment?.id }, id)
    } catch (error) {
      turn = !staged.length && entries.state === 'ready' ? lookup(question, entries.data) : { question, answer: '', citations: [] }
      turn.modelError = error instanceof Error ? error.message : 'Не удалось получить ответ модели.'
    } finally {
      generating.current = false
      setPending(null)
      setStatusRefresh(value => value + 1)
    }
    if (attachment) turn.attachment = attachment
    setThreads(previous => {
      const current = previous.find(t => t.id === id)
      return [{ ...current, id, turns: [...(current?.turns ?? []), turn] }, ...previous.filter(t => t.id !== id)]
    })
  }
  function closeCatalog() {
    if (legacyCatalog) window.location.hash = 'chat'
    setCatalogOpen(false)
    requestAnimationFrame(() => catalogTrigger.current?.focus())
  }

  async function submitForAnalysis(files: File[], existingIds: string[] = [], question = '') {
    const dialogId = selected
    if (!canCheck || checking.current || generating.current || (!files.length && !existingIds.length)) return
    checking.current = dialogId
    setJob({ id: dialogId, stage: files.length ? 'upload' : 'analysis' })
    const errors: string[] = []
    const ids = [...existingIds]
    let attachment: Exchange['attachment']
    let run: AnalysisRun | undefined
    setUploadMessage('')
    try {
      for (const file of files) {
        try {
          const uploaded = await uploadDocument(file, dialogId)
          ids.push(uploaded.id)
          attachment ??= { id: uploaded.id, filename: uploaded.filename, format: uploaded.format }
          setThreads(previous => previous.some(t => t.id === dialogId)
            ? previous
            : [{ id: dialogId, turns: [], firstFilename: uploaded.filename }, ...previous])
        } catch (error) {
          errors.push(file.name + ': ' + (error instanceof Error ? error.message : 'Ошибка загрузки.'))
        }
      }
      if (activeDialog.current === dialogId && files.length && ids.length) {
        setStaged([])
        setRefresh(value => value + 1)
      }
      if (ids.length) {
        setJob({ id: dialogId, stage: 'analysis' })
        run = await saveApi<AnalysisRun>('/analyses', 'POST', { document_ids: ids, use_model: true }, dialogId)
      }
    } catch (error) {
      errors.push(error instanceof Error ? error.message : 'Не удалось запустить проверку.')
    } finally {
      checking.current = null
      setJob(null)
      if (activeDialog.current === dialogId) {
        setAnalysisRefresh(value => value + 1)
        setUploadMessage(errors.join(' '))
      }
    }
    if (question && attachment && activeDialog.current === dialogId) await send(question, attachment)
    if (activeDialog.current === dialogId) {
      const document = run?.documents.find(item => documentCorrections(run, item.id).length) ?? run?.documents[0] ?? attachment
      if (document) {
        setEditorRun(run)
        setEditingFile(current => current ?? { filename: document.filename, documentId: document.id, dialogId })
      }
    }
  }

  function openDocument(item: { id: string; filename: string }) {
    if (editingFile || staged.length) return
    setEditorRun(analysis)
    setEditingFile({ filename: item.filename, documentId: item.id, dialogId: selected })
  }

  return <div className={'studio' + (editingFile ? ' editor-open' : '')}>
    <header className="studio-bar">
      <a className="wordmark" href="#chat" aria-label="Инспектор ФСТЭК, к чату"><span className="brand-tile" aria-hidden="true">И</span>Инспектор<span className="brand-spec">ФСТЭК</span></a>
      <div className="mobile-controls"><button className="quiet-button" onClick={() => setHistoryOpen(!historyOpen)} aria-expanded={historyOpen}>История</button></div>
    </header>

    <aside className={'history-rail' + (historyOpen ? ' expanded' : '')} aria-label="История чатов">
      <button className="new-chat" onClick={() => openChat()}><span aria-hidden="true">＋</span> Новый чат</button>
      <h2 className="panel-label">История чатов</h2>
      {historyError && <p className="rail-empty" role="alert">{historyError}</p>}
      <div className="history-scroll">{history.length ? history.map(t => {
        const title = t.id === legacyDialog ? 'Ранее загруженные файлы' : t.drafting
          ? t.drafting.label ?? 'Формирование документа' : t.turns[0]?.question ?? t.firstFilename ?? 'Диалог'
        return <div className="history-row" key={t.id}>
          <button aria-current={t.id === selected ? 'true' : undefined} disabled={deleting === t.id}
            className="thread-link" title={title} onClick={() => openChat(t.id)}>{title}</button>
          <button type="button" className="thread-delete" title="Удалить диалог" aria-label={`Удалить диалог «${title}»`}
            disabled={deleting !== null} onClick={() => void deleteChat(t.id, title)}>×</button>
        </div>
      })
        : <p className="rail-empty">Здесь появятся ваши диалоги.</p>}</div>
      <button ref={catalogTrigger} type="button" className="source-card" aria-haspopup="dialog" onClick={() => { setHistoryOpen(false); setCatalogOpen(true) }}>
        <span className="book-cover" aria-hidden="true">117</span><span><small>Нормативная база</small><strong>Приказ ФСТЭК № 117</strong>
        <small>{metadata.state === 'ready' ? 'Пунктов: ' + metadata.data.requirement_count : 'Каталог требований'} · Для чтения</small></span></button>
    </aside>

    <main className="conversation" aria-label={drafting ? 'Чат для формирования документа' : 'Чат по приказу'}>
      <div className="conversation-bar"><span>{drafting ? 'Формирование документа' : 'ИИ Ассистент'}</span></div>
      {drafting ? <DraftingChat key={selected} draft={drafting} busy={draftJob === selected}
        error={draftError?.id === selected ? draftError.message : ''} editorOpen={!!editingFile}
        onChange={next => {
          setDraftError(previous => previous?.id === selected ? undefined : previous)
          updateDrafting(selected, () => next)
        }}
        onGenerate={data => void generateDraft(data)}
        onOpen={() => { if (drafting.document) setEditingFile(drafting.document) }} />
      : <>
      <input ref={fileInput} hidden type="file" accept=".pdf,.docx" onChange={e => {
        const files = Array.from(e.target.files ?? [])
        setUploadMessage('')
        setStaged(files.slice(0, 1))
        e.target.value = ''
      }} />
      <div ref={stream} className={'message-stream' + (emptyChat ? ' is-empty' : '')} aria-live="polite">
        {emptyChat && <div className={'welcome' + (!hasFiles && !staged.length ? ' welcome-modes' : '')}>
          <section aria-labelledby="check-title">
            <h1 id="check-title">Проверка документа</h1>
            <p>Прикрепите PDF или DOCX для предварительной проверки по приказу ФСТЭК № 117.</p>
            <div className="suggestions">
              <button type="button" disabled={!canCheck} onClick={() => fileInput.current?.click()}>Прикрепить файл</button>
              {hasFiles && !staged.length && <button type="button" disabled={!canCheck}
                onClick={() => documents.state === 'ready' && void submitForAnalysis([], documents.data.slice(0, 16).map(doc => doc.id))}>Проверить загруженные файлы</button>}
              {['Пункт 1', 'Управление доступом', 'Классы защищённости'].map(item =>
                <button type="button" key={item} disabled={!canSend} onClick={() => void send(item)}>{item}</button>)}
            </div>
          </section>
          {!hasFiles && !staged.length && <section aria-labelledby="draft-title">
            <h2 id="draft-title">Формирование документа</h2>
            <p>Выберите вид документа и ответьте на вопросы. Готовый черновик можно отредактировать и сохранить.</p>
            <div className="suggestions">
              <button type="button" onClick={startDrafting}>Начать формирование</button>
            </div>
          </section>}
        </div>}
        {(currentJob || serverAnalyzing) && <div className="transcript"><p className="analysis-progress" role="status">
          {currentJob?.stage === 'upload' ? 'Загрузка и извлечение текста…' : 'Модель разбирает найденные фрагменты. Это может занять несколько минут.'}
        </p></div>}
        {analysis && !currentJob && !serverAnalyzing && <ChatAnalysis run={analysis} busy={!canCheck || !!editingFile || !!staged.length}
          editingDocumentId={editingFile && 'documentId' in editingFile ? editingFile.documentId : undefined}
          onRetry={ids => void submitForAnalysis([], ids)}
          onOpen={openDocument} />}
        {(turns.length > 0 || waiting) && <div className="transcript">{turns.map((turn, index) => <div key={index} className="exchange">
          <p className="user-message">{turn.question}</p>
          <div className="response"><strong>{turn.generated === false ? 'Инспектор' : turn.document_evidence ? 'Инспектор · ФСТЭК' : 'Поиск по приказу'}</strong>
            {turn.attachment && <AnswerAttachment filename={turn.attachment.filename} format={turn.attachment.format}
              disabled={!!editingFile || !!staged.length || !!currentJob || serverAnalyzing}
              onOpen={() => { if (turn.attachment) openDocument(turn.attachment) }} />}
            {turn.modelError && <p>{turn.modelError}</p>}
            {turn.answer && <p className="chat-answer">{turn.answer}</p>}
            {turn.document_note && <p className="muted">{turn.document_note}</p>}
            {turn.citations.map((c, i) => <div className="citation" key={c.id}><a href={citationHref(c)} rel="noreferrer">{turn.document_evidence ? `[Н${i + 1}] ` : ''}{c.clause}</a>
              <blockquote>{c.quote}</blockquote><small>{c.id} · Ред. {c.revision}</small></div>)}
            {turn.document_evidence?.map((item, i) => {
              return <div className="citation" key={i}>
                <span className="evidence-file">[Д{i + 1}] {item.filename}</span>
                <blockquote>{item.excerpt}</blockquote><small>{locationLabel(item.location)}</small>
              </div>
            })}</div>
        </div>)}{waiting && <div className="exchange"><p className="user-message">{waiting}</p>
          <div className="response" role="status">Модель готовит ответ…</div></div>}</div>}
      </div>
      <div className="composer-area">
      {canChat && <form className="composer" onSubmit={e => { e.preventDefault(); void send(draft) }}>
        {staged.map((file, index) => <div className="attachment-card" key={index}>
          <button type="button" className="attachment-open" disabled={!canCheck || !!editingFile}
            onClick={() => setEditingFile({ file })} aria-label={'Редактировать ' + file.name}>
            <span className="attachment-icon" aria-hidden="true">{file.name.split('.').pop()?.toUpperCase()}</span>
            <span className="attachment-name" title={file.name}>{file.name}<small>Редактировать документ</small></span>
          </button>
          <button type="button" className="attachment-remove" aria-label={'Убрать ' + file.name}
            disabled={!!editingFile} onClick={() => setStaged([])}>×</button>
        </div>)}
        <textarea ref={input} rows={2} maxLength={1500} value={draft} aria-label="Сообщение"
          placeholder="Спросите о приказе или приложенном файле…"
          onChange={e => setDraft(e.target.value)} onKeyDown={e => { if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
            e.preventDefault(); send(draft)
          } }}/>
        <div className="compose-actions"><div>
          <button type="button" className="attach-file" disabled={!canCheck || !!editingFile} onClick={() => fileInput.current?.click()}>Прикрепить файл</button><span> PDF / DOCX</span></div>
          <button type="submit" aria-label={staged.length ? 'Проверить документ' : 'Отправить сообщение'}
            title={staged.length ? 'Проверить документ' : 'Отправить сообщение'} disabled={(!draft.trim() && !staged.length) || !canSend}>↑</button></div>
      </form>}{(uploadMessage || storageError || documents.state === 'error' || analyses.state === 'error' || model.state === 'ready' && model.data.state === 'unavailable') && <p className="compose-note" role="status">{uploadMessage || (storageError ? 'Историю не удалось сохранить в браузере.' : documents.state === 'error' ? 'Не удалось загрузить список файлов диалога.' : analyses.state === 'error' ? 'Не удалось загрузить результаты проверки.' : 'Локальная модель недоступна.')}</p>}</div>
      </>}
      {drafting && storageError && <p className="compose-note" role="status">Историю не удалось сохранить в браузере.</p>}
    </main>

    {editingFile && <AttachmentEditor source={editingFile}
      corrections={'documentId' in editingFile ? documentCorrections(editorRun ?? analysis, editingFile.documentId) : []}
      onClose={() => setEditingFile(null)} onSave={(file, blocks) => {
        if (activeDialog.current !== selected) return
        if ('blocks' in editingFile) {
          updateDrafting(selected, current => ({ ...current, document: { ...current.document, filename: file.name, blocks } }))
          return
        }
        setStaged([file])
        setUploadMessage('Исправленный файл прикреплён. Его можно отправить на повторную проверку.')
      }} />}
    {(catalogOpen || legacyCatalog) && <RequirementsOverlay key={hash} query={legacyCatalog ? query : undefined} close={closeCatalog}/>}
  </div>
}
