#!/usr/bin/env python3
"""
Extract attachments from a (very large) Gmail / Google Takeout .mbox file.

- Streams the file line by line, so memory use is roughly the size of the
  largest single message, not the size of the mbox. Fine for multi-GB files.
- Standard library only (Python 3.8+).
- Writes a manifest.csv describing every attachment saved.

Examples
    python extract_mbox_attachments.py All-mail.mbox
    python extract_mbox_attachments.py All-mail.mbox -o ./out --organize month
    python extract_mbox_attachments.py All-mail.mbox --ext pdf,docx --min-size 20KB
    python extract_mbox_attachments.py All-mail.mbox --from invoices@ --dedupe
    python extract_mbox_attachments.py All-mail.mbox --list        # dry run
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import mimetypes
import re
import sys
import time
from datetime import datetime
from email import message_from_bytes, policy
from email.utils import parseaddr, parsedate_to_datetime
from pathlib import Path

# "From 12345@xxx Mon Jan 01 00:00:00 +0000 2018"  (Gmail)  or
# "From sender@example.com Mon Jan  1 00:00:00 2018" (classic mbox)
SEPARATOR = re.compile(rb"^From \S+\s+\w{3}\s+\w{3}\s+\d{1,2}\s+\d\d:\d\d:\d\d")
ESCAPED_FROM = re.compile(rb"^>(>*From )", re.MULTILINE)  # mboxrd un-escaping
BAD_FILENAME_CHARS = re.compile(r'[\\/:*?"<>|\x00-\x1f]')


# --------------------------------------------------------------------------
# Streaming mbox reader
# --------------------------------------------------------------------------
def iter_messages(path: Path):
    """Yield (raw_message_bytes, bytes_read_so_far) for each message."""
    buf: list[bytes] = []
    prev_blank = True
    with open(path, "rb", buffering=1024 * 1024) as f:
        for line in f:
            if prev_blank and line.startswith(b"From ") and SEPARATOR.match(line):
                if buf:
                    yield b"".join(buf), f.tell()
                buf = []
                prev_blank = False
                continue
            buf.append(line)
            prev_blank = line in (b"\n", b"\r\n")
        if buf:
            yield b"".join(buf), f.tell()


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------
def parse_size(text: str) -> int:
    m = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*([kmg]?b?)\s*", text.lower())
    if not m:
        raise argparse.ArgumentTypeError(f"bad size: {text!r} (try 500KB, 2MB)")
    mult = {"": 1, "b": 1, "k": 1024, "kb": 1024, "m": 1024**2, "mb": 1024**2,
            "g": 1024**3, "gb": 1024**3}[m.group(2)]
    return int(float(m.group(1)) * mult)


def fmt_size(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} GB"


def safe_name(name: str, fallback: str) -> str:
    name = BAD_FILENAME_CHARS.sub("_", name).strip(" .")
    if not name:
        return fallback
    # Leave room for unique_path's numeric suffix on filesystems with
    # a 255-byte component limit, even when characters span several bytes.
    if len(name) > 150 or len(name.encode("utf-8")) > 240:
        path = Path(name)
        suffix = path.suffix[:20]
        stem = path.stem[: 150 - len(suffix)]
        budget = 240 - len(suffix.encode("utf-8"))
        name = stem.encode("utf-8")[:budget].decode("utf-8", errors="ignore") + suffix
    return name


def unique_path(directory: Path, name: str) -> Path:
    path = directory / name
    if not path.exists():
        return path
    stem, suffix = path.stem, path.suffix
    n = 1
    while True:
        candidate = directory / f"{stem} ({n}){suffix}"
        if not candidate.exists():
            return candidate
        n += 1


def message_date(msg) -> datetime | None:
    try:
        return parsedate_to_datetime(str(msg.get("date", "")))
    except Exception:
        return None


def target_dir(base: Path, organize: str, dt: datetime | None, sender: str) -> Path:
    if organize == "year":
        return base / (str(dt.year) if dt else "undated")
    if organize == "month":
        return base / (f"{dt.year}" if dt else "undated") / (f"{dt.year}-{dt.month:02d}" if dt else "")
    if organize == "sender":
        return base / safe_name(sender or "unknown", "unknown")[:80]
    return base


# --------------------------------------------------------------------------
# Per-message processing
# --------------------------------------------------------------------------
def process_message(idx: int, raw: bytes, args, out_dir: Path, seen: set, writer, stats: dict):
    if b">From " in raw:
        raw = ESCAPED_FROM.sub(rb"\1", raw)

    msg = message_from_bytes(raw, policy=policy.default)
    stats["messages"] += 1

    sender_name, sender_addr = parseaddr(str(msg.get("from", "")))
    subject = str(msg.get("subject", "")).replace("\n", " ").strip()
    dt = message_date(msg)

    if args.sender and args.sender.lower() not in (sender_addr + " " + sender_name).lower():
        return

    n_in_msg = 0
    for part in msg.walk():
        if part.is_multipart():
            continue

        try:
            filename = part.get_filename()
        except Exception:
            filename = None
        disposition = part.get_content_disposition()

        if not filename and disposition != "attachment":
            continue
        if args.skip_inline and disposition == "inline":
            continue

        ctype = part.get_content_type()
        n_in_msg += 1

        if not filename:
            ext = mimetypes.guess_extension(ctype) or ".bin"
            filename = f"attachment_{idx}_{n_in_msg}{ext}"
        name = safe_name(filename, f"attachment_{idx}_{n_in_msg}.bin")

        ext = Path(name).suffix.lower().lstrip(".")
        if args.ext and ext not in args.ext:
            continue
        if args.exclude_ext and ext in args.exclude_ext:
            continue

        try:
            payload = part.get_payload(decode=True)
        except Exception:
            payload = None
        if not payload:
            continue

        size = len(payload)
        if size < args.min_size or (args.max_size and size > args.max_size):
            stats["filtered"] += 1
            continue

        digest = hashlib.sha256(payload).hexdigest()
        if args.dedupe and digest in seen:
            stats["duplicates"] += 1
            continue
        seen.add(digest)

        if args.date_prefix and dt:
            name = f"{dt:%Y-%m-%d}_{name}"

        saved = ""
        if not args.list:
            directory = target_dir(out_dir, args.organize, dt, sender_addr)
            directory.mkdir(parents=True, exist_ok=True)
            path = unique_path(directory, name)
            path.write_bytes(payload)
            saved = str(path.relative_to(out_dir))

        stats["attachments"] += 1
        stats["bytes"] += size
        writer.writerow([idx, dt.isoformat() if dt else "", sender_addr, subject,
                         filename, saved, ctype, size, digest])


# --------------------------------------------------------------------------
# Main
# --------------------------------------------------------------------------
def main() -> int:
    ap = argparse.ArgumentParser(description="Extract attachments from a Gmail .mbox file.")
    ap.add_argument("mbox", type=Path, help="path to the .mbox file")
    ap.add_argument("-o", "--output", type=Path, default=Path("attachments"),
                    help="output directory (default: ./attachments)")
    ap.add_argument("--organize", choices=["flat", "year", "month", "sender"], default="flat",
                    help="subfolder layout (default: flat)")
    ap.add_argument("--ext", type=lambda s: {e.strip().lower().lstrip(".") for e in s.split(",")},
                    help="only these extensions, e.g. pdf,jpg,docx")
    ap.add_argument("--exclude-ext", type=lambda s: {e.strip().lower().lstrip(".") for e in s.split(",")},
                    help="skip these extensions, e.g. ics,vcf")
    ap.add_argument("--min-size", type=parse_size, default=0,
                    help="skip attachments smaller than this (e.g. 20KB) - handy for signature logos")
    ap.add_argument("--max-size", type=parse_size, default=0, help="skip attachments larger than this")
    ap.add_argument("--from", dest="sender", help="only messages whose sender contains this text")
    ap.add_argument("--skip-inline", action="store_true", help="skip inline (embedded) images")
    ap.add_argument("--dedupe", action="store_true", help="skip byte-identical duplicate attachments")
    ap.add_argument("--date-prefix", action="store_true", help="prefix filenames with YYYY-MM-DD")
    ap.add_argument("--list", action="store_true", help="dry run: write manifest only, save no files")
    args = ap.parse_args()

    if not args.mbox.is_file():
        print(f"error: {args.mbox} not found", file=sys.stderr)
        return 1

    out_dir = args.output
    out_dir.mkdir(parents=True, exist_ok=True)
    total = args.mbox.stat().st_size
    stats = {"messages": 0, "attachments": 0, "bytes": 0, "duplicates": 0, "filtered": 0, "errors": 0}
    seen: set[str] = set()
    start = last_print = time.time()

    with open(out_dir / "manifest.csv", "w", newline="", encoding="utf-8") as mf:
        writer = csv.writer(mf)
        writer.writerow(["message_no", "date", "from", "subject", "original_filename",
                         "saved_as", "mime_type", "size_bytes", "sha256"])
        try:
            for idx, (raw, pos) in enumerate(iter_messages(args.mbox), start=1):
                try:
                    process_message(idx, raw, args, out_dir, seen, writer, stats)
                except Exception as exc:  # never let one bad email kill a 5GB run
                    stats["errors"] += 1
                    print(f"\nwarning: message {idx}: {exc}", file=sys.stderr)

                now = time.time()
                if now - last_print >= 1:
                    last_print = now
                    rate = pos / max(now - start, 0.001)
                    eta = (total - pos) / rate if rate else 0
                    sys.stderr.write(
                        f"\r{pos / total:6.1%}  {fmt_size(pos)}/{fmt_size(total)}  "
                        f"{stats['messages']:,} msgs  {stats['attachments']:,} attachments  "
                        f"{fmt_size(rate)}/s  ETA {int(eta // 60)}m{int(eta % 60):02d}s   ")
                    sys.stderr.flush()
                    mf.flush()
        except KeyboardInterrupt:
            print("\ninterrupted - partial results kept", file=sys.stderr)

    elapsed = time.time() - start
    verb = "found" if args.list else "saved"
    print(f"\n\nDone in {elapsed:.0f}s: {stats['messages']:,} messages scanned, "
          f"{stats['attachments']:,} attachments {verb} ({fmt_size(stats['bytes'])}).")
    if stats["duplicates"]:
        print(f"  duplicates skipped: {stats['duplicates']:,}")
    if stats["filtered"]:
        print(f"  filtered by size:   {stats['filtered']:,}")
    if stats["errors"]:
        print(f"  messages with errors: {stats['errors']:,}")
    print(f"Manifest: {out_dir / 'manifest.csv'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
