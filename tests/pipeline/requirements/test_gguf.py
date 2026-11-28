import hashlib
import struct
from collections.abc import Callable
from pathlib import Path

import pytest

from pipeline.requirements.gguf import compare, read_gguf, tensor_digests

WriteGguf = Callable[[Path, dict[str, str], dict[str, bytes]], Path]
TENSORS = {"token_embd.weight": b"\x00" * 16, "blk.0.attn_q.weight": b"\x01" * 8}
UNKNOWN_TYPE = 99
# More than the padding after the last tensor, so its data is cut.
TRUNCATED_BYTES = 40


def test_reads_metadata_and_tensor_table(tmp_path: Path, write_gguf: WriteGguf) -> None:
    gguf = read_gguf(write_gguf(tmp_path / "m.gguf", {"general.name": "m"}, TENSORS))

    assert {"general.alignment", "tokenizer.ggml.tokens", "general.name"} <= gguf.metadata.keys()
    assert gguf.tensors["token_embd.weight"].shape == (4,)
    assert gguf.tensors["token_embd.weight"].type_name == "F32"
    assert gguf.tensors["blk.0.attn_q.weight"].size == len(TENSORS["blk.0.attn_q.weight"])
    assert gguf.data_start % 32 == 0


def test_tensor_digests_hash_each_tensor_data(tmp_path: Path, write_gguf: WriteGguf) -> None:
    digests = tensor_digests(read_gguf(write_gguf(tmp_path / "m.gguf", {}, TENSORS)))

    assert digests == {name: hashlib.sha256(data).hexdigest() for name, data in TENSORS.items()}


def test_compare_finds_the_changed_tensor(tmp_path: Path, write_gguf: WriteGguf) -> None:
    first = write_gguf(tmp_path / "a.gguf", {"general.name": "a"}, TENSORS)
    second = write_gguf(tmp_path / "b.gguf", {"general.name": "a"},
                        {**TENSORS, "blk.0.attn_q.weight": b"\x02" * 8})

    diff = compare(first, second)

    assert diff.tensors == len(TENSORS)
    assert diff.differing_tensors == ("blk.0.attn_q.weight",)
    assert not diff.differing_metadata
    assert not diff.identical_weights


def test_compare_tells_metadata_from_weights(tmp_path: Path, write_gguf: WriteGguf) -> None:
    diff = compare(write_gguf(tmp_path / "a.gguf", {"general.name": "a"}, TENSORS),
                   write_gguf(tmp_path / "b.gguf", {"general.name": "b"}, TENSORS))

    assert diff.identical_weights
    assert diff.differing_metadata == ("general.name",)


def test_compare_lists_tensors_only_in_one_file(tmp_path: Path, write_gguf: WriteGguf) -> None:
    extra = {**TENSORS, "output.weight": b"\x05" * 4}

    diff = compare(write_gguf(tmp_path / "a.gguf", {}, TENSORS),
                   write_gguf(tmp_path / "b.gguf", {}, extra))

    assert diff.only_in_second == ("output.weight",)
    assert not diff.identical_weights


def test_refuses_a_file_that_is_not_gguf(tmp_path: Path) -> None:
    path = tmp_path / "x.gguf"
    path.write_bytes(b"NOPE" + bytes(32))

    with pytest.raises(ValueError, match="not a GGUF file"):
        read_gguf(path)


def test_refuses_another_gguf_version(tmp_path: Path) -> None:
    path = tmp_path / "v2.gguf"
    path.write_bytes(b"GGUF" + struct.pack("<IQQ", 2, 0, 0))

    with pytest.raises(ValueError, match="version 2"):
        read_gguf(path)


def test_refuses_a_tensor_type_it_cannot_size(tmp_path: Path,
                                               gguf_of: Callable[..., bytes]) -> None:
    path = tmp_path / "q.gguf"
    path.write_bytes(gguf_of({}, TENSORS, tensor_type=UNKNOWN_TYPE))

    with pytest.raises(ValueError, match="ggml type 99"):
        read_gguf(path)


def test_refuses_a_truncated_file(tmp_path: Path, write_gguf: WriteGguf) -> None:
    path = write_gguf(tmp_path / "t.gguf", {}, TENSORS)
    path.write_bytes(path.read_bytes()[:-TRUNCATED_BYTES])

    with pytest.raises(ValueError, match="past the end of the file"):
        tensor_digests(read_gguf(path))


def _key(text: bytes) -> bytes:
    return struct.pack("<Q", len(text)) + text


def _one_value(key: bytes, value: bytes) -> bytes:
    return b"GGUF" + struct.pack("<IQQ", 3, 0, 1) + key + value


MALFORMED = {
    "alignment of 0": (_one_value(_key(b"general.alignment"), struct.pack("<II", 4, 0)),
                       "must be above 0"),
    "alignment as a string": (_one_value(_key(b"general.alignment"),
                                         struct.pack("<I", 8) + _key(b"x")),
                              "not an unsigned integer"),
    "signed alignment": (_one_value(_key(b"general.alignment"), struct.pack("<Ii", 5, 32)),
                         "not an unsigned integer"),
    "string past the end": (_one_value(_key(b"k"), struct.pack("<IQ", 8, 10**6)),
                            "runs past the end of the file"),
    "key past the end": (b"GGUF" + struct.pack("<IQQQ", 3, 0, 1, 10**9),
                         "runs past the end of the file"),
    "array past the end": (_one_value(_key(b"k"), struct.pack("<IIQ", 9, 4, 10**9)),
                           "runs past the end of the file"),
    "key not UTF-8": (_one_value(_key(b"\xff\xfe"), struct.pack("<II", 4, 1)), "not UTF-8"),
}


@pytest.mark.parametrize("case", MALFORMED, ids=str)
def test_malformed_headers_are_refused_with_a_reason(tmp_path: Path, case: str) -> None:
    data, reason = MALFORMED[case]
    path = tmp_path / "bad.gguf"
    path.write_bytes(data)

    with pytest.raises(ValueError, match=reason):
        read_gguf(path)
