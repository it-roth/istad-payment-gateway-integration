import time
from decimal import Decimal, ROUND_HALF_UP

from khqr.md5 import md5
from khqr.tlv import crc, tlv

CURRENCY = {
    "USD": "840",
    "KHR": "116",
}
MAX_BILL_NUMBER_LENGTH = 25


def generate(account_id: str, currency: str, amount: Decimal | float | int,
             bill_number: str, expires_at: int | None = None,
             merchant_name: str = "ISTAD Market"):
    amount_decimal = Decimal(str(amount))
    currency = currency.upper()
    if currency not in CURRENCY:
        raise ValueError("Currency must be KHR or USD")
    if not amount_decimal.is_finite() or amount_decimal <= 0:
        raise ValueError("Amount must be a positive finite number")
    if currency == "KHR":
        rounded_amount = amount_decimal.quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    else:
        rounded_amount = amount_decimal.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if rounded_amount <= 0:
        raise ValueError("Amount rounds to zero for the selected currency")
    if not bill_number or len(bill_number) > MAX_BILL_NUMBER_LENGTH:
        raise ValueError(f"Bill number must be 1-{MAX_BILL_NUMBER_LENGTH} characters")
    amount_value = str(rounded_amount)

    created_ms = int(time.time() * 1000)
    expired_ms = expires_at or (created_ms + (15 * 60 * 1000))
    if expired_ms <= created_ms:
        raise ValueError("KHQR expiry must be in the future")
    currency = CURRENCY[currency]
    merchant_account = tlv("00", account_id)
    additional_data = tlv("01", bill_number)
    expiry_data = tlv("00", str(created_ms)) + tlv("01", str(expired_ms))

    text = (
        tlv("00", "01")
        + tlv("01", "12")
        + tlv("29", merchant_account)
        + tlv("52", "5999")
        + tlv("53", currency)
        + tlv("54", amount_value)
        + tlv("58", "KH")
        + tlv("59", merchant_name)
        + tlv("60", "PHNOM PENH")
        + tlv("62", additional_data)
        + tlv("99", expiry_data)
        + "6304"
    )
    payload = text + crc(text)
    return payload, md5(payload), created_ms, expired_ms