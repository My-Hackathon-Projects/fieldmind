"""Read a GGUF file's metadata and tensor table, and hash each tensor's data.

Format: https://github.com/ggml-org/ggml/blob/master/docs/gguf.md (version 3, little endian).
Metadata values are kept as the sha256 of their raw bytes: enough to say whether two files differ
in a key, without decoding the tokenizer arrays.
"""

import hashlib
import math
import mmap
import struct
from dataclasses import dataclass
from pathlib import Path

MAGIC = b"GGUF"
SUPPORTED_VERSION = 3
DEFAULT_ALIGNMENT = 32
ALIGNMENT_KEY = "general.alignment"
STRING_TYPE = 8
UNSIGNED_TYPES = (0, 2, 4, 10)
ARRAY_TYPE = 9
# Metadata value type id: struct format of one value.
SCALAR_FORMATS = {0: "<B", 1: "<b", 2: "<H", 3: "<h", 4: "<I", 5: "<i", 6: "<f", 7: "<?",
                  10: "<Q", 11: "<q", 12: "<d"}
# ggml tensor type id: (name, values per block, bytes per block), from ggml/src/ggml.c.
TENSOR_TYPES = {0: ("F32", 1, 4), 1: ("F16", 1, 2), 2: ("Q4_0", 32, 18), 3: ("Q4_1", 32, 20),
                6: ("Q5_0", 32, 22), 7: ("Q5_1", 32, 24), 8: ("Q8_0", 32, 34),
                12: ("Q4_K", 256, 144), 13: ("Q5_K", 256, 176), 14: ("Q6_K", 256, 210),
                30: ("BF16", 1, 2)}


@dataclass(frozen=True)
class Tensor:
    name: str
    type_name: str
    shape: tuple[int, ...]
    offset: int
    size: int


@dataclass(frozen=True)
class GgufFile:
    path: Path
    metadata: dict[str, str]
    tensors: dict[str, Tensor]
    data_start: int


@dataclass(frozen=True)
class GgufDiff:
    tensors: int
    differing_tensors: tuple[str, ...]
    only_in_first: tuple[str, ...]
    only_in_second: tuple[str, ...]
    differing_metadata: tuple[str, ...]

    @property
    def identical_weights(self) -> bool:
        return not (self.differing_tensors or self.only_in_first or self.only_in_second)


class _Reader:
    def __init__(self, buffer: mmap.mmap, path: Path) -> None:
        self._buffer = buffer
        self._path = path
        self.position = 0

    def integer(self, fmt: str) -> int:
        try:
            (value,) = struct.unpack_from(fmt, self._buffer, self.position)
        except struct.error as err:
            raise ValueError(
                f"{self._path} ends inside its header at byte {self.position}") from err
        self.position += struct.calcsize(fmt)
        return int(value)

    def count(self) -> int:
        return self.integer("<Q")

    def advance(self, length: int) -> None:
        """Move past length bytes, refusing to move past the end of the file."""
        if self.position + length > len(self._buffer):
            raise ValueError(f"{self._path}: a value of {length} bytes at byte {self.position} "
                             f"runs past the end of the file ({len(self._buffer)} bytes)")
        self.position += length

    def string(self) -> str:
        length = self.count()
        start = self.position
        self.advance(length)
        try:
            return self._buffer[start:self.position].decode("utf-8")
        except UnicodeDecodeError as err:
            raise ValueError(f"{self._path}: the string at byte {start} is not UTF-8") from err

    def alignment(self, value_type: int) -> int:
        if value_type not in UNSIGNED_TYPES:
            raise ValueError(f"{self._path}: {ALIGNMENT_KEY} has value type {value_type}, not "
                             "an unsigned integer")
        alignment = self.integer(SCALAR_FORMATS[value_type])
        if alignment <= 0:
            raise ValueError(f"{self._path}: {ALIGNMENT_KEY} is {alignment}; it must be above 0")
        return alignment

    def skip_value(self, value_type: int) -> None:
        if value_type == STRING_TYPE:
            self.advance(self.count())
        elif value_type == ARRAY_TYPE:
            item_type, items = self.integer("<I"), self.count()
            if item_type in SCALAR_FORMATS:
                self.advance(items * struct.calcsize(SCALAR_FORMATS[item_type]))
            else:
                for _ in range(items):
                    self.skip_value(item_type)
        elif value_type in SCALAR_FORMATS:
            self.advance(struct.calcsize(SCALAR_FORMATS[value_type]))
        else:
            raise ValueError(f"{self._path}: unknown metadata value type {value_type}")

    def raw(self, start: int) -> bytes:
        return bytes(self._buffer[start:self.position])


