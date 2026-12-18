# How it works

## Streaming

The mbox is opened in binary mode and read line by line. Lines are buffered until the next message separator, then the complete message is handed to the parser and the buffer is discarded. Peak memory is therefore roughly the size of the largest single message.

A separator is a line matching `From <addr> <weekday> <month> <day> <hh:mm:ss>` that follows a blank line. Gmail Takeout uses the mboxrd variant, where body lines beginning with `From ` are escaped as `>From `; these are un-escaped before parsing.

## Parsing

Each message is parsed with the standard library `email` package (`policy.default`), and `msg.walk()` visits every MIME part, including nested multiparts. A part counts as an attachment if it has a filename or a `Content-Disposition: attachment`. Transfer encodings (base64, quoted-printable) and RFC 2047 / RFC 2231 filenames are decoded by the library.

## Output

- Filenames are sanitised (illegal characters, length) and made unique with ` (1)`, ` (2)` suffixes.
- `--dedupe` keeps a set of SHA-256 digests in memory (32 bytes per unique attachment).
- Every attachment is recorded in `manifest.csv`, flushed about once a second, so partial results survive Ctrl+C.

## Limitations

- Very large attachments (hundreds of MB) are held in memory while their message is processed.
- Messages are numbered in file order, not by Gmail ID.
