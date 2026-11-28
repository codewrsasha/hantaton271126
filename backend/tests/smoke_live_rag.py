"""Check a running preview with a synthetic DOCX and the installed Ollama model."""
import argparse
import json
from time import perf_counter
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4

from app.config import ROOT
from .document_fixtures import docx, paragraph
from .test_documents import BOUNDARY, form


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8001)
    parser.add_argument("--report-key", default="synthetic_docx_end_to_end")
    options = parser.parse_args()
    dialog = str(uuid4())
    base = f"http://127.0.0.1:{options.port}/api/v1"

    def call(method, path, data=None, content="application/json"):
        req = Request(base + path, data=data, method=method, headers={
            "X-Dialog-Id": dialog, "X-Inspector-Action": "1", "Content-Type": content,
        })
        try:
            with urlopen(req, timeout=265) as response:
                return response.status, json.loads(response.read() or b"null")
        except HTTPError as error:
            return error.code, json.loads(error.read())

    text = "Проверки восстановления значимых функций из резервных копий. Проект не определяет периодичность проверок восстановления."
    started = perf_counter()
    try:
        status, doc = call("POST", "/documents", form(docx(paragraph(text)), "synthetic.docx"),
                           "multipart/form-data; boundary=" + BOUNDARY.decode())
        if status != 201:
            raise RuntimeError(f"Upload failed with HTTP {status}")
        print("Upload HTTP 201", flush=True)
        body = json.dumps({"question": "Разбор документа", "document_ids": [doc["id"]]}).encode()
        status, response = call("POST", "/chat/messages", body)
        review = response.get("review")
        result = {"http": status, "generated": response.get("generated"), "schema_valid": review is not None,
                  "findings": len((review or {}).get("findings", [])), "seconds": round(perf_counter()-started, 2),
                  "citations": [item["id"] for item in response.get("citations", [])],
                  "quote_preserved": any(item["excerpt"] == text for item in response.get("document_evidence", []))}
        if review and review["findings"]:
            finding = review["findings"][0]
            result["first_finding"] = finding
        if status != 200:
            result["error"] = response.get("detail")
        print(json.dumps(result), flush=True)
        path = ROOT / "reports" / "LLM_BENCHMARK.json"
        report = json.loads(path.read_text(encoding="utf-8-sig"))
        report[options.report_key] = result
        path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    finally:
        call("DELETE", "/chat/dialogs/" + dialog)


if __name__ == "__main__":
    main()
