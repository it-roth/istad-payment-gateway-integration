"""RFC 1321 digest of the finished KHQR payload for the Bakong lookup API."""
import math
import struct


_MASK = 0xFFFFFFFF
_CONSTANTS = tuple(int(abs(math.sin(i)) * 2**32) for i in range(1, 65))
_SHIFTS = (
    (7, 12, 17, 22),
    (5, 9, 14, 20),
    (4, 11, 16, 23),
    (6, 10, 15, 21),
)


def md5(text: str) -> str:
    data = bytearray(text.encode("utf-8"))
    bit_length = len(data) * 8
    data.append(0x80)
    data.extend(bytes((56 - len(data)) % 64))
    data.extend(struct.pack("<Q", bit_length % 2**64))

    state = (0x67452301, 0xEFCDAB89, 0x98BADCFE, 0x10325476)
    for words in struct.iter_unpack("<16I", data):
        a, b, c, d = state
        for i in range(64):
            if i < 16:
                mixed, index = (b & c) | (~b & d), i
            elif i < 32:
                mixed, index = (d & b) | (~d & c), (5 * i + 1) % 16
            elif i < 48:
                mixed, index = b ^ c ^ d, (3 * i + 5) % 16
            else:
                mixed, index = c ^ (b | ~d), (7 * i) % 16
            value = (a + mixed + words[index] + _CONSTANTS[i]) & _MASK
            shift = _SHIFTS[i // 16][i % 4]
            rotated = (value << shift) | (value >> (32 - shift))
            a, b, c, d = d, (b + rotated) & _MASK, b, c
        state = tuple((old + new) & _MASK for old, new in zip(state, (a, b, c, d)))
    return struct.pack("<4I", *state).hex()
