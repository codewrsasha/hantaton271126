import { useEffect, useMemo, useRef, useState } from 'react'
import type { AnalysisRun } from '../../shared/contracts'
import { locationLabel } from '../../shared/locationLabel'
import {
  BUCKET_META,
  BUCKET_ORDER,
  buildCoverageData,
  cleanRequirementText,
  type CoverageBucket,
  type CoverageItem,
} from './CoverageMap'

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

export default function CoverageMapOverlay({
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
                <circle className="coverage-donut-track" cx="56" cy="56" r={radius} fill="none" strokeWidth="12" />
                <g transform="rotate(-90 56 56)">
                  {donutSegments.map(seg => (
                    <circle
                      key={seg.bucket}
                      className={`coverage-donut-segment is-${seg.bucket}`}
                      cx="56"
                      cy="56"
                      r={radius}
                      fill="none"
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
