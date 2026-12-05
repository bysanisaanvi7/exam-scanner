"""Loads the predefined sample data used by the Smart Eval demo.

Nothing in here performs real OCR or AI evaluation. Every value that is
shown as "converted text" or "AI evaluation" comes from
demo_data/demo_data.json.
"""
import hashlib
import json
from pathlib import Path

DATA_FILE = Path(__file__).parent / "demo_data" / "demo_data.json"


def _load():
    try:
        with open(DATA_FILE, encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, json.JSONDecodeError):
        return {"typed": {"questions": []}, "handwritten": {"questions": []}}


def typed_sample():
    return _load().get("typed", {"questions": []})


def handwritten_sample():
    return _load().get("handwritten", {"questions": []})


def typed_results():
    """Predefined evaluation results, in question order."""
    return typed_sample().get("questions", [])


def typed_overall_feedback():
    return typed_sample().get("final", {}).get("overall_feedback", "")


def handwritten_answers():
    return handwritten_sample().get("questions", [])


def hash_stream(stream):
    """SHA-256 of an uploaded file; the stream is rewound afterwards."""
    digest = hashlib.sha256()
    for chunk in iter(lambda: stream.read(65536), b""):
        digest.update(chunk)
    stream.seek(0)
    return digest.hexdigest()


def is_handwritten_sample(filename, file_hash):
    """True if an upload is the sample handwritten sheet.

    A file matches when its SHA-256 is listed in the data file, or when its
    file name contains one of the listed name fragments.
    """
    info = handwritten_sample().get("sample_file", {})
    hashes = {value.lower() for value in info.get("sha256", [])}
    if file_hash and file_hash.lower() in hashes:
        return True
    name = (filename or "").lower()
    return any(
        fragment.lower() in name
        for fragment in info.get("filename_contains", [])
        if fragment
    )


def create_exam_samples():
    """Prefill data for the Create Exam page (no marks are invented)."""
    typed = typed_sample()
    handwritten = handwritten_sample()
    return {
        "typed": {
            "title": typed.get("exam_title", ""),
            "subject": typed.get("subject", ""),
            "total_marks": (
                typed.get("marks_per_question", 0) * len(typed_results())
            ),
            "questions": [
                {
                    "text": item["question"],
                    "marks": item["max_marks"],
                    "answer": item["model_answer"],
                }
                for item in typed_results()
            ],
        },
        "handwritten": {
            "title": handwritten.get("exam_title", ""),
            "subject": handwritten.get("subject", ""),
            "total_marks": "",
            "questions": [
                {"text": item["question"], "marks": "", "answer": ""}
                for item in handwritten_answers()
            ],
        },
    }
