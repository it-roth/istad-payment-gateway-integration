def tlv(tag: str, value: str) -> str:
    if len(tag) != 2 or not tag.isdigit():
        raise ValueError("TLV tag must contain exactly two digits")
    if not value.isascii():
        raise ValueError("KHQR TLV values must use ASCII characters")
    if len(value) > 99:
        raise ValueError("TLV value exceeds the two-digit length limit")
    return f"{tag}{len(value):02d}{value}"


def crc(text: str) -> str:
    value = 0xFFFF
    for byte in text.encode("ascii"):
        value ^= byte << 8
        for _ in range(8):
            if value & 0x8000:
                value = (value << 1) ^ 0x1021
            else:
                value <<= 1
            value &= 0xFFFF
    return f"{value:04X}"
