declare module 'pdfmake/build/pdfmake.js' {
  const pdfMake: {
    addVirtualFileSystem(fonts: Record<string, string>): void
    createPdf(definition: object): { getBlob(callback: (blob: Blob) => void): void }
  }
  export default pdfMake
}

declare module 'pdfmake/build/vfs_fonts.js' {
  const fonts: Record<string, string>
  export default fonts
}
