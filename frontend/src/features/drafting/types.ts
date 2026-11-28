import type { DraftBlock } from '../documents/printDraft'

export const unknownAnswer = '[уточнить]'
export const answerLimit = 320

export interface DocumentType {
  id: string
  label: string
  questions: string[]
}

export interface GeneratedDraft {
  filename: string
  blocks: DraftBlock[]
  used_source_answers?: boolean
}

export interface DraftingThread {
  kind?: string
  label?: string
  answers: string[]
  document?: GeneratedDraft
}

export function isDraftingThread(value: unknown): value is DraftingThread {
  if (!value || typeof value !== 'object') return false
  const data = value as DraftingThread
  return Array.isArray(data.answers) && data.answers.every(answer => typeof answer === 'string')
    && (data.kind === undefined || typeof data.kind === 'string')
    && (data.label === undefined || typeof data.label === 'string')
    && (data.document === undefined || (
      !!data.document && typeof data.document.filename === 'string' && Array.isArray(data.document.blocks)
      && (data.document.used_source_answers === undefined || typeof data.document.used_source_answers === 'boolean')
      && data.document.blocks.length > 0 && data.document.blocks.every(block =>
        !!block && Array.isArray(block.runs) && block.runs.every(run => !!run && typeof run.text === 'string')
      )
    ))
}
