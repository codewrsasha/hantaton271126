import type { DraftBlock } from './printDraft'

type PdfParagraph = {
  text: { text: string; bold: boolean; italics: boolean; decoration?: 'underline' }[]
  alignment: string
  fontSize: number
  margin: [number, number, number, number]
}

export async function buildPdf(blocks: DraftBlock[]): Promise<Blob> {
  const [{ default: pdfMake }, { default: fonts }] = await Promise.all([
    import('pdfmake/build/pdfmake.js'),
    import('pdfmake/build/vfs_fonts.js'),
  ])
  pdfMake.addVirtualFileSystem(fonts)
  const content: PdfParagraph[] = blocks.map(block => ({
    text: block.runs.map(run => ({
      text: run.text,
      bold: block.heading || run.bold,
      italics: run.italic,
      decoration: run.underline ? 'underline' : undefined,
    })),
    alignment: block.align,
    fontSize: block.heading ? 15 : 11,
    margin: [0, 0, 0, 8],
  }))
  return new Promise(resolve => pdfMake.createPdf({
    pageSize: 'A4', pageMargins: [51, 51, 51, 51], content,
  }).getBlob(resolve))
}
