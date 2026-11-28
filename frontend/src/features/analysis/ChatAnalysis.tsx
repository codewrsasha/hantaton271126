import type { AnalysisRun, Location } from '../../shared/contracts'

export function locationLabel(location: Location) {
  if (location.kind === 'pdf_page') return 'Страница ' + location.page
  if (location.kind === 'docx_section') return 'Раздел ' + location.section
  return 'Точное место неизвестно'
}

export function ChatAnalysis({ run, onRetry, busy }: {
  run: AnalysisRun
  onRetry: (ids: string[]) => void
  busy: boolean
}) {
  const suggestions = run.results.filter(result => result.suggested_edit)
  const conflicts = suggestions.filter(result => result.suggested_edit?.kind === 'possible_conflict').length
  const insufficient = run.results.filter(result => result.status === 'недостаточно данных').length
  const retry = run.state === 'failed' || run.model_review === 'unavailable' || run.model_review === 'not_requested'
  return <section className="chat-analysis" aria-label="Результаты проверки">
    <header>
      <h2>Предварительная проверка</h2>
      <p>{run.documents.map(document => document.filename).join(', ')} · приказ № 117 · редакция {run.revision}</p>
    </header>
    {run.error && <p role="alert">{run.error}</p>}
    {run.model_review_error && <p role="alert">{run.model_review_error}</p>}
    {run.state === 'completed' && <>
      <p>Сопоставлено пунктов: {run.results.length}. Разобрано моделью: {run.model_reviewed_count ?? 0}. Недостаточно данных: {insufficient}.</p>
      {run.model_review === 'completed' && <p className="muted">Показано до двух наиболее существенных замечаний.</p>}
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
        <blockquote>{item.excerpt}</blockquote>
        <small>{item.filename} · {locationLabel(item.location)}</small>
        <h4>Предлагаемая формулировка</h4>
        <p className="chat-answer">{edit.replacement}</p>
      </article>
    })}
    {retry && <button className="quiet-button" type="button" disabled={busy} onClick={() => onRetry(run.document_ids)}>Повторить проверку моделью</button>}
  </section>
}
