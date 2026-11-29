import { useEffect, useRef, useState } from 'react'
import { printDraft, type DraftBlock } from './printDraft'
import { buildPdf } from './pdfDraft'
import { saveApi } from '../../shared/api'

type Block = DraftBlock
const docxType = 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'
export type DocumentCorrection = { id: string; clause: string; target: string; replacement: string; confirmExcerpt: boolean }

export type EditorSource = { file: File }
  | { filename: string; documentId: string; dialogId: string }
  | { filename: string; blocks: Block[] }

interface EditorPreview {
  format: 'pdf' | 'docx'
  blocks: Block[] | null
  paragraphs: string[]
  warning: string | null
}

const blockSelector = 'p, div, h1, h2, h3, h4, h5, h6, li'

function documentText(root: HTMLElement) {
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT | NodeFilter.SHOW_ELEMENT)
  const parts: { node: Node; start: number; end: number; block: Element }[] = []
  let text = ''
  let previousBlock: Element | undefined
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    if (node instanceof HTMLBRElement) text += '\n'
    if (node.nodeType !== Node.TEXT_NODE || !node.textContent) continue
    const block = node.parentElement?.closest(blockSelector) ?? root
    if (previousBlock && previousBlock !== block) text += '\n'
    const start = text.length
    text += node.textContent
    parts.push({ node, start, end: text.length, block })
    previousBlock = block
  }
  return { text, parts }
}

