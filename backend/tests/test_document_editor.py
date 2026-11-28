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
