import sys
import subprocess
from pathlib import Path

import pytest

import ora_raw_decode as ordc


def run_cli(args, stdin_str=None):
    cmd = [sys.executable, str(Path(__file__).resolve().parent.parent / "ora_raw_decode.py"), *args]
    return subprocess.run(
        cmd,
        input=stdin_str,
        text=True,
        capture_output=True,
        check=False,
    )


def test_utf8_basic():
    s = "Hello, 你好"
    hex_str = s.encode("utf-8").hex()
    out = ordc.decode_rawhex(hex_str, encoding="utf-8", strip_bom=True)
    assert out == s


def test_normalization_with_spaces_newlines_prefix():
    s = "Hi"  # 48 69
    hex_raw = s.encode("utf-8").hex()
    spaced = "0x" + " ".join([hex_raw[i:i+2] for i in range(0, len(hex_raw), 2)]) + "\n"
    out = ordc.decode_rawhex(spaced)
    assert out == s


def test_invalid_hex_and_odd_length_errors():
    with pytest.raises(ValueError):
        ordc.decode_rawhex("GG")
    with pytest.raises(ValueError):
        ordc.decode_rawhex("ABC")


def test_empty_string_ok():
    assert ordc.decode_rawhex("") == ""


@pytest.mark.parametrize("codec", ["big5", "cp950"])
def test_big5_cp950_roundtrip(codec):
    s = "中文繁體"
    b = s.encode(codec, errors="strict")
    hex_str = b.hex()
    out = ordc.decode_rawhex(hex_str, encoding=codec)
    assert out == s


def test_gbk_roundtrip():
    s = "中文简体"
    b = s.encode("gbk", errors="strict")
    hex_str = b.hex()
    out = ordc.decode_rawhex(hex_str, encoding="gbk")
    assert out == s


def test_sjis_roundtrip():
    s = "こんにちは世界"
    b = s.encode("shift_jis", errors="strict")
    hex_str = b.hex()
    out = ordc.decode_rawhex(hex_str, encoding="shift_jis")
    assert out == s


def test_bom_handling_utf8():
    s = "Hello"
    b = b"\xEF\xBB\xBF" + s.encode("utf-8")
    out_strip = ordc.decode_rawhex(b.hex(), encoding="utf-8", strip_bom=True)
    out_keep = ordc.decode_rawhex(b.hex(), encoding="utf-8", strip_bom=False)
    assert out_strip == s
    assert out_keep.startswith("\ufeff") and out_keep[1:] == s


def test_nls_mapping_and_cli_precedence(tmp_path):
    # If both --encoding and --nls, encoding takes precedence.
    s = "中文"
    b = s.encode("cp950")
    hex_str = b.hex()

    # Provide conflicting nls to ensure --encoding wins
    res = run_cli(["--encoding", "cp950", "--nls", "AL32UTF8", hex_str])
    assert res.returncode == 0
    assert res.stdout == s

    # Test NLS only
    res2 = run_cli(["--nls", "ZHT16MSWIN950", hex_str])
    assert res2.returncode == 0
    assert res2.stdout == s


def test_cli_sources_priority(tmp_path):
    s = "Pipe"
    hex_from_pipe = s.encode().hex()
    fp = tmp_path / "hex.txt"
    fp.write_text("4869\n")  # "Hi" from file

    # Positional > --file > stdin
    res = run_cli(["--file", str(fp), "48656c6c6f"], stdin_str=hex_from_pipe)
    assert res.returncode == 0
    assert res.stdout == "Hello"

    # If no positional, use file
    res2 = run_cli(["--file", str(fp)], stdin_str=hex_from_pipe)
    assert res2.returncode == 0
    assert res2.stdout == "Hi"

    # If neither positional nor file, use stdin
    res3 = run_cli([], stdin_str=hex_from_pipe)
    assert res3.returncode == 0
    assert res3.stdout == s


def test_batch_positionals_plain():
    hello = "48656c6c6f"
    nihao = "e4bda0e5a5bd"
    exclam = "21"
    res = run_cli([hello, nihao, exclam])
    assert res.returncode == 0
    # Expect three lines: Hello, 你好, !
    lines = res.stdout.splitlines()
    assert lines == ["Hello", "你好", "!"]


def test_batch_file_jsonl_with_error(tmp_path):
    # Prepare file: valid, invalid, valid
    lines = ["48656c6c6f", "GG", "21"]
    fp = tmp_path / "batch.txt"
    fp.write_text("\n".join(lines), encoding="utf-8")

    res = run_cli(["--file", str(fp), "--format", "jsonl"])
    assert res.returncode == 0
    out_lines = res.stdout.strip().splitlines()
    assert len(out_lines) == 3
    import json as _json
    objs = [_json.loads(x) for x in out_lines]
    assert objs[0]["decoded"] == "Hello"
    assert objs[0]["error"] is None
    assert isinstance(objs[1]["error"], str) and objs[1]["error"]
    assert objs[2]["decoded"] == "!"


def test_batch_csv_stop_on_error(tmp_path):
    # Inputs: first ok, second invalid -> stop
    first = "21"  # !
    bad = "ABC"  # odd length
    res = run_cli([first, bad, "4869", "--format", "csv", "--stop-on-error"])
    assert res.returncode == 1
    out_lines = [ln for ln in res.stdout.splitlines() if ln.strip()]
    # Should include first OK row and second error row, then stop
    assert len(out_lines) == 2
    import csv as _csv, io as _io
    row1 = next(_csv.reader(_io.StringIO(out_lines[0])))
    row2 = next(_csv.reader(_io.StringIO(out_lines[1])))
    # CSV columns: index,input_hex,bytes_len,encoding,decoded,error
    assert row1[4] == "!" and row1[5] == ""
    assert row2[5] != ""


def test_output_file_and_quiet(tmp_path):
    out_fp = tmp_path / "out.txt"
    res = run_cli(["48656c6c6f", "776f726c64", "--output", str(out_fp), "--quiet"])
    assert res.returncode == 0
    assert res.stdout == ""
    content = out_fp.read_text(encoding="utf-8").splitlines()
    assert content == ["Hello", "world"]
