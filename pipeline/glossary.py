"""Build time only: collect public definitions of drilling abbreviations with Tavily.

Run: python -m pipeline.glossary   (or: make glossary; needs TAVILY_API_KEY in .env and internet)
Writes data/glossary_raw.json. A person then writes server/glossary.json from it.
Tavily never runs while the app runs.
"""

import json
import os
from typing import Any, Protocol

from dotenv import load_dotenv

from pipeline.config import DATA_DIR, ROOT

TERMS = ["POOH", "RIH", "TIH", "BHA", "MU", "LD", "LOT", "FIT", "WOW", "BOP",
         "overpull", "lost circulation", "kick", "stuck pipe", "bottoms up"]
RESULTS_PER_TERM = 3
SNIPPET_CHARS = 400


class SearchClient(Protocol):
    def search(self, query: str, *, max_results: int) -> dict[str, Any]: ...


def query(term: str) -> str:
    return f'"{term}" meaning drilling daily report abbreviation'


def summarize(results: list[dict[str, Any]]) -> list[dict[str, str]]:
    return [{"title": r.get("title", ""), "url": r.get("url", ""),
             "snippet": str(r.get("content", ""))[:SNIPPET_CHARS]} for r in results]


def collect(client: SearchClient) -> dict[str, list[dict[str, str]]]:
    return {term: summarize(client.search(query(term), max_results=RESULTS_PER_TERM)["results"])
            for term in TERMS}


def main() -> None:
    load_dotenv(ROOT / ".env")
    key = os.environ.get("TAVILY_API_KEY")
    if not key:
        raise SystemExit("TAVILY_API_KEY is not set in .env; add it to build the glossary")
    # Imported here: tavily is a build-only dependency (make install-build), not needed by tests.
    from tavily import TavilyClient

    out = DATA_DIR / "glossary_raw.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(collect(TavilyClient(api_key=key)), indent=2) + "\n")
    print(f"wrote {out}; now write server/glossary.json by hand from it")


if __name__ == "__main__":
    main()
