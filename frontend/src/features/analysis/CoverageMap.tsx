import { useEffect, useMemo, useRef, useState } from 'react'
import type { AnalysisResult, AnalysisRun } from '../../shared/contracts'
import { locationLabel } from './ChatAnalysis'

export type CoverageBucket = 'covered' | 'clarification' | 'conflict' | 'uncovered'

interface BucketMeta {
  label: string
  badge: string
  color: string
}

const BUCKET_ORDER: CoverageBucket[] = ['covered', 'clarification', 'conflict', 'uncovered']

const BUCKET_META: Record<CoverageBucket, BucketMeta> = {
  covered: { label: 'Покрыто без замечаний', badge: 'Отражено в документе', color: '#26834f' },
  clarification: { label: 'Требуется уточнение', badge: 'Требуется уточнение', color: '#d98a12' },
  conflict: { label: 'Противоречия', badge: 'Возможное противоречие', color: '#c62839' },
  uncovered: { label: 'Нет в документе', badge: 'Нет в документе', color: '#b9c0d2' },
}

type SectionKey = 'I' | 'II' | 'III' | 'APP' | 'OTHER'

interface SectionDef {
  key: SectionKey
  title: string
}

const SECTIONS: SectionDef[] = [
  { key: 'I', title: 'I. Общие положения' },
  { key: 'II', title: 'II. Организация и управление ЗИ' },
  { key: 'III', title: 'III. Мероприятия и меры защиты' },
  { key: 'APP', title: 'Приложение. Классы защищённости' },
  { key: 'OTHER', title: 'Прочие требования' },
]

export interface CoverageItem {
  result: AnalysisResult
  bucket: CoverageBucket
  section: SectionKey
  sectionTitle: string
  shortLabel: string
  orderIndex: number
}

export function classifyResult(result: AnalysisResult): CoverageBucket {
  const effective = result.review?.corrected_status ?? result.status
  if (effective === 'не соответствует' || result.suggested_edit?.kind === 'possible_conflict') return 'conflict'
  if (effective === 'частично соответствует' || result.suggested_edit?.kind === 'needs_clarification') return 'clarification'
  if (effective === 'соответствует' || result.evidence.length > 0) return 'covered'
  return 'uncovered'
}

export function cleanRequirementText(text: string): string {
  return text.replace(/HYPERLINK\s+"[^"]*"\s*/g, '').replace(/\s+/g, ' ').trim()
}

function resolveSectionAndLabel(result: AnalysisResult, index: number): {
  section: SectionKey
  shortLabel: string
  orderIndex: number
} {
  const mainMatch = /^FSTEC117-MAIN-(\d+)$/.exec(result.requirement_id)
  if (mainMatch) {
    const num = Number(mainMatch[1])
    if (num >= 1 && num <= 12) return { section: 'I', shortLabel: String(num), orderIndex: num }
    if (num >= 13 && num <= 33) return { section: 'II', shortLabel: String(num), orderIndex: num }
    if (num >= 34 && num <= 73) return { section: 'III', shortLabel: String(num), orderIndex: num }
    return { section: 'OTHER', shortLabel: String(num), orderIndex: 1000 + num }
  }
  const appMatch = /^FSTEC117-APP-(\d+)$/.exec(result.requirement_id)
  if (appMatch) {
    const num = Number(appMatch[1])
    return { section: 'APP', shortLabel: 'П' + num, orderIndex: 100 + num }
  }
  const clauseNum = /\d+/.exec(result.source_reference.clause)
  return {
    section: 'OTHER',
    shortLabel: clauseNum ? clauseNum[0] : String(index + 1),
    orderIndex: 2000 + index,
  }
}

