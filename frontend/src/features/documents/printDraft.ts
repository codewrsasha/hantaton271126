export type DraftBlock = {
  runs: { text: string; bold: boolean; italic: boolean; underline: boolean }[]
  heading: boolean
  align: string
}

export function printDraft(blocks: DraftBlock[], title: string) {
  const frame = document.createElement('iframe')
  frame.className = 'editor-print-frame'
  frame.tabIndex = -1
  frame.setAttribute('aria-hidden', 'true')
  document.body.append(frame)
  const page = frame.contentDocument
  const printer = frame.contentWindow
  if (!page || !printer) {
    frame.remove()
    throw new Error('Браузер не смог открыть окно печати.')
  }
  page.title = title
  const style = page.createElement('style')
  style.textContent = `
    @page { size: A4; margin: 18mm; }
    body { margin: 0; color: black; font: 11pt/1.5 system-ui, sans-serif; }
    p, h2 { white-space: pre-wrap; overflow-wrap: anywhere; margin: 0 0 8pt; }
    h2 { font-size: 15pt; break-after: avoid; }
  `
  page.head.append(style)
  for (const block of blocks) {
    const paragraph = page.createElement(block.heading ? 'h2' : 'p')
    paragraph.style.textAlign = block.align
    for (const run of block.runs) {
      const span = page.createElement('span')
      span.textContent = run.text
      if (run.bold) span.style.fontWeight = 'bold'
      if (run.italic) span.style.fontStyle = 'italic'
      if (run.underline) span.style.textDecoration = 'underline'
      paragraph.append(span)
    }
    page.body.append(paragraph)
  }
  printer.addEventListener('afterprint', () => frame.remove(), { once: true })
  printer.print()
}
