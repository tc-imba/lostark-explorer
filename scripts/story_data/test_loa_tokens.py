"""Tests for shared LOA binary token helpers."""

import unittest

from scripts.story_data.loa_tokens import BinaryCursor, scan_length_prefixed_ascii


class LoaTokenTests(unittest.TestCase):
    def test_cursor_rejects_out_of_bounds_reads(self):
        cursor = BinaryCursor(b"\x01\x00\x00\x00")
        self.assertEqual(1, cursor.read_u32(0))
        with self.assertRaises(ValueError):
            cursor.read_u32(1)

    def test_scanner_returns_offset_text_and_payload_end(self):
        data = b"\x00" * 8 + (8).to_bytes(4, "little") + b"CEFToken"
        self.assertEqual(
            [{"offset": 8, "length": 8, "text": "CEFToken", "endOffset": 20}],
            scan_length_prefixed_ascii(data),
        )


if __name__ == "__main__":
    unittest.main()
