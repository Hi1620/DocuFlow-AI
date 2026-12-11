import json
import math
from pathlib import Path
import time

from modules.ai_engine import OllamaError, extract_purchase_order
from modules.pdf_reader import create_pdf_preview

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SAMPLE_DIR = PROJECT_ROOT / "sample_data"
EXPECTED_PATH = SAMPLE_DIR / "expected_extractions.json"
RESULTS_PATH = Path(__file__).resolve().parent / "ollama_sample_results.json"


def _compare(expected: object, actual: object, path: str = "") -> list[str]:
    if isinstance(expected, dict) and isinstance(actual, dict):
        issues: list[str] = []
        for key, expected_value in expected.items():
            issues.extend(
                _compare(expected_value, actual.get(key), f"{path}.{key}".strip("."))
            )
        return issues
    if isinstance(expected, list) and isinstance(actual, list):
        issues = []
        if len(expected) != len(actual):
            issues.append(f"{path}: expected {len(expected)} items, received {len(actual)}")
        for index, (expected_item, actual_item) in enumerate(zip(expected, actual)):
            issues.extend(_compare(expected_item, actual_item, f"{path}[{index}]"))
        return issues
    if path.endswith(".item_number") and isinstance(expected, str) and isinstance(actual, int):
        if expected == str(actual):
            return []
    if isinstance(expected, (int, float)) and isinstance(actual, (int, float)):
        if math.isclose(expected, actual, rel_tol=1e-6, abs_tol=1e-6):
            return []
    elif expected == actual:
        return []
    return [f"{path}: expected {expected!r}, received {actual!r}"]


def main() -> None:
    expected_records = json.loads(EXPECTED_PATH.read_text(encoding="utf-8"))
    results: dict[str, object] = {
        "_notice": (
            "Real outputs from local Ollama runs against fictional sample PDFs. "
            "A mismatch is not a successful field extraction."
        ),
        "model": "qwen2.5:1.5b",
        "endpoint": "http://127.0.0.1:11434/api/chat",
        "documents": {},
    }

    documents: dict[str, object] = {}
    for filename, expected in expected_records.items():
        if filename.startswith("_"):
            continue
        path = SAMPLE_DIR / filename
        preview = create_pdf_preview(path.read_bytes())
        started = time.perf_counter()
        try:
            result = extract_purchase_order(preview.text, timeout=120)
        except OllamaError as exc:
            documents[filename] = {
                "status": "error",
                "duration_seconds": round(time.perf_counter() - started, 2),
                "error": str(exc),
                "actual": None,
                "mismatches": ["Extraction did not return usable details."],
            }
            continue

        actual = result.purchase_order.model_dump(mode="json")
        mismatches = _compare(expected, actual)
        documents[filename] = {
            "status": "matched" if not mismatches else "mismatch",
            "duration_seconds": round(result.processing_seconds, 2),
            "actual": actual,
            "date_review_flags": list(result.purchase_order.date_review_flags),
            "mismatches": mismatches,
        }
        print(
            f"{filename}: {documents[filename]['status']}, "
            f"{result.processing_seconds:.2f}s, {len(mismatches)} mismatch(es)"
        )

    results["documents"] = documents
    RESULTS_PATH.write_text(
        json.dumps(results, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    print(f"Recorded local results in {RESULTS_PATH}")


if __name__ == "__main__":
    main()
