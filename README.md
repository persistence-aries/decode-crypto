# ora_raw_decode

Decode a hex string produced by Oracle UTL_RAW.CAST_TO_RAW() + RAWTOHEX() back to original text. This converts bytes to text using a specified character encoding. It is not cryptography.

## Features
- Default to UTF-8 (Oracle AL32UTF8)
- `--encoding` to choose Python codec (e.g., `big5`, `cp950`, `gbk`, `shift_jis`)
- `--nls` to use common Oracle NLS charsets mapped to Python codecs:
  - AL32UTF8 → utf-8
  - UTF8 → utf-8
  - ZHT16BIG5 → big5
  - ZHT16MSWIN950 → cp950
  - ZHS16GBK → gbk
  - JA16SJIS → shift_jis
  If both `--encoding` and `--nls` are provided, `--encoding` takes precedence.
- Input sources (priority): positional hex > `--file` > stdin
- Cleans input: removes whitespace/newlines/`0x` prefix; errors on invalid hex
- Clear error messages and non-zero exit on failure
- `--to-bytes` (print raw bytes as hex) and `--to-text` (default)
- `--strip-bom` default enabled; `--no-strip-bom` to keep BOM

## Usage
- Direct decode (UTF-8):
  `python ora_raw_decode.py 48656C6C6F20E4BDA0E5A5BD`
- Specify Oracle NLS:
  `python ora_raw_decode.py --nls ZHT16BIG5 A744A440A661`
- Read from file:
  `python ora_raw_decode.py --file encoded.hex --nls AL32UTF8`
- Pipe:
  `cat encoded.hex | python ora_raw_decode.py --encoding cp950`

## Batch Mode (Multiple Inputs)
- Sources (choose one; priority: positionals > `--file` > stdin):
  - Positionals: `python ora_raw_decode.py <HEX1> <HEX2> ...`
  - File: `--file <path>` with one HEX per line
  - Stdin: one HEX per line
- Output formats:
  - Default `--format plain`: prints decoded results, one per line
  - `--format csv`: prints rows with `index,input_hex,bytes_len,encoding,decoded,error`
  - `--format jsonl`: one JSON object per line with the same keys
- Options:
  - `--stop-on-error`: exit non-zero on the first error
  - `--output <path>`: also write results to a file (UTF-8); respects `--quiet`

## Exit Codes
- 0: success
- 1: invalid hex or decode error
- 2: file not found
- 3: other errors

## Development
- Requires Python 3.12+
- Run tests: `pytest`

## API
- `decode_rawhex(hex_str: str, encoding: str = "utf-8", strip_bom: bool = True) -> str`
  - Normalizes hex, optionally strips UTF BOM, decodes using provided codec.