def _tensor_size(path: Path, name: str, type_id: int, shape: tuple[int, ...]) -> tuple[str, int]:
    if type_id not in TENSOR_TYPES:
        raise ValueError(f"{path}: tensor {name} has ggml type {type_id}, which this reader "
                         "does not size; add it to TENSOR_TYPES")
    type_name, block_values, block_bytes = TENSOR_TYPES[type_id]
    return type_name, math.prod(shape) // block_values * block_bytes


def read_gguf(path: Path) -> GgufFile:
    with path.open("rb") as handle, mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ) as buf:
        if buf[:len(MAGIC)] != MAGIC:
            raise ValueError(f"{path} is not a GGUF file")
        reader = _Reader(buf, path)
        reader.position = len(MAGIC)
        version = reader.integer("<I")
        if version != SUPPORTED_VERSION:
            raise ValueError(f"{path} is GGUF version {version}; only {SUPPORTED_VERSION} is read")
        tensor_count, kv_count = reader.count(), reader.count()
        metadata: dict[str, str] = {}
        alignment = DEFAULT_ALIGNMENT
        for _ in range(kv_count):
            key = reader.string()
            start = reader.position
            value_type = reader.integer("<I")
            if key == ALIGNMENT_KEY:
                alignment = reader.alignment(value_type)
            else:
                reader.skip_value(value_type)
            metadata[key] = hashlib.sha256(reader.raw(start)).hexdigest()
        infos = []
        for _ in range(tensor_count):
            name = reader.string()
            shape = tuple(reader.count() for _ in range(reader.integer("<I")))
            type_id, offset = reader.integer("<I"), reader.count()
            infos.append((name, shape, type_id, offset))
        data_start = -(-reader.position // alignment) * alignment
    tensors = {}
    for name, shape, type_id, offset in infos:
        type_name, size = _tensor_size(path, name, type_id, shape)
        tensors[name] = Tensor(name, type_name, shape, data_start + offset, size)
    return GgufFile(path, metadata, tensors, data_start)


def tensor_digests(gguf: GgufFile) -> dict[str, str]:
    """sha256 of each tensor's data bytes, by tensor name."""
    digests = {}
    with gguf.path.open("rb") as handle, mmap.mmap(handle.fileno(), 0,
                                                    access=mmap.ACCESS_READ) as buffer:
        for tensor in gguf.tensors.values():
            end = tensor.offset + tensor.size
            if end > len(buffer):
                raise ValueError(f"{gguf.path}: tensor {tensor.name} ends at byte {end}, past "
                                 f"the end of the file ({len(buffer)} bytes)")
            digests[tensor.name] = hashlib.sha256(buffer[tensor.offset:end]).hexdigest()
    return digests


def compare(first: Path, second: Path) -> GgufDiff:
    a, b = read_gguf(first), read_gguf(second)
    digests_a, digests_b = tensor_digests(a), tensor_digests(b)
    shared = sorted(digests_a.keys() & digests_b.keys())
    keys = sorted(a.metadata.keys() | b.metadata.keys())
    return GgufDiff(
        tensors=len(digests_a),
        differing_tensors=tuple(name for name in shared if digests_a[name] != digests_b[name]),
        only_in_first=tuple(sorted(digests_a.keys() - digests_b.keys())),
        only_in_second=tuple(sorted(digests_b.keys() - digests_a.keys())),
        differing_metadata=tuple(k for k in keys if a.metadata.get(k) != b.metadata.get(k)))
