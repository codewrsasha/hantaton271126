import { useEffect, useState } from 'react'
import type { AnalysisRun, Location } from '../../shared/contracts'
import type { DocumentCorrection } from '../documents/AttachmentEditor'
import { CoverageMapOverlay, CoverageSummaryStrip, type CoverageBucket } from './CoverageMap'

export function locationLabel(location: Location) {
  if (location.kind === 'pdf_page') return 'Страница ' + location.page
  if (location.kind === 'docx_section') return 'Раздел ' + location.section
  return 'Точное место неизвестно'
}

export function documentCorrections(run: AnalysisRun | undefined, id: string): DocumentCorrection[] {
  const seen: string[] = []
  return run?.results.flatMap(result => {
    const edit = result.suggested_edit
    if (!edit) return []
    const evidence = result.evidence[edit.evidence_index]
    if (evidence?.document_id !== id) return []
    const target = edit.target ?? evidence.excerpt
    const norm = target.trim().replace(/\s+/g, ' ').toLocaleLowerCase('ru')
    if (seen.some(item => item === norm || item.includes(norm) || norm.includes(item))) return []
    seen.push(norm)
    return [{
      id: result.requirement_id, clause: result.source_reference.clause,
      target,
      replacement: edit.replacement,
      confirmExcerpt: !edit.target,
    }]
  }) ?? []
}

export function AnswerAttachment({ filename, format, onOpen, disabled }: {
  filename: string; format: string; onOpen: () => void; disabled: boolean
}) {
  return <div className="attachment-card">
    <button className="attachment-open" type="button" disabled={disabled} onClick={onOpen}>
      <span className="attachment-icon" aria-hidden="true">{format.toUpperCase()}</span>
      <span className="attachment-name" title={filename}>{filename}<small>Открыть документ</small></span>
    </button>
  </div>
}

export function ChatAnalysis({ run, onRetry, onOpen, busy, editingDocumentId }: {
  run: AnalysisRun
  onRetry: (ids: string[]) => void
  onOpen: (document: { id: string; filename: string }) => void
  busy: boolean
  editingDocumentId?: string
}) {
  const [coverageOpen, setCoverageOpen] = useState<{ open: boolean; filter: CoverageBucket | null }>({ open: false, filter: null })
  useEffect(() => {
    setCoverageOpen({ open: false, filter: null })
  }, [run.id])
  const suggestions = run.results.filter(result => result.suggested_edit)
  const conflicts = suggestions.filter(result => result.suggested_edit?.kind === 'possible_conflict').length
  const insufficient = run.results.filter(result => result.status === 'недостаточно данных').length
  const retry = run.state === 'failed' || run.model_review === 'unavailable' || run.model_review === 'not_requested'
  return <section className="chat-analysis" aria-label="Результаты проверки">
    <header>
      <h2>Предварительная проверка</h2>
      <p>Приказ № 117 · редакция {run.revision}</p>
    </header>
    <div className="analysis-attachments">
      {run.documents.map(document => <AnswerAttachment key={document.id} filename={document.filename}
        format={document.format} disabled={busy && editingDocumentId !== document.id} onOpen={() => onOpen(document)} />)}
    </div>
    {run.state === 'completed' && run.results.length > 0 && (
      <CoverageSummaryStrip run={run} onOpen={filter => setCoverageOpen({ open: true, filter: filter ?? null })} />
    )}
    {run.error && <p role="alert">{run.error}</p>}
    {run.model_review_error && <p role="alert">{run.model_review_error}</p>}
    {run.state === 'completed' && <>
      <p>Сопоставлено пунктов: {run.results.length}. Разобрано моделью: {run.model_reviewed_count ?? 0}. Недостаточно данных: {insufficient}.</p>
      {run.model_review === 'completed' && suggestions.length > 0 && <p className="muted">Найдено замечаний: {suggestions.length} по {run.model_reviewed_count ?? 0} проверенным фрагментам.</p>}
      {run.model_review === 'completed' && (suggestions.length
        ? <h3>Возможные противоречия: {conflicts}. Требуют уточнения: {suggestions.length - conflicts}.</h3>
        : <p>Модель не предложила правок по рассмотренным фрагментам.</p>)}
      {run.model_review === 'no_candidates' && <p>Текстовых фрагментов для проверки моделью недостаточно.</p>}
    </>}
    {run.documents.some(document => document.issue) && <ul>{run.documents.map(document => document.issue &&
      <li key={document.id}>{document.filename} · {document.issue.message}</li>)}</ul>}
    {suggestions.map(result => {
      const edit = result.suggested_edit!
      const item = result.evidence[edit.evidence_index]
      const source = result.source_reference
      const href = '#requirements?' + new URLSearchParams({ requirement: result.requirement_id, revision: source.revision, clause: source.clause })
      return <article className="analysis-finding" key={result.requirement_id}>
        <header><span>{edit.kind === 'possible_conflict' ? 'Возможное противоречие' : 'Требуется уточнение'}</span>
          <a href={href}>{source.clause}</a>
        </header>
        <p>{edit.reason}</p>
        <h4>Проблемный фрагмент</h4>
        <blockquote>{edit.target ?? item.excerpt}</blockquote>
        <small>{item.filename} · {locationLabel(item.location)}</small>
        {edit.guidance ? <>
          <h4>Комментарий для специалиста</h4>
          <p className="chat-answer">{edit.guidance}</p>
        </> : <>
          <h4>Варианты исправления</h4>
          {[edit.replacement, ...(edit.alternative && edit.alternative !== edit.replacement ? [edit.alternative] : [])].map(replacement =>
            <p key={replacement} className="chat-answer">{replacement}</p>)}
        </>}
      </article>
    })}
    {retry && <button className="quiet-button" type="button" disabled={busy} onClick={() => onRetry(run.document_ids)}>Повторить проверку моделью</button>}
    {coverageOpen.open && (
      <CoverageMapOverlay
        run={run}
        initialFilter={coverageOpen.filter}
        onClose={() => setCoverageOpen({ open: false, filter: null })}
      />
    )}
  </section>
}
