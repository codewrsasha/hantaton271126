import { useMemo } from 'react'
import type { AnalysisResult, AnalysisRun } from '../../shared/contracts'

export type CoverageBucket = 'covered' | 'clarification' | 'conflict' | 'uncovered'

interface BucketMeta {
  label: string
  badge: string
}

export const BUCKET_ORDER: CoverageBucket[] = ['covered', 'clarification', 'conflict', 'uncovered']

export const BUCKET_META: Record<CoverageBucket, BucketMeta> = {
  covered: { label: 'Покрыто без замечаний', badge: 'Отражено в документе' },
  clarification: { label: 'Требуется уточнение', badge: 'Требуется уточнение' },
  conflict: { label: 'Противоречия', badge: 'Возможное противоречие' },
  uncovered: { label: 'Нет в документе', badge: 'Нет в документе' },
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

export function buildCoverageData(results: AnalysisResult[]) {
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
