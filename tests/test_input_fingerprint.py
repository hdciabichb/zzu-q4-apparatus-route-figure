import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import input_fingerprint


class FingerprintTests(unittest.TestCase):
    def test_order_independent_and_content_sensitive(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "b.txt").write_text("B", encoding="utf-8")
            (root / "a.txt").write_text("A", encoding="utf-8")
            first = input_fingerprint.fingerprint(root)
            second = input_fingerprint.fingerprint(root)
            self.assertEqual(first["input_sha256"], second["input_sha256"])
            (root / "a.txt").write_text("changed", encoding="utf-8")
            third = input_fingerprint.fingerprint(root)
            self.assertNotEqual(first["input_sha256"], third["input_sha256"])

    def test_symlink_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / "target.txt"
            target.write_text("x", encoding="utf-8")
            link = root / "link.txt"
            try:
                link.symlink_to(target)
            except (OSError, NotImplementedError) as exc:
                self.skipTest(f"symlinks unavailable on this platform: {exc}")
            with self.assertRaises(ValueError):
                input_fingerprint.fingerprint(root)


if __name__ == "__main__":
    unittest.main()
