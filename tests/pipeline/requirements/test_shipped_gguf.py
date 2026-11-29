"""The GGUF files on this laptop are the ones distil/provenance.json traces (PROOF-3)."""

import pytest

from pipeline.config import ROOT
from pipeline.requirements.distillation import gguf_traced
from pipeline.requirements.model import Status, default_context

pytestmark = pytest.mark.models


def test_shipped_gguf_files_match_provenance() -> None:
    result = gguf_traced(default_context(ROOT))
    if result.status is Status.SKIP:
        pytest.skip(result.how)
    assert result.status is Status.PASS, result.how
