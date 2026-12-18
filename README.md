# mbox-attachments

Extract attachments from large Gmail / Google Takeout `.mbox` files.

- Streams the file line by line, so memory use is about the size of the largest single email, not the mbox. Fine for multi-GB exports.
- Standard library only (Python 3.8+).
- Writes a `manifest.csv` describing every attachment found.
- A malformed email is logged and skipped; it never aborts the run.

## Getting your mbox

Use [Google Takeout](https://takeout.google.com), select only Gmail, and download the `.mbox` file.

## Usage

```bash
# run directly
python src/mbox_attachments/extract.py All-mail.mbox

# or install and use the CLI
pip install .
mbox-attachments All-mail.mbox
```

```bash
mbox-attachments All-mail.mbox --list                       # dry run, manifest only
mbox-attachments All-mail.mbox -o out --organize month --dedupe
mbox-attachments All-mail.mbox --ext pdf,docx --min-size 20KB
mbox-attachments All-mail.mbox --from invoices@ --date-prefix
```

## Options

| Option | Description |
| --- | --- |
| `-o, --output DIR` | Output directory (default `./attachments`) |
| `--organize flat\|year\|month\|sender` | Subfolder layout (default `flat`) |
| `--ext pdf,jpg` | Only these extensions |
| `--exclude-ext ics,vcf` | Skip these extensions |
| `--min-size 20KB` / `--max-size 50MB` | Size filters (a min of ~20KB skips signature logos) |
| `--from TEXT` | Only emails whose sender contains this text |
| `--skip-inline` | Skip inline (embedded) images |
| `--dedupe` | Skip byte-identical duplicates (SHA-256) |
| `--date-prefix` | Prefix filenames with `YYYY-MM-DD` |
| `--list` | Dry run: write the manifest only, save no files |

Run `--list` first on a big export to see what is in there before writing to disk.

## Manifest

`manifest.csv` columns: `message_no, date, from, subject, original_filename, saved_as, mime_type, size_bytes, sha256`.

## Development

```bash
python -m unittest discover -s tests
```

See [docs/how-it-works.md](docs/how-it-works.md) for the design notes.

## License

MIT
