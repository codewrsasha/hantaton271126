import unittest
from io import BytesIO
from zipfile import ZipFile
from xml.etree.ElementTree import fromstring

from app.modules.documents import docx
from app.modules.documents.editor import Block, Draft, Run, W, build


class DocumentEditorTests(unittest.TestCase):
    def test_saved_docx_is_readable_with_traceable_heading_and_formatting(self):
        content = build(Draft(blocks=[
            Block(heading=True, runs=[Run(text='Учебный раздел')]),
            Block(align='center', runs=[Run(text='Текст <безопасный> & точный', bold=True,
                                           italic=True, underline=True)]),
        ]))
        result = docx.extract(content)
        self.assertEqual(result.state, 'extracted')
        self.assertEqual(result.fragments[1].text, 'Текст <безопасный> & точный')
        self.assertEqual(result.fragments[1].location.section, 'Учебный раздел')
        with ZipFile(BytesIO(content)) as archive:
            root = fromstring(archive.read('word/document.xml'))
        ns = {'w': W}
        for tag in ('b', 'i', 'u'):
            self.assertIsNotNone(root.find(f'.//w:rPr/w:{tag}', ns))
        self.assertEqual(root.findall('.//w:jc', ns)[1].get('{' + W + '}val'), 'center')

    def test_line_breaks_and_unicode_are_preserved(self):
        content = build(Draft(blocks=[Block(runs=[Run(text='Первая строка\nВторая строка')])]))
        self.assertEqual(docx.extract(content).fragments[0].text, 'Первая строка\nВторая строка')

    def test_styled_headings_survive_editor_roundtrip(self):
        from app.modules.documents import docx_export
        source_docx = docx_export.build_docx('Документ', '## Первый раздел\nОбычный текст.')
        with ZipFile(BytesIO(source_docx)) as archive:
            tree = docx.xml_part(archive, 'word/document.xml')
            ns = '{' + W + '}'
            styles = docx.read_styles(archive, set(archive.namelist()), ns)
            blocks = [
                Block(
                    heading=docx.is_heading(p, ns, styles),
                    runs=[Run(text=''.join(n.text or '' for n in p.iter(ns + 't')))],
                )
                for p in tree.iter(ns + 'p')
            ]
        self.assertEqual([b.heading for b in blocks], [True, True, False])
        resaved = build(Draft(blocks=blocks))
        extracted = docx.extract(resaved)
        self.assertEqual(extracted.state, 'extracted')
        self.assertEqual(extracted.fragments[-1].location.kind, 'docx_section')
        self.assertEqual(extracted.fragments[-1].location.section, 'Первый раздел')
