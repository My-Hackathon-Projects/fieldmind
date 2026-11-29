import json
from typing import Any

import pytest

from pipeline.config import GLOSSARY_FILE
from pipeline.data import glossary

MIN_DEFINITION_CHARS = 10
MAX_DEFINITION_CHARS = 140


def entries() -> list[dict[str, Any]]:
    data: list[dict[str, Any]] = json.loads(GLOSSARY_FILE.read_text())
    return data


def test_every_entry_has_a_term_aliases_and_a_short_definition() -> None:
    for entry in entries():
        assert set(entry) == {"term", "aliases", "definition"}, entry
        assert isinstance(entry["aliases"], list)
        assert MIN_DEFINITION_CHARS <= len(entry["definition"]) <= MAX_DEFINITION_CHARS, entry


def test_no_spelling_belongs_to_two_entries() -> None:
    spellings = [form.lower() for entry in entries() for form in [entry["term"], *entry["aliases"]]]
    assert len(spellings) == len(set(spellings))


def test_load_terms_reads_the_glossary_in_order() -> None:
    assert glossary.load_terms() == [entry["term"] for entry in entries()]


def test_summarize_keeps_short_snippets() -> None:
    long = "x" * (glossary.SNIPPET_CHARS + 50)
    [hit] = glossary.summarize([{"title": "T", "url": "https://example.org", "content": long}])
    assert hit == {"title": "T", "url": "https://example.org",
                   "snippet": "x" * glossary.SNIPPET_CHARS}


class FakeClient:
    def search(self, query: str, *, max_results: int) -> dict[str, Any]:
        return {"results": [{"title": query, "url": "https://example.org", "content": "def"}]
                * max_results}


def test_collect_searches_every_term() -> None:
    terms = ["RIH", "kick"]
    found = glossary.collect(FakeClient(), terms)
    assert list(found) == terms
    assert all(len(hits) == glossary.RESULTS_PER_TERM for hits in found.values())


def test_missing_key_fails_with_a_clear_message(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(glossary, "load_dotenv", lambda *_args, **_kwargs: False)
    monkeypatch.delenv("TAVILY_API_KEY", raising=False)
    with pytest.raises(SystemExit, match="TAVILY_API_KEY is not set"):
        glossary.main()
