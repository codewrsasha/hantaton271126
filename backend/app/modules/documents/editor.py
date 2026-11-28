"""Local text editor interchange; never accepts or executes HTML from files."""
import asyncio
from io import BytesIO
from secrets import token_urlsafe
from time import monotonic
from typing import Literal
from urllib.parse import quote
from uuid import UUID
from zipfile import ZipFile, ZIP_DEFLATED
from xml.etree.ElementTree import Element, SubElement, tostring

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from ...local_api import LocalActionRoute, local_action, local_request
from ...dialogs import DialogId, LEGACY_DIALOG
from . import docx, pdf, storage
from .models import RejectedUpload
from .upload import receive_file

router = APIRouter(prefix='/editor', route_class=LocalActionRoute)
W = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'
DOCX_TYPE = 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'
SHARE_SECONDS = 3600
MAX_SHARED_FILES = 16


class Run(BaseModel):
    text: str = Field(max_length=100000)
    bold: bool = False
    italic: bool = False
    underline: bool = False


class Block(BaseModel):
    runs: list[Run] = Field(max_length=1000)
    heading: bool = False
    align: Literal['left', 'center', 'right'] = 'left'


class Draft(BaseModel):
    blocks: list[Block] = Field(min_length=1, max_length=5000)


class SharedDraft(Draft):
    filename: str = Field(min_length=1, max_length=255)


@router.post('/original/{document_id}', dependencies=[Depends(local_action)])
def original(document_id: UUID, request: Request, dialog_id: DialogId = LEGACY_DIALOG):
    content = storage.read_original(request.app.state.database_path, document_id, dialog_id)
    if content is None:
        raise HTTPException(404, 'Документ не найден в этом диалоге.')
    return Response(content, media_type='application/octet-stream', headers={'Cache-Control': 'no-store'})


@router.post('/preview', dependencies=[Depends(local_action)])
async def preview(request: Request):
    async with request.app.state.document_upload_slots:
        try:
            async with asyncio.timeout(30):
                _, content = await receive_file(request, request.app.state.document_max_bytes)
            if content.startswith(b'%PDF-'):
                result = await run_in_threadpool(pdf.extract, content)
            elif content.startswith(b'PK\x03\x04'):
                result = await run_in_threadpool(docx.extract, content)
            else:
                raise HTTPException(415, 'Поддерживаются PDF и DOCX.')
            blocks = None
            if result.format == 'docx':
                with ZipFile(BytesIO(content)) as archive:
                    tree = docx.xml_part(archive, 'word/document.xml')
                    ns = next((candidate for candidate in docx.WORD_NAMESPACES if tree.tag == candidate + 'document'), '{' + W + '}')
                    styles = docx.read_styles(archive, set(archive.namelist()), ns)
                    blocks = []
                    for p in tree.iter(ns + 'p'):
                        runs = []
                        for r in p.iter(ns + 'r'):
                            separators = {f'{ns}tab': '\t', f'{ns}br': '\n', f'{ns}cr': '\n'}
                            text = ''.join((n.text or '') if n.tag == f'{ns}t' else separators.get(n.tag, '') for n in r.iter())
                            props = r.find(ns + 'rPr')
                            runs.append({'text': text, **{name: props is not None and props.find(ns + tag) is not None for name, tag in [('bold', 'b'), ('italic', 'i'), ('underline', 'u')]}})
                        props = p.find(ns + 'pPr')
                        jc = props.find(ns + 'jc') if props is not None else None
                        blocks.append({'runs': runs, 'heading': docx.is_heading(p, ns, styles),
                                       'align': jc.get(ns + 'val', 'left') if jc is not None else 'left'})
            return {'format': result.format, 'paragraphs': [f.text for f in result.fragments], 'blocks': blocks,
                    'warning': result.issue.message if result.issue else None}
        except RejectedUpload as error:
            raise HTTPException(error.status_code, str(error)) from None
        except TimeoutError:
            raise HTTPException(408, 'Истекло время чтения файла.') from None


