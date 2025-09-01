import argparse
import sys
import re
import json
from typing import Optional, List, Dict, Any, Tuple
from io import StringIO
import csv


# Oracle NLS charset to Python codec mapping (case-insensitive keys)
NLS_TO_CODEC = {
    "AL32UTF8": "utf-8",
    "UTF8": "utf-8",
    "ZHT16BIG5": "big5",
    "ZHT16MSWIN950": "cp950",
    "ZHS16GBK": "gbk",
    "JA16SJIS": "shift_jis",
}


def map_nls_to_encoding(nls: Optional[str]) -> Optional[str]:
    if not nls:
        return None
    key = nls.strip().upper()
    return NLS_TO_CODEC.get(key)


def normalize_hex_input(s: str) -> str:
    if s is None:
        return ""
    # Remove whitespace, newlines, and optional 0x/0X prefixes anywhere
    s = s.replace("0x", "").replace("0X", "")
    # Keep only hex digits
    cleaned = re.sub(r"[^0-9A-Fa-f]", "", s)
    # Validate only hex digits remained
    if cleaned and not re.fullmatch(r"[0-9A-Fa-f]+", cleaned):
        raise ValueError("invalid hex input")
    if len(cleaned) % 2 == 1:
        raise ValueError("invalid hex input: odd length")
    return cleaned


def strip_bom_if_present(b: bytes) -> bytes:
    # UTF-8 BOM
    if b.startswith(b"\xEF\xBB\xBF"):
        return b[3:]
    # UTF-16 LE/BE
    if b.startswith(b"\xFF\xFE") or b.startswith(b"\xFE\xFF"):
        return b[2:]
    # UTF-32 LE/BE
    if b.startswith(b"\xFF\xFE\x00\x00") or b.startswith(b"\x00\x00\xFE\xFF"):
        return b[4:]
    return b


def hex_to_bytes(hex_str: str) -> bytes:
    if not hex_str:
        return b""
    try:
        return bytes.fromhex(hex_str)
    except ValueError as e:
        raise ValueError("invalid hex input") from e


def decode_rawhex(hex_str: str, encoding: str = "utf-8", strip_bom: bool = True) -> str:
    """Decode a RAWTOHEX hex string back to text using the given encoding.

    Args:
        hex_str: The hex string, may contain whitespace/newlines/0x prefix.
        encoding: Python codec name (e.g., 'utf-8', 'big5', 'cp950', 'gbk', 'shift_jis').
        strip_bom: If True, remove UTF BOMs before decoding.

    Returns:
        Decoded text as str.
    """
    cleaned = normalize_hex_input(hex_str)
    b = hex_to_bytes(cleaned)
    if strip_bom:
        b = strip_bom_if_present(b)
    return b.decode(encoding, errors="strict")


def bytes_from_rawhex(hex_str: str) -> bytes:
    """Return raw bytes represented by the hex string (after normalization)."""
    cleaned = normalize_hex_input(hex_str)
    return hex_to_bytes(cleaned)


def collect_inputs(positionals: Optional[List[str]], file_path: Optional[str]) -> Tuple[List[str], str]:
    """Collect input entries according to priority.

    Returns a tuple of (inputs, source), where source is one of 'args', 'file', 'stdin'.
    Each input is a raw string possibly containing spaces or prefixes; one entry per item/line.
    """
    # Priority: positionals > --file > stdin
    if positionals and len(positionals) > 0:
        return positionals, "args"
    if file_path:
        with open(file_path, "r", encoding="utf-8") as f:
            lines = [line.rstrip("\n\r") for line in f]
        return lines, "file"
    if not sys.stdin.isatty():
        lines = [line.rstrip("\n\r") for line in sys.stdin]
        return lines, "stdin"
    raise SystemExit("No input provided. Use positional HEX, --file, or pipe via stdin.")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="ora_raw_decode",
        description=(
            "Decode Oracle UTL_RAW.CAST_TO_RAW + RAWTOHEX-encoded hex back to text. "
            "This is bytes-to-text decoding, not cryptography."
        ),
    )

    p.add_argument(
        "hex",
        nargs="*",
        help="Hex input(s). May include spaces and 0x. If omitted, use --file or stdin (one entry per line).",
    )
    p.add_argument("--file", "-f", dest="file", help="Read hex input from file.")

    enc = p.add_argument_group("Encoding")
    enc.add_argument("--encoding", "-e", help="Python codec (e.g., utf-8, big5, cp950, gbk, shift_jis).")
    enc.add_argument("--nls", help="Oracle NLS charset (e.g., AL32UTF8, ZHT16BIG5, ZHT16MSWIN950, ZHS16GBK, JA16SJIS).")

    bom = p.add_mutually_exclusive_group()
    bom.add_argument("--strip-bom", dest="strip_bom", action="store_true", help="Strip UTF BOM if present (default).")
    bom.add_argument("--no-strip-bom", dest="strip_bom", action="store_false", help="Do not strip BOM before decoding.")
    p.set_defaults(strip_bom=True)

    out = p.add_mutually_exclusive_group()
    out.add_argument("--to-text", dest="to_text", action="store_true", help="Output decoded text (default).")
    out.add_argument("--to-bytes", dest="to_text", action="store_false", help="Output raw bytes as hex (single input only).")
    p.set_defaults(to_text=True)

    p.add_argument("--format", choices=["plain", "csv", "jsonl"], default="plain", help="Output format for multiple inputs.")
    p.add_argument("--stop-on-error", action="store_true", help="Stop at first error with non-zero exit.")
    p.add_argument("--output", "-o", help="Write results to file (UTF-8). Also prints to stdout unless --quiet.")

    p.add_argument("--quiet", "-q", action="store_true", help="Quiet mode: suppress stdout (still writes --output).")
    p.add_argument("--verbose", "-v", action="store_true", help="Verbose mode: print additional info.")

    return p


