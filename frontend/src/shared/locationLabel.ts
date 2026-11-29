import type { Location } from './contracts'

export function locationLabel(location: Location) {
  if (location.kind === 'pdf_page') return 'Страница ' + location.page
  if (location.kind === 'docx_section') return 'Раздел ' + location.section
  return 'Точное место неизвестно'
}