def build(draft: Draft) -> bytes:
    root = Element('{' + W + '}document')
    body = SubElement(root, '{' + W + '}body')
    for block in draft.blocks:
        p = SubElement(body, '{' + W + '}p')
        props = SubElement(p, '{' + W + '}pPr')
        SubElement(props, '{' + W + '}jc', {'{' + W + '}val': block.align})
        if block.heading:
            SubElement(props, '{' + W + '}outlineLvl', {'{' + W + '}val': '0'})
        for item in block.runs:
            r = SubElement(p, '{' + W + '}r')
            rp = SubElement(r, '{' + W + '}rPr')
            for enabled, tag in [(item.bold, 'b'), (item.italic, 'i'), (item.underline, 'u')]:
                if enabled:
                    SubElement(rp, '{' + W + '}' + tag, {'{' + W + '}val': 'single'} if tag == 'u' else {})
            for i, line in enumerate(item.text.split('\n')):
                if i:
                    SubElement(r, '{' + W + '}br')
                SubElement(r, '{' + W + '}t', {'{http://www.w3.org/XML/1998/namespace}space': 'preserve'}).text = line
    result = BytesIO()
    with ZipFile(result, 'w', ZIP_DEFLATED) as z:
        z.writestr('[Content_Types].xml', '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
        z.writestr('_rels/.rels', '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')
        z.writestr('word/document.xml', tostring(root, encoding='utf-8', xml_declaration=True))
    return result.getvalue()


async def read_draft(request: Request, model: type[Draft] = Draft):
    raw = bytearray()
    async for chunk in request.stream():
        raw.extend(chunk)
        if len(raw) > 4 * 1024 * 1024:
            raise HTTPException(413, 'Текст редактора превышает 4 МиБ.')
    try:
        return model.model_validate_json(raw)
    except ValueError:
        raise HTTPException(422, 'Некорректный текст редактора.') from None


@router.post('/save', dependencies=[Depends(local_action)])
async def save(request: Request):
    draft = await read_draft(request)
    return Response(await run_in_threadpool(build, draft), media_type=DOCX_TYPE)


def shared_files(request: Request) -> dict[str, tuple[float, str, str, bytes]]:
    files = getattr(request.app.state, 'editor_shared_files', None)
    if files is None:
        files = request.app.state.editor_shared_files = {}
    now = monotonic()
    for token in [token for token, item in files.items() if item[0] <= now]:
        del files[token]
    return files


@router.post('/shares', dependencies=[Depends(local_action)], status_code=201)
async def share(request: Request):
    draft = await read_draft(request, SharedDraft)
    return create_share(request, draft.filename, '.docx', DOCX_TYPE, await run_in_threadpool(build, draft))


@router.post('/shares/pdf', dependencies=[Depends(local_action)], status_code=201)
async def share_pdf(request: Request):
    async with request.app.state.document_upload_slots:
        try:
            async with asyncio.timeout(30):
                name, content = await receive_file(request, request.app.state.document_max_bytes)
        except RejectedUpload as error:
            raise HTTPException(error.status_code, str(error)) from None
        except TimeoutError:
            raise HTTPException(408, 'Истекло время приёма файла.') from None
    if not content.startswith(b'%PDF-'):
        raise HTTPException(415, 'Ожидается PDF.')
    return create_share(request, name, '.pdf', 'application/pdf', content)


def create_share(request: Request, filename: str, extension: str, media_type: str, content: bytes):
    name = filename.replace('\\', '/').rsplit('/', 1)[-1]
    name = ''.join(char for char in name if char.isprintable()).strip()
    if not name.lower().endswith(extension):
        name = 'document' + extension
    files = shared_files(request)
    if len(files) >= MAX_SHARED_FILES:
        raise HTTPException(429, 'Достигнут лимит активных ссылок. Дождитесь истечения одной из них.')
    token = token_urlsafe(32)
    files[token] = (monotonic() + SHARE_SECONDS, name, media_type, content)
    return {'path': f'/api/v1/documents/editor/shares/{token}'}


@router.get('/shares/{token}', dependencies=[Depends(local_request)])
async def download_shared(request: Request, token: str):
    item = shared_files(request).get(token)
    if item is None:
        raise HTTPException(404, 'Ссылка недействительна или срок её действия истёк.')
    _, name, media_type, content = item
    return Response(content, media_type=media_type, headers={
        'Content-Disposition': "attachment; filename*=UTF-8''" + quote(name, safe=''),
        'Cache-Control': 'no-store',
        'Referrer-Policy': 'no-referrer',
        'X-Content-Type-Options': 'nosniff',
    })