function quoteRanges({ text, parts }: ReturnType<typeof documentText>, quote: string) {
  const words = quote.trim().split(/\s+/u).filter(Boolean)
  if (!words.length) return []
  const escaped = words.map(word => word.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('\\s+')
  const pattern = new RegExp('(?=(' + escaped + '))', 'gu')
  return Array.from(text.matchAll(pattern)).flatMap(match => {
    const start = match.index
    const end = start + match[1].length
    const first = parts.find(part => part.end > start)
    const last = parts.find(part => part.end >= end)
    if (!first || !last) return []
    const range = document.createRange()
    range.setStart(first.node, start - first.start)
    range.setEnd(last.node, end - last.start)
    return [{ range, replaceable: first.block === last.block }]
  })
}

function blocksFrom(root: HTMLElement): Block[] {
  const blocks: Block[] = []
  const walk = (node: Node, block: Block, flags = { bold: false, italic: false, underline: false }) => {
    if (node.nodeType === Node.TEXT_NODE) {
      block.runs.push({ text: node.textContent ?? '', ...flags }); return
    }
    if (!(node instanceof HTMLElement)) return
    const tag = node.tagName
    if (tag === 'BR') { block.runs.push({ text: '\n', ...flags }); return }
    if (/^(DIV|P|H[1-6]|LI)$/.test(tag)) {
      block = { runs: [], heading: /^H/.test(tag), align: node.style.textAlign || 'left' }
      blocks.push(block)
      if (tag === 'LI') block.runs.push({ text: node.parentElement?.tagName === 'OL' ? `${Array.from(node.parentElement.children).indexOf(node) + 1}. ` : '• ', ...flags })
    }
    const next = { bold: flags.bold || ['B', 'STRONG'].includes(tag) || node.style.fontWeight === 'bold',
      italic: flags.italic || ['I', 'EM'].includes(tag) || node.style.fontStyle === 'italic',
      underline: flags.underline || tag === 'U' || node.style.textDecoration.includes('underline') }
    for (const child of node.childNodes) walk(child, block, next)
  }
  const initial: Block = { runs: [], heading: false, align: 'left' }
  blocks.push(initial)
  for (const node of root.childNodes) walk(node, initial)
  return blocks.filter(b => b.runs.length).map(b => ({ ...b, align: ['left', 'center', 'right'].includes(b.align) ? b.align : 'left' }))
}

export function AttachmentEditor({ source, corrections, onSave, onClose }: {
  source: EditorSource; corrections: DocumentCorrection[]; onSave: (file: File, blocks: Block[]) => void; onClose: () => void
}) {
  const editor = useRef<HTMLDivElement>(null)
  const scrolledToFinding = useRef(false)
  const filename = 'file' in source ? source.file.name : source.filename
  const [format, setFormat] = useState<'pdf' | 'docx'>(/\.pdf$/i.test(filename) ? 'pdf' : 'docx')
  const exportName = filename.replace(/\.[^.]+$/, '').slice(0, 230) + ('documentId' in source ? ' — исправлено' : '') + '.' + format
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [warning, setWarning] = useState('')
  const [dirty, setDirty] = useState(false)
  const [ready, setReady] = useState(false)
  const [revision, setRevision] = useState(0)
  const [replaceable, setReplaceable] = useState<Set<string>>(new Set())
  const [applied, setApplied] = useState<Set<string>>(new Set())
  const [pendingReplacement, setPendingReplacement] = useState<{ id: string; text: string }>()
  const [shareUrl, setShareUrl] = useState('')
  const [exportNote, setExportNote] = useState('')
  const [saved, setSaved] = useState<{ file: File; blocks: Block[] }>()
  const [emailOpen, setEmailOpen] = useState(false)
  useEffect(() => {
    const controller = new AbortController()
    async function load(): Promise<EditorPreview> {
      if ('blocks' in source) return { format: 'docx', blocks: source.blocks, paragraphs: [], warning: null }
      const options = { method: 'POST', signal: controller.signal, headers: { 'X-Inspector-Action': '1' } }
      let file: File
      if ('file' in source) file = source.file
      else {
        const response = await fetch('/api/v1/documents/editor/original/' + encodeURIComponent(source.documentId),
          { ...options, headers: { ...options.headers, 'X-Dialog-Id': source.dialogId } })
        if (!response.ok) throw new Error('Не удалось открыть исходный документ.')
        file = new File([await response.blob()], source.filename)
      }
      const form = new FormData()
      form.append('file', file)
      const response = await fetch('/api/v1/documents/editor/preview', { ...options, body: form })
      const data = await response.json()
      if (!response.ok) throw new Error(data.detail || 'Не удалось прочитать файл.')
      return data
    }
    load()
      .then(data => {
        if (controller.signal.aborted || !editor.current) return
        editor.current.replaceChildren()
        const blocks: Block[] = data.blocks?.length ? data.blocks : (data.paragraphs.length ? data.paragraphs : ['']).map(text => ({
          runs: [{ text, bold: false, italic: false, underline: false }], heading: false, align: 'left',
        }))
        for (const block of blocks) {
          const p = document.createElement(block.heading ? 'h2' : 'p')
          p.style.textAlign = ['left', 'center', 'right'].includes(block.align) ? block.align : 'left'
          for (const run of block.runs) {
            const span = document.createElement('span'); span.textContent = run.text
            if (run.bold) span.style.fontWeight = 'bold'
            if (run.italic) span.style.fontStyle = 'italic'
            if (run.underline) span.style.textDecoration = 'underline'
            p.append(span)
          }
          editor.current.append(p)
        }
        setWarning(data.warning || '')
        if (data.format === 'pdf' || data.format === 'docx') setFormat(data.format)
        setReady(true)
        setLoading(false)
      }).catch(problem => { if (!controller.signal.aborted) { setError(String(problem.message)); setLoading(false) } })
    return () => controller.abort()
  }, [source])

  useEffect(() => {
    const root = editor.current
    if (!ready || !root || !corrections.length) return
    const replaceableIds = new Set<string>()
    const highlighted: Range[] = []
    const text = documentText(root)
    for (const correction of corrections) {
      if (applied.has(correction.id)) continue
      const matches = quoteRanges(text, correction.target)
      if (matches.length === 1 && matches[0].replaceable) replaceableIds.add(correction.id)
      highlighted.push(...matches.map(match => match.range))
    }
    setReplaceable(replaceableIds)
    if (highlighted.length && !scrolledToFinding.current) {
      root.scrollTop += highlighted[0].getBoundingClientRect().top - root.getBoundingClientRect().top - 24
      scrolledToFinding.current = true
    }
    if (typeof Highlight === 'undefined' || !CSS.highlights) return
    CSS.highlights.set('inspector-findings', new Highlight(...highlighted))
    return () => { CSS.highlights.delete('inspector-findings') }
  }, [applied, corrections, ready, revision])

  function markChanged() {
    setDirty(true)
    setRevision(value => value + 1)
    setShareUrl('')
    setExportNote('')
    setSaved(undefined)
    setEmailOpen(false)
    setPendingReplacement(undefined)
  }

  function applyCorrection(correction: DocumentCorrection) {
    const root = editor.current
    if (!root) return
    const matches = quoteRanges(documentText(root), correction.target)
    const match = matches.length === 1 ? matches[0] : undefined
    const selection = window.getSelection()
    if (!match?.replaceable || !selection) {
      setError('Не удалось однозначно найти точную цитату в редакторе. Внесите правку вручную.')
      return
    }
    const original = match.range.toString()
    if (correction.confirmExcerpt &&
        (pendingReplacement?.id !== correction.id || pendingReplacement.text !== original)) {
      setPendingReplacement({ id: correction.id, text: original })
      return
    }
    root.focus()
    selection.removeAllRanges()
    selection.addRange(match.range)
    if (!document.execCommand('insertText', false, correction.replacement)) {
      setError('Не удалось заменить выделенный текст. Внесите правку вручную.')
      return
    }
    setError('')
    markChanged()
    setApplied(previous => new Set(previous).add(correction.id))
  }

  function applyAllCorrections() {
    const root = editor.current
    const selection = window.getSelection()
    if (!root || !selection) return
    const appliedIds: string[] = []
    let skipped = 0
    for (const correction of corrections) {
      if (applied.has(correction.id)) continue
      const matches = quoteRanges(documentText(root), correction.target)
      const match = matches.length === 1 ? matches[0] : undefined
      if (!match?.replaceable) {
        skipped += 1
        continue
      }
      root.focus()
      selection.removeAllRanges()
      selection.addRange(match.range)
      if (!document.execCommand('insertText', false, correction.replacement)) {
        skipped += 1
        continue
      }
      appliedIds.push(correction.id)
    }
    if (appliedIds.length > 0) {
      markChanged()
      setApplied(previous => new Set([...previous, ...appliedIds]))
      setError(skipped ? `Применено правок: ${appliedIds.length}. Не удалось автоматически применить: ${skipped} — внесите их вручную.` : '')
    } else {
      setError('Не удалось автоматически найти фрагменты для замены. Внесите правки вручную.')
    }
  }

  function close() { if (!dirty || window.confirm('Закрыть редактор без сохранения изменений?')) onClose() }
  function command(name: string, value?: string) {
    editor.current?.focus(); document.execCommand(name, false, value); markChanged()
    if (name === 'undo' || name === 'redo') setApplied(new Set())
  }
  function draftBlocks() {
    const blocks = editor.current ? blocksFrom(editor.current) : []
    if (!blocks.some(block => block.runs.some(run => run.text.trim()))) {
      throw new Error('Добавьте текст документа перед экспортом.')
    }
    return blocks
  }

  async function save() {
    setBusy(true)
    setError('')
    setExportNote('')
    try {
      const blocks = draftBlocks()
      let file: File
      if (format === 'pdf') {
        file = new File([await buildPdf(blocks)], exportName, { type: 'application/pdf' })
      } else {
        const response = await fetch('/api/v1/documents/editor/save', { method: 'POST',
          headers: { 'Content-Type': 'application/json', 'X-Inspector-Action': '1' }, body: JSON.stringify({ blocks }) })
        if (!response.ok) {
          const data = await response.json()
          throw new Error(data.detail || 'Не удалось сохранить документ.')
        }
        file = new File([await response.blob()], exportName, { type: docxType })
      }
      setSaved({ file, blocks })
      setDirty(false)
      onSave(file, blocks)
    } catch (problem) { setError(problem instanceof Error ? problem.message : 'Не удалось сохранить документ.') }
    finally { setBusy(false) }
  }

  async function shareSaved() {
    if (!saved) return
    setBusy(true)
    setError('')
    try {
      let path: string
      if (format === 'pdf') {
        const body = new FormData()
        body.append('file', saved.file)
        const response = await fetch('/api/v1/documents/editor/shares/pdf', {
          method: 'POST', headers: { 'X-Inspector-Action': '1' }, body,
        })
        const data = await response.json()
        if (!response.ok) throw new Error(data.detail || 'Не удалось создать ссылку.')
        path = data.path
      } else {
        ({ path } = await saveApi<{ path: string }>('/documents/editor/shares', 'POST', {
          blocks: saved.blocks, filename: saved.file.name,
        }))
      }
      setShareUrl(new URL(path, window.location.origin).href)
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : 'Не удалось создать ссылку.')
    } finally {
      setBusy(false)
    }
  }

  function print() {
    if (!saved) return
    setError('')
    try {
      printDraft(saved.blocks, saved.file.name.replace(/\.[^.]+$/, ''))
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : 'Не удалось подготовить документ к печати.')
    }
  }

  function downloadSaved() {
    if (!saved) return
    const url = URL.createObjectURL(saved.file)
    const link = document.createElement('a')
    link.href = url
    link.download = saved.file.name
    link.click()
    window.setTimeout(() => URL.revokeObjectURL(url), 1000)
  }

  async function sendViaSystem() {
    if (!saved) return
    try {
      await navigator.share({ files: [saved.file], title: saved.file.name })
    } catch (problem) {
      if (!(problem instanceof DOMException && problem.name === 'AbortError')) {
        setError('Системное меню не смогло передать файл. Скачайте его и приложите к письму.')
      }
    }
  }
  return <aside className="attachment-editor" aria-label={'blocks' in source ? 'Редактор черновика' : 'Редактор вложения'}>
    <header><h2 title={filename}>{filename}</h2><button type="button" disabled={busy} onClick={close} aria-label="Закрыть редактор">×</button></header>
    <p className="editor-note">{'blocks' in source ? 'Черновик для экспертной проверки.'
      : 'Редактор сохраняет текст и базовое форматирование. Исходная вёрстка, изображения и таблицы могут не сохраниться.'}</p>
    <div className="editor-toolbar" role="toolbar" aria-label="Форматирование текста">
      {([
        ['Начертание', [['Жирный', 'bold', 'Ж'], ['Курсив', 'italic', 'К'], ['Подчёркивание', 'underline', 'Ч']]],
        ['Списки', [['Маркированный список', 'insertUnorderedList', '• Список'], ['Нумерованный список', 'insertOrderedList', '1. Список']]],
        ['Выравнивание', [['По левому краю', 'justifyLeft', 'Слева'], ['По центру', 'justifyCenter', 'Центр'], ['По правому краю', 'justifyRight', 'Справа']]],
        ['История правок', [['Отменить', 'undo', '↶'], ['Повторить', 'redo', '↷']]],
        ['Вид блока', [['Заголовок', 'formatBlock', 'Заголовок', 'h2'], ['Абзац', 'formatBlock', 'Абзац', 'p']]],
      ] as const).map(([group, tools]) => <div className="editor-tool-group" key={group} role="group" aria-label={group}>
        {tools.map(([label, cmd, text, value]) =>
          <button key={label} type="button" data-command={cmd} title={label} aria-label={label}
            disabled={loading || busy} onMouseDown={event => event.preventDefault()}
            onClick={() => command(cmd, value)}>{text}</button>)}
      </div>)}
    </div>
    {loading && <p role="status">Чтение документа…</p>}
    {warning && <p className="editor-note">{warning}</p>}
    {error && <p role="alert">{error}</p>}
    <div ref={editor} className="editor-paper" contentEditable={ready && !busy} suppressContentEditableWarning role="textbox" aria-label="Текст документа" aria-multiline="true" onInput={event => {
      markChanged()
      const { inputType } = event.nativeEvent as InputEvent
      if (inputType === 'historyUndo' || inputType === 'historyRedo') setApplied(new Set())
    }}
      onPaste={e => { e.preventDefault(); document.execCommand('insertText', false, e.clipboardData.getData('text/plain')); markChanged() }} />
    {corrections.length > 0 && <section className="editor-corrections" aria-label="Предложенный текст по Приказу № 117">
      <div className="editor-corrections-head">
        <h3>Предложенный текст по Приказу № 117</h3>
        <button className="action action-primary" type="button"
          disabled={!ready || busy || replaceable.size === 0}
          onClick={applyAllCorrections}>
          Принять всё{replaceable.size > 0 ? ` (${replaceable.size})` : ''}
        </button>
      </div>
      {corrections.map(correction => <article key={correction.id}>
        <strong>{correction.clause}</strong>
        <blockquote>{correction.replacement}</blockquote>
        <button className="quiet-button" type="button"
          disabled={!ready || busy || applied.has(correction.id) || !replaceable.has(correction.id)}
          onClick={() => applyCorrection(correction)}>
          {pendingReplacement?.id === correction.id ? 'Подтвердить замену' : 'Заменить в документе'}
        </button>
        {pendingReplacement?.id === correction.id && <div>
          <p className="editor-note">Будет заменён весь исходный фрагмент:</p>
          <p>{pendingReplacement.text}</p>
          <button className="quiet-button" type="button" onClick={() => setPendingReplacement(undefined)}>Отмена</button>
        </div>}
        {applied.has(correction.id)
          ? <p role="status">Правка внесена в черновик.</p>
          : ready && !replaceable.has(correction.id) &&
            <p className="editor-note">Не удалось однозначно найти место замены. Внесите правку вручную.</p>}
      </article>)}
    </section>}
    <footer><button className="action action-primary" type="button" disabled={!ready || busy || !!saved} onClick={() => void save()}>
      Сохранить изменения
    </button><span role="status">{saved ? 'Изменения сохранены' : dirty ? 'Есть несохранённые изменения' : ''}</span></footer>
    {saved && <section className="editor-export" aria-label="Экспорт и отправка">
      <div className="editor-export-actions">
        <button className="quiet-button" type="button" onClick={downloadSaved}>Скачать {format.toUpperCase()}</button>
        <button className="quiet-button" type="button" onClick={print}>Распечатать</button>
        <button className="quiet-button" type="button" onClick={() => setEmailOpen(open => !open)}>Отправить по почте</button>
        <button className="quiet-button" type="button" disabled={busy} onClick={() => void shareSaved()}>Создать ссылку</button>
      </div>
      {emailOpen && <div className="editor-export-options">
        {navigator.canShare?.({ files: [saved.file] }) &&
          <button className="quiet-button" type="button" onClick={() => void sendViaSystem()}>Выбрать почтовое приложение с вложением</button>}
        <a className="text-action" href={'mailto:?subject=' + encodeURIComponent(saved.file.name)}>Открыть черновик письма</a>
        <p className="editor-note">Если открываете черновик письма, приложите скачанный файл вручную.</p>
      </div>}
      {shareUrl && <div className="editor-export-options">
        <input aria-label="Ссылка на файл" readOnly value={shareUrl} onFocus={event => event.currentTarget.select()} />
        <button className="quiet-button" type="button" onClick={async () => {
          try { await navigator.clipboard.writeText(shareUrl); setExportNote('Ссылка скопирована.') }
          catch { setExportNote('Выделите ссылку и скопируйте её вручную.') }
        }}>Скопировать</button>
        <a className="text-action" href={shareUrl}>Скачать по ссылке</a>
        <p className="editor-note">Ссылка доступна на этом компьютере в течение часа или до перезапуска сервера.</p>
      </div>}
      {exportNote && <p role="status" className="editor-note">{exportNote}</p>}
    </section>}
  </aside>
}
