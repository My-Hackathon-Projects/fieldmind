import json
from typing import Any

import pytest

from pipeline import glossary
from pipeline.config import ROOT


def test_server_glossary_defines_every_search_term() -> None:
    terms = json.loads((ROOT / "server" / "glossary.json").read_text())
    assert set(terms) == set(glossary.TERMS)
    assert all(isinstance(d, str) and len(d) > 10 for d in terms.values())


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
    found = glossary.collect(FakeClient())
    assert set(found) == set(glossary.TERMS)
    assert all(len(hits) == glossary.RESULTS_PER_TERM for hits in found.values())


def test_missing_key_fails_with_a_clear_message(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(glossary, "load_dotenv", lambda *_args, **_kwargs: False)
    monkeypatch.delenv("TAVILY_API_KEY", raising=False)
    with pytest.raises(SystemExit, match="TAVILY_API_KEY is not set"):
        glossary.main()