function buildCoverageData(results: AnalysisResult[]) {
  const sectionTitles = new Map(SECTIONS.map(s => [s.key, s.title]))
  const counts: Record<CoverageBucket, number> = {
    covered: 0,
    clarification: 0,
    conflict: 0,
    uncovered: 0,
  }

  const items: CoverageItem[] = results.map((result, index) => {
    const bucket = classifyResult(result)
    counts[bucket] += 1
    const meta = resolveSectionAndLabel(result, index)
    return {
      result,
      bucket,
      section: meta.section,
      sectionTitle: sectionTitles.get(meta.section) ?? 'Прочие требования',
      shortLabel: meta.shortLabel,
      orderIndex: meta.orderIndex,
    }
  })

  const groups = SECTIONS.map(def => {
    const groupItems = items
      .filter(item => item.section === def.key)
      .sort((a, b) => a.orderIndex - b.orderIndex)
    const groupCounts: Record<CoverageBucket, number> = {
      covered: 0,
      clarification: 0,
      conflict: 0,
      uncovered: 0,
    }
    for (const item of groupItems) groupCounts[item.bucket] += 1
    const addressed = groupCounts.covered + groupCounts.clarification + groupCounts.conflict
    const total = groupItems.length
    const percent = total ? Math.round((addressed / total) * 100) : 0
    return {
      key: def.key,
      title: def.title,
      items: groupItems,
      counts: groupCounts,
      addressed,
      total,
      percent,
    }
  }).filter(group => group.total > 0)

  const total = items.length
  const addressed = counts.covered + counts.clarification + counts.conflict
  const percent = total ? Math.round((addressed / total) * 100) : 0

  return { items, groups, counts, total, addressed, percent }
}

function pickDefaultId(items: CoverageItem[], filter: CoverageBucket | null): string | null {
  const pool = filter ? items.filter(item => item.bucket === filter) : items
  const source = pool.length ? pool : items
  return (
    source.find(item => item.bucket === 'conflict')?.result.requirement_id
    ?? source.find(item => item.bucket === 'clarification')?.result.requirement_id
    ?? source.find(item => item.bucket === 'covered')?.result.requirement_id
    ?? source[0]?.result.requirement_id
    ?? null
  )
}

export function CoverageSummaryStrip({
  run,
  onOpen,
}: {
  run: AnalysisRun
  onOpen: (initialFilter?: CoverageBucket | null) => void
}) {
  const { counts, total, addressed, percent } = useMemo(() => buildCoverageData(run.results), [run.results])
  if (!total) return null

  return (
    <section className="coverage-strip" aria-label="Сводка покрытия требований">
      <div className="coverage-strip-head">
        <div>
          <span className="coverage-strip-eyebrow">Карта покрытия · Приказ № 117</span>
          <strong>
            Отражено {addressed} из {total} пунктов ({percent}%)
          </strong>
        </div>
        <button type="button" className="coverage-open-btn" onClick={() => onOpen(null)}>
          Открыть карту покрытия
        </button>
      </div>

      <div className="coverage-bar" role="img" aria-label={`Покрытие: ${addressed} из ${total} пунктов`}>
        {BUCKET_ORDER.map(bucket => {
          const count = counts[bucket]
          if (!count) return null
          return (
            <span
              key={bucket}
              className={`coverage-seg is-${bucket}`}
              style={{ flexGrow: count }}
              title={`${BUCKET_META[bucket].label}: ${count}`}
            />
          )
        })}
      </div>

      <div className="coverage-legend">
        {BUCKET_ORDER.map(bucket => (
          <button
            key={bucket}
            type="button"
            className="coverage-legend-btn"
            onClick={() => onOpen(bucket)}
          >
            <span className={`coverage-dot is-${bucket}`} aria-hidden="true" />
            <span>{BUCKET_META[bucket].label}</span>
            <b>{counts[bucket]}</b>
          </button>
        ))}
      </div>
    </section>
  )
}

