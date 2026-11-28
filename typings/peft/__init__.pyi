from pathlib import Path
from typing import Self

from transformers import PreTrainedModel

class PeftModel:
    @classmethod
    def from_pretrained(cls, model: PreTrainedModel, model_id: str | Path) -> Self: ...
    def merge_and_unload(self) -> PreTrainedModel: ...
