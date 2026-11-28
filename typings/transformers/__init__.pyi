from pathlib import Path

from torch import dtype

class PretrainedConfig:
    architectures: list[str]

class PreTrainedModel:
    def save_pretrained(self, save_directory: str | Path, *,
                        safe_serialization: bool = ...) -> None: ...

class PreTrainedTokenizerBase:
    def save_pretrained(self, save_directory: str | Path) -> tuple[str, ...]: ...

class AutoConfig:
    @classmethod
    def from_pretrained(cls, name: str | Path, *,
                        revision: str | None = ...) -> PretrainedConfig: ...

class AutoModelForCausalLM:
    @classmethod
    def from_pretrained(cls, name: str | Path, *, dtype: dtype = ...,
                        revision: str | None = ...) -> PreTrainedModel: ...

class AutoModelForImageTextToText:
    @classmethod
    def from_pretrained(cls, name: str | Path, *, dtype: dtype = ...,
                        revision: str | None = ...) -> PreTrainedModel: ...

class AutoTokenizer:
    @classmethod
    def from_pretrained(cls, name: str | Path, *,
                        revision: str | None = ...) -> PreTrainedTokenizerBase: ...
