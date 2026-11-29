import re
from pathlib import Path
from uuid import UUID

from fastapi import HTTPException

from ...contracts import Evidence
from ..analysis.matching import MatchSource, Search, terms
from ..documents import storage
from ..documents.models import Document, Fragment

OVERVIEW = re.compile(
    r"перескаж|прочитай|резюм|суммариз|выжимк|кратк[а-яё]* излож|о ч[её]м|"
    r"что (?:написано|содержится|внутри)|содержани|основн[а-яё]* мысл|ключев[а-яё]* иде|summari"
)
FILE_WORD = re.compile(r"\b(?:файл|документ|вложени|приложен[а-яё]* файл)")
ORDER_WORD = re.compile(r"\b(?:приказ|фстэк)")
GAP_SIGNAL = re.compile(
    r"не заполн|отсутств|ист[её]к|не описан|не провод|не предусмотр|не подтвержд|"
    r"не утвержд|не определен|не включен|совмещ|без предварительн|без тестир|без выделен|запрещ|___",
    re.I,
)
TOPIC_SIGNAL = re.compile(
    r"сертификат|сзи|аттестат|привилегирован|удал[её]нн|уязвимост|обновлен|"
    r"резервн|восстановлен|мониторинг|классификац|кзи|узи|пзи|подрядн|искусственн|ответственн|политик",
    re.I,
)
CHUNK_SIZE = 680
MAX_EXCERPTS = 4


def _score_review_chunk(text: str) -> float:
    gaps = len(set(match.group(0).casefold() for match in GAP_SIGNAL.finditer(text)))
    topics = len(set(match.group(0).casefold() for match in TOPIC_SIGNAL.finditer(text)))
    return gaps * 3.0 + topics * 1.2 + min(len(text), CHUNK_SIZE) / CHUNK_SIZE


def _select_review_chunks(chunks: list[Fragment], limit: int) -> list[Fragment]:
    indexed = list(enumerate(chunks))
    substantive = [(idx, item) for idx, item in indexed if len(item.text.strip()) >= 50]
    pool = substantive if len(substantive) >= limit else indexed
    scored = sorted(
        pool,
        key=lambda pair: (-_score_review_chunk(pair[1].text), pair[0]),
    )
    chosen: list[tuple[int, Fragment]] = []
    seen_locations: set[tuple[str, int | str | None]] = set()
    chosen_indices: set[int] = set()
    for idx, item in scored:
        loc = item.location
        loc_key = (loc.kind, getattr(loc, "page", None) or getattr(loc, "section", None))
        if loc_key not in seen_locations:
            seen_locations.add(loc_key)
            chosen.append((idx, item))
            chosen_indices.add(idx)
            if len(chosen) >= limit:
                break
    if len(chosen) < limit:
        for idx, item in scored:
            if idx not in chosen_indices:
                chosen.append((idx, item))
                chosen_indices.add(idx)
                if len(chosen) >= limit:
                    break
    chosen.sort(key=lambda pair: pair[0])
    return [item for _, item in chosen]


def sample(document: Document, fragments: list[Fragment], limit: int, *,
           exact_excerpts: bool = False) -> tuple[list[Evidence], bool]:
    chunks: list[Fragment] = []
    for fragment in fragments:
        text = fragment.text.strip()
        if not text:
            continue
        if (not exact_excerpts and chunks and chunks[-1].location == fragment.location
                and len(chunks[-1].text) + len(text) + 2 <= CHUNK_SIZE):
            chunks[-1] = Fragment(chunks[-1].text + "\n\n" + text, fragment.location)
        else:
            chunks.extend(Fragment(text[i:i + CHUNK_SIZE], fragment.location)
                          for i in range(0, len(text), CHUNK_SIZE))
    complete = len(chunks) <= limit
    if not complete:
        if exact_excerpts:
            chunks = _select_review_chunks(chunks, limit)
        else:
            chunks = [chunks[i * (len(chunks) - 1) // (limit - 1)] for i in range(limit)] if limit > 1 else chunks[:1]
    return [
        Evidence(document_id=document.id, filename=document.filename, excerpt=item.text, location=item.location,
                 relation="context")
        for item in chunks
    ], complete


def context(
    path: Path, dialog_id: UUID, question: str, previous: str, document_id: UUID | None,
    *, document_ids: list[UUID] | None = None, exact_excerpts: bool = False,
) -> tuple[list[Evidence], str | None, bool]:
    documents = storage.list_documents(path, dialog_id)
    query = question.casefold()
    named = [document for document in documents if document.filename.casefold() in query]
    order_request = ORDER_WORD.search(query)
    file_request = bool(document_id or document_ids or named or (FILE_WORD.search(query) and (documents or not order_request))
                        or re.search(r"\b(?:мо[йегою]|прикрепл[а-яё]*|загруженн[а-яё]*)\s+(?:файл|документ)", query))
    overview = bool(OVERVIEW.search(query) and (file_request or (documents and not order_request)))
    requested = document_ids or ([document_id] if document_id else [])
    if requested:
        owned = {document.id: document for document in documents}
        if any(identifier not in owned for identifier in requested):
            raise HTTPException(404, "Файл не найден в текущем диалоге.")
        documents = [owned[identifier] for identifier in dict.fromkeys(requested)]
    elif named:
        documents = named

    if not documents:
        return [], "В этом диалоге нет файлов. Прикрепите PDF или DOCX." if file_request else None, file_request

    if not overview and (file_request or not order_request):
        words = terms(question) - {"приказ", "пункт", "требования", "фстэк", "файл", "документ", "покажи", "найди", "скажи", "какие"}
        if words or previous:
            sources = [
                MatchSource(document, fragment)
                for document in documents[:8]
                for fragment in storage.read_fragments(path, document.id, dialog_id)
            ]
            search = Search(sources)
            evidence = search.candidates(words) or search.candidates(terms(previous))
            if evidence:
                excerpts = evidence[:2]
                relevant = {item.document_id for item in excerpts}
                notes = ["Модели переданы найденные фрагменты файла."]
                notes.extend(f"«{doc.filename}»: {doc.issue.message}"
                             for doc in documents if doc.id in relevant and doc.issue)
                return excerpts, " ".join(notes), file_request

    if order_request and not file_request:
        return [], None, False

    evidence = []
    notes = []
    selected = documents[:3]
    budget, spare = divmod(MAX_EXCERPTS, len(selected))
    for i, document in enumerate(selected):
        fragments = storage.read_fragments(path, document.id, dialog_id)
        excerpts, complete = sample(document, fragments, budget + (i < spare), exact_excerpts=exact_excerpts)
        evidence.extend(excerpts)
        if not excerpts:
            notes.append(f"«{document.filename}»: извлечённого текста нет.")
        elif not complete:
            notes.append(f"«{document.filename}»: модели передана часть извлечённого текста.")
        if document.issue and excerpts:
            notes.append(f"«{document.filename}»: {document.issue.message}")
    if len(documents) > len(selected):
        notes.append("Для общего запроса использованы три последних файла. Выберите нужный файл для отдельного вопроса.")
    return evidence, " ".join(notes) or None, overview or file_request
