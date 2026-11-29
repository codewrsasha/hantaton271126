"""Local offline CPU OCR fallback for scanned PDF pages."""
import logging
import os
from functools import lru_cache
from pathlib import Path

logger = logging.getLogger("uvicorn.error")


def is_enabled() -> bool:
    return os.getenv("FSTEC_PDF_OCR", "1").strip().casefold() not in {"0", "false", "no", "off"}


def max_ocr_pages() -> int:
    raw = (os.getenv("FSTEC_PDF_OCR_MAX_PAGES") or "").strip()
    if raw:
        try:
            value = int(raw)
            if 1 <= value <= 100:
                return value
        except ValueError:
            pass
    return 25


def page_has_scan_image(page) -> bool:
    try:
        resources = page.get("/Resources")
        if resources is None:
            return False
        resources = resources.get_object()
        xobjects = resources.get("/XObject") if hasattr(resources, "get") else None
        if xobjects is None:
            return False
        xobjects = xobjects.get_object()
        for obj_ref in xobjects.values():
            obj = obj_ref.get_object()
            if obj.get("/Subtype") == "/Image":
                width = int(obj.get("/Width", 0))
                height = int(obj.get("/Height", 0))
                if width >= 32 and height >= 32:
                    return True
    except Exception:
        return False
    return False


@lru_cache(maxsize=1)
def _engine():
    import rapidocr
    from rapidocr import LangRec, ModelType, OCRVersion, RapidOCR

    models = Path(rapidocr.__file__).parent / "models"
    paths = {
        "Det.model_path": str(models / "PP-OCRv6_det_small.onnx"),
        "Cls.model_path": str(models / "ch_ppocr_mobile_v2.0_cls_mobile.onnx"),
        "Rec.model_path": str(models / "eslav_PP-OCRv5_rec_mobile.onnx"),
    }
    if not all(Path(path).is_file() for path in paths.values()):
        raise FileNotFoundError("Missing local OCR weights. Run setup_ocr.ps1 during installation.")
    threads = min(6, os.cpu_count() or 4)
    return RapidOCR(
        params={
            **paths,
            "Rec.ocr_version": OCRVersion.PPOCRV5,
            "Rec.lang_type": LangRec.ESLAV,
            "Rec.model_type": ModelType.MOBILE,
            "Global.use_cls": False,
            "EngineConfig.onnxruntime.intra_op_num_threads": threads,
        }
    )


def extract_pages_ocr(content: bytes, page_numbers: list[int], *, scale: float = 2.0) -> dict[int, str]:
    if not page_numbers or not is_enabled():
        return {}
    try:
        import numpy as np
        import pypdfium2 as pdfium
    except ImportError:
        logger.warning("PDF OCR skipped: pypdfium2 or numpy is not installed")
        return {}

    limit = max_ocr_pages()
    targets = page_numbers[:limit]
    results: dict[int, str] = {}
    doc = None
    try:
        engine = _engine()
        doc = pdfium.PdfDocument(content)
        total = len(doc)
        for number in targets:
            if not 1 <= number <= total:
                continue
            page = None
            bitmap = None
            try:
                page = doc[number - 1]
                bitmap = page.render(scale=scale)
                pil_image = bitmap.to_pil()
                if pil_image.mode != "RGB":
                    pil_image = pil_image.convert("RGB")
                output = engine(np.array(pil_image))
                txts = getattr(output, "txts", None)
                if txts:
                    cleaned = "\n".join(line.strip() for line in txts if isinstance(line, str) and line.strip())
                    if cleaned:
                        results[number] = cleaned
            except Exception as exc:
                logger.warning("OCR failed on PDF page %d: %s", number, exc)
            finally:
                if bitmap is not None:
                    bitmap.close()
                if page is not None:
                    page.close()
    except Exception as exc:
        logger.warning("PDF OCR initialization failed: %s", exc)
    finally:
        if doc is not None:
            doc.close()
    return results
