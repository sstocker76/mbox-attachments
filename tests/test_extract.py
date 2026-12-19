import csv
import mailbox
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from email.message import EmailMessage
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "src" / "mbox_attachments" / "extract.py"


def build_mbox(path):
    mb = mailbox.mbox(str(path))
    for i in range(3):
        m = EmailMessage()
        m["From"] = f"Alice <alice{i}@example.com>"
        m["To"] = "me@example.com"
        m["Subject"] = f"Test {i}"
        m["Date"] = f"Mon, 0{i + 1} Jan 2018 10:00:00 +0000"
        m.set_content("hello\nFrom the team\n")
        m.add_attachment(b"%PDF-fake" * 100, maintype="application", subtype="pdf",
                         filename=f"invoice{i % 2}.pdf")
        mb.add(m)
    mb.flush()


class ExtractTests(unittest.TestCase):
    def run_cli(self, *args):
        return subprocess.run([sys.executable, "-I", str(SCRIPT), *args],
                              capture_output=True, text=True, check=True)

    def test_extracts_and_organises(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            build_mbox(tmp / "t.mbox")
            self.run_cli(str(tmp / "t.mbox"), "-o", str(tmp / "out"), "--organize", "month")
            self.assertTrue(list((tmp / "out" / "2018" / "2018-01").glob("*.pdf")))
            self.assertEqual(len(list((tmp / "out").rglob("*.pdf"))), 3)

    def test_long_utf8_filenames_keep_both_attachments(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            msg = EmailMessage()
            msg.set_content("hello")
            for payload in (b"first", b"second"):
                msg.add_attachment(payload, maintype="application", subtype="pdf",
                                   filename="日" * 100 + ".pdf")
            with closing(mailbox.mbox(str(tmp / "t.mbox"))) as mb:
                mb.add(msg)
            self.run_cli(str(tmp / "t.mbox"), "-o", str(tmp / "out"))
            files = list((tmp / "out").glob("*.pdf"))
            self.assertCountEqual([p.read_bytes() for p in files], [b"first", b"second"])
            for path in files:
                self.assertLessEqual(len(path.name.encode("utf-8")), 255)

    def test_dedupe(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            build_mbox(tmp / "t.mbox")
            self.run_cli(str(tmp / "t.mbox"), "-o", str(tmp / "out"), "--dedupe")
            self.assertEqual(len(list((tmp / "out").glob("*.pdf"))), 1)

    def test_list_mode_saves_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            build_mbox(tmp / "t.mbox")
            self.run_cli(str(tmp / "t.mbox"), "-o", str(tmp / "out"), "--list")
            self.assertEqual(list((tmp / "out").glob("*.pdf")), [])
            rows = list(csv.DictReader(open(tmp / "out" / "manifest.csv")))
            self.assertEqual(len(rows), 3)


if __name__ == "__main__":
    unittest.main()