def resolve_encoding(args: argparse.Namespace) -> str:
    if args.encoding:
        return args.encoding
    mapped = map_nls_to_encoding(args.nls) if args.nls else None
    if mapped:
        return mapped
    return "utf-8"


def process_entry(raw: str, encoding: str, strip_bom: bool) -> Dict[str, Any]:
    """Process a single entry and return a record with fields for reporting.

    Fields: index (to be set by caller), input_hex, bytes_len, encoding, decoded, error
    """
    record: Dict[str, Any] = {
        "index": None,
        "input_hex": None,
        "bytes_len": None,
        "encoding": encoding,
        "decoded": None,
        "error": None,
    }
    try:
        cleaned = normalize_hex_input(raw)
        record["input_hex"] = cleaned.upper()
        b = hex_to_bytes(cleaned)
        b2 = strip_bom_if_present(b) if strip_bom else b
        record["bytes_len"] = len(b2)
        text = b2.decode(encoding, errors="strict")
        record["decoded"] = text
    except Exception as e:
        record["error"] = str(e)
    return record


def format_record_csv(rec: Dict[str, Any]) -> str:
    buf = StringIO()
    writer = csv.writer(buf)
    writer.writerow([
        rec.get("index"),
        rec.get("input_hex"),
        rec.get("bytes_len"),
        rec.get("encoding"),
        rec.get("decoded"),
        rec.get("error"),
    ])
    return buf.getvalue().rstrip("\n")


def format_record_jsonl(rec: Dict[str, Any]) -> str:
    return json.dumps(
        {
            "index": rec.get("index"),
            "input_hex": rec.get("input_hex"),
            "bytes_len": rec.get("bytes_len"),
            "encoding": rec.get("encoding"),
            "decoded": rec.get("decoded"),
            "error": rec.get("error"),
        },
        ensure_ascii=False,
    )


def main(argv=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        inputs, source = collect_inputs(args.hex, args.file)
        encoding = resolve_encoding(args)

        # Guard: --to-bytes only supported for a single input in plain format
        if not args.to_text and (len(inputs) != 1 or args.format != "plain"):
            raise SystemExit("--to-bytes is only supported for a single input in plain format.")

        # Single-input fast path without formatting: preserve previous behavior (no newline)
        if len(inputs) == 1 and args.format == "plain":
            raw_input = inputs[0]
            if args.to_text:
                text = decode_rawhex(raw_input, encoding=encoding, strip_bom=args.strip_bom)
                if not args.quiet:
                    print(text, end="")
                if args.output:
                    with open(args.output, "w", encoding="utf-8", newline="") as f:
                        f.write(text)
                return 0
            else:
                b = bytes_from_rawhex(raw_input)
                if args.strip_bom:
                    b = strip_bom_if_present(b)
                out_hex = b.hex()
                if not args.quiet:
                    print(out_hex, end="")
                if args.output:
                    with open(args.output, "w", encoding="utf-8", newline="") as f:
                        f.write(out_hex)
                return 0

        # Batch mode or formatted output
        records: List[Dict[str, Any]] = []
        exit_code = 0
        for idx, raw in enumerate(inputs, start=1):
            rec = process_entry(raw, encoding=encoding, strip_bom=args.strip_bom)
            rec["index"] = idx
            records.append(rec)
            if rec["error"] is not None:
                print(f"Error at index {idx}: {rec['error']}", file=sys.stderr)
                if args.stop_on_error:
                    exit_code = 1
                    # If stopping on error, truncate following processing
                    break

        # Format output lines
        lines: List[str] = []
        if args.format == "plain":
            for rec in records:
                if rec["error"] is None and rec.get("decoded") is not None:
                    lines.append(rec["decoded"])
                else:
                    # Skip errors in plain mode (still reported to stderr above)
                    continue
        elif args.format == "csv":
            for rec in records:
                lines.append(format_record_csv(rec))
        elif args.format == "jsonl":
            for rec in records:
                lines.append(format_record_jsonl(rec))

        output_text = "\n".join(lines)

        # Write to stdout unless quiet
        if not args.quiet and output_text:
            print(output_text, end="\n" if args.format != "plain" or len(lines) > 1 else "")

        # Write to file if requested
        if args.output:
            with open(args.output, "w", encoding="utf-8", newline="") as f:
                f.write(output_text)
                if output_text and (args.format != "plain" or len(lines) > 1):
                    # Ensure trailing newline for multi-line outputs
                    if not output_text.endswith("\n"):
                        f.write("\n")

        return exit_code
    except ValueError as ve:
        print(f"ValueError: {ve}", file=sys.stderr)
        return 1
    except FileNotFoundError as fe:
        print(f"File not found: {fe}", file=sys.stderr)
        return 2
    except SystemExit as se:
        # Re-raise SystemExit to honor argparse or our own usage errors
        raise
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(main())
