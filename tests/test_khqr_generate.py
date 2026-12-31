import unittest
from decimal import Decimal

from khqr.generate import generate
from khqr.md5 import md5
from khqr.tlv import crc


class KhqrGenerateTests(unittest.TestCase):
    def test_md5_matches_reference_for_padding_boundaries_and_full_qr(self):
        import hashlib

        qr, digest, _, _ = generate("merchant@bank", "USD", Decimal("0.50"), "ORDER-123")
        for text in ["", "abc", *("a" * n for n in (55, 56, 63, 64, 120)), qr]:
            with self.subTest(length=len(text)):
                self.assertEqual(md5(text), hashlib.md5(text.encode()).hexdigest())
        self.assertEqual(digest, md5(qr))

    def test_merchant_account_template_contains_account_id(self):
        account_id = "merchant@aclb"
        qr, _, _, _ = generate(
            account_id,
            "USD",
            Decimal("0.50"),
            "ORDER-123",
        )

        self.assertIn("29170013merchant@aclb", qr)
        self.assertTrue(qr.endswith("6304" + crc(qr[:-4])))

    def test_bill_number_cannot_exceed_khqr_limit(self):
        with self.assertRaisesRegex(ValueError, "Bill number"):
            generate(
                "merchant@aclb",
                "USD",
                Decimal("0.50"),
                "ORDER-" + "x" * 20,
            )

    def test_payload_fields_are_in_ascending_order(self):
        qr, _, _, _ = generate(
            "merchant@aclb",
            "USD",
            Decimal("0.50"),
            "ORDER-123",
        )

        tags = []
        offset = 0
        while offset < len(qr):
            tag = qr[offset:offset + 2]
            length = int(qr[offset + 2:offset + 4])
            tags.append(tag)
            offset += 4 + length

        self.assertEqual(
            tags,
            ["00", "01", "29", "52", "53", "54", "58", "59", "60", "62", "99", "63"],
        )