export function CoverageMapOverlay({
  run,
  initialFilter = null,
  onClose,
}: {
  run: AnalysisRun
  initialFilter?: CoverageBucket | null
  onClose: () => void
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  const { items, groups, counts, total, addressed, percent } = useMemo(
    () => buildCoverageData(run.results),
    [run.results],
  )
  const [activeFilter, setActiveFilter] = useState<CoverageBucket | null>(initialFilter)
  const [selectedId, setSelectedId] = useState<string | null>(() => pickDefaultId(items, initialFilter))

  useEffect(() => {
    const node = dialog.current
    node?.showModal()
    return () => node?.close()
  }, [])

  useEffect(() => {
    setActiveFilter(initialFilter)
    setSelectedId(pickDefaultId(items, initialFilter))
  }, [initialFilter, items])

  function toggleFilter(bucket: CoverageBucket) {
    const next = activeFilter === bucket ? null : bucket
    setActiveFilter(next)
    if (next) {
      const current = items.find(item => item.result.requirement_id === selectedId)
      if (!current || current.bucket !== next) {
        const match = items.find(item => item.bucket === next)
        if (match) setSelectedId(match.result.requirement_id)
      }
    }
  }

  const selectedItem = items.find(item => item.result.requirement_id === selectedId) ?? items[0] ?? null
  const documentNames = run.documents.map(doc => doc.filename).join(', ')

  const radius = 44
  const circumference = 2 * Math.PI * radius
  let consumedLength = 0
  const donutSegments = BUCKET_ORDER.map(bucket => {
    const count = counts[bucket]
    const length = total ? (count / total) * circumference : 0
    const offset = -consumedLength
    consumedLength += length
    return { bucket, count, length, offset }
  }).filter(seg => seg.count > 0)

  return (
    <dialog
      className="source-dialog coverage-dialog"
      ref={dialog}
      aria-labelledby="coverage-title"
      onCancel={e => {
        e.preventDefault()
        onClose()
      }}
      onClick={e => {
        if (e.target === dialog.current) onClose()
      }}
    >
      <div className="coverage-inner">
        <header className="coverage-header">
          <div>
            <p className="panel-label">Визуализация покрытия · Приказ ФСТЭК № 117</p>
            <h2 id="coverage-title">Карта покрытия требований</h2>
            <p className="coverage-subtitle">
              {documentNames ? `${documentNames} · ` : ''}редакция {run.revision}
            </p>
          </div>
          <button type="button" className="quiet-button" onClick={onClose}>
            Закрыть
          </button>
        </header>

        <div className="coverage-overview">
          <div className="coverage-card coverage-donut-card">
            <div className="coverage-donut-wrap">
              <svg viewBox="0 0 112 112" width={112} height={112} aria-hidden="true">
                <circle cx="56" cy="56" r={radius} fill="none" stroke="#eef0f6" strokeWidth="12" />
                <g transform="rotate(-90 56 56)">
                  {donutSegments.map(seg => (
                    <circle
                      key={seg.bucket}
                      cx="56"
                      cy="56"
                      r={radius}
                      fill="none"
                      stroke={BUCKET_META[seg.bucket].color}
                      strokeWidth="12"
                      strokeDasharray={`${seg.length} ${circumference}`}
                      strokeDashoffset={seg.offset}
                    />
                  ))}
                </g>
              </svg>
              <div className="coverage-donut-center">
                <strong>{percent}%</strong>
                <span>
                  {addressed} / {total}
                </span>
              </div>
            </div>

            <div className="coverage-filters" role="group" aria-label="Фильтр по статусам">
              {BUCKET_ORDER.map(bucket => {
                const isActive = activeFilter === bucket
                return (
                  <button
                    key={bucket}
                    type="button"
                    aria-pressed={isActive}
                    className={`coverage-filter-btn${isActive ? ' is-active' : ''}`}
                    onClick={() => toggleFilter(bucket)}
                  >
                    <span className={`coverage-dot is-${bucket}`} aria-hidden="true" />
                    <span className="coverage-filter-label">{BUCKET_META[bucket].label}</span>
                    <b>{counts[bucket]}</b>
                  </button>
                )
              })}
            </div>
          </div>

          <div className="coverage-card coverage-sections">
            <h3>Покрытие по разделам приказа</h3>
            <div className="coverage-section-list">
              {groups.map(group => (
                <div className="coverage-section-row" key={group.key}>
                  <div className="coverage-section-meta">
                    <span>{group.title}</span>
                    <b>
                      {group.addressed} / {group.total} ({group.percent}%)
                    </b>
                  </div>
                  <div className="coverage-bar coverage-bar-slim" aria-hidden="true">
                    {BUCKET_ORDER.map(bucket => {
                      const count = group.counts[bucket]
                      if (!count) return null
                      return (
                        <span
                          key={bucket}
                          className={`coverage-seg is-${bucket}`}
                          style={{ flexGrow: count }}
                        />
                      )
                    })}
                  </div>
                </div>
              ))}
            </div>
          </div>
        </div>

        <div className="coverage-body">
          <div className="coverage-matrix-panel">
            <div className="coverage-matrix-head">
              <h3>Матрица пунктов Приказа № 117 ({total})</h3>
              {activeFilter && (
                <button type="button" className="quiet-button" onClick={() => setActiveFilter(null)}>
                  Сбросить фильтр
                </button>
              )}
            </div>

            <div className="coverage-matrix">
              {groups.map(group => (
                <section className="coverage-group" key={group.key}>
                  <header className="coverage-group-head">
                    <h4>{group.title}</h4>
                    <span>
                      {group.addressed} из {group.total}
                    </span>
                  </header>
                  <div className="coverage-tile-grid">
                    {group.items.map(item => {
                      const id = item.result.requirement_id
                      const isSelected = selectedItem?.result.requirement_id === id
                      const isDimmed = activeFilter !== null && item.bucket !== activeFilter
                      return (
                        <button
                          key={id}
                          type="button"
                          aria-pressed={isSelected}
                          title={`${item.result.source_reference.clause} — ${BUCKET_META[item.bucket].label}`}
                          className={
                            `coverage-tile is-${item.bucket}`
                            + (isSelected ? ' is-selected' : '')
                            + (isDimmed ? ' is-dimmed' : '')
                          }
                          onClick={() => setSelectedId(id)}
                        >
                          {item.shortLabel}
                        </button>
                      )
                    })}
                  </div>
                </section>
              ))}
            </div>
          </div>

          <aside className="coverage-detail" aria-label="Детали выбранного пункта">
            {selectedItem ? (
              <>
                <div className="coverage-detail-head">
                  <span className={`coverage-badge is-${selectedItem.bucket}`}>
                    {BUCKET_META[selectedItem.bucket].badge}
                  </span>
                  <span className="coverage-detail-id">{selectedItem.result.requirement_id}</span>
                </div>
                <h3>{selectedItem.result.source_reference.clause}</h3>
                <p className="coverage-detail-section">{selectedItem.sectionTitle}</p>

                {selectedItem.result.suggested_edit && (
                  <div className="coverage-detail-block">
                    <h4>Замечание модели</h4>
                    <p>{selectedItem.result.suggested_edit.reason}</p>
                    {selectedItem.result.suggested_edit.guidance && (
                      <>
                        <h4>Комментарий для специалиста</h4>
                        <p className="chat-answer">{selectedItem.result.suggested_edit.guidance}</p>
                      </>
                    )}
                    <h4>Предложенный текст по Приказу № 117</h4>
                    <blockquote className="coverage-replacement">
                      {selectedItem.result.suggested_edit.replacement}
                    </blockquote>
                  </div>
                )}

                <div className="coverage-detail-block">
                  <h4>Фрагменты из документа ({selectedItem.result.evidence.length})</h4>
                  {selectedItem.result.evidence.length > 0 ? (
                    <div className="coverage-evidence-list">
                      {selectedItem.result.evidence.map((ev, index) => (
                        <div className="coverage-evidence-item" key={`${ev.document_id}-${index}`}>
                          <div className="coverage-evidence-meta">
                            <strong>{ev.filename}</strong>
                            <small>{locationLabel(ev.location)}</small>
                          </div>
                          <blockquote>{ev.excerpt}</blockquote>
                        </div>
                      ))}
                    </div>
                  ) : (
                    <p className="muted">Совпадающих фрагментов в загруженных документах не найдено.</p>
                  )}
                </div>

                <div className="coverage-detail-block">
                  <h4>Текст требования (Приказ № 117)</h4>
                  <p className="coverage-req-text">
                    {cleanRequirementText(selectedItem.result.requirement_text)}
                  </p>
                </div>
              </>
            ) : (
              <p className="muted">Выберите пункт на карте, чтобы увидеть подробности.</p>
            )}
          </aside>
        </div>
      </div>
    </dialog>
  )
}
