"""A colour profile of our own for Display P3, the colours phones record in.

A cleaned image never keeps the profile it came with: a profile has room for
words, and a brand's own software would read it. Without one, a phone's P3
photo is shown as sRGB, a little dull. So a P3 photo is given this profile in
place of its own, the same bytes for every image.

The file's own profile is only searched for its name, never read as a profile,
so nothing a creator uploads reaches a colour-management library.
"""

import struct

NAME = "Display P3"


def says_p3(profile: bytes | None) -> bool:
    """Whether an image's own profile names itself Display P3, in either of the
    two spellings of text a profile may use."""
    return profile is not None and (
        NAME.encode("ascii") in profile or NAME.encode("utf-16-be") in profile
    )


def _numbers(*values: float) -> bytes:
    """The format's fixed-point numbers: sixteen bits either side of the point."""
    return b"".join(struct.pack(">i", round(value * 65536)) for value in values)


# From P3's own white, D65, to the format's, D50 (Bradford).
_WHITE_MOVED = (
    *(1.04788, 0.02292, -0.05022),
    *(0.02959, 0.99048, -0.01707),
    *(-0.00925, 0.01508, 0.75168),
)


def _text(value: str) -> bytes:
    words = value.encode("utf-16-be")
    return (
        b"mluc" + struct.pack(">4xII2s2sII", 1, 12, b"en", b"US", len(words), 28) + words
    )


def _build() -> bytes:
    """An ICC version 4 display profile: P3's three primaries, adapted to the
    format's D50 white, and sRGB's brightness curve, which P3 shares."""
    # y = (a*x + b)**g from d up, and c*x below: IEC 61966-2-1.
    curve = b"para" + struct.pack(">4xHxx", 3)
    curve += _numbers(2.4, 1 / 1.055, 0.055 / 1.055, 1 / 12.92, 0.04045)
    tags = {
        b"desc": _text(NAME),
        b"cprt": _text("No copyright, use freely"),
        b"wtpt": b"XYZ \0\0\0\0" + _numbers(0.9642, 1.0, 0.8249),
        b"chad": b"sf32\0\0\0\0" + _numbers(*_WHITE_MOVED),
        b"rXYZ": b"XYZ \0\0\0\0" + _numbers(0.51512, 0.2412, -0.00105),
        b"gXYZ": b"XYZ \0\0\0\0" + _numbers(0.29198, 0.69225, 0.04189),
        b"bXYZ": b"XYZ \0\0\0\0" + _numbers(0.1571, 0.06657, 0.78407),
        b"rTRC": curve,
        b"gTRC": curve,
        b"bTRC": curve,
    }
    table, data = b"", b""
    start = 128 + 4 + 12 * len(tags)
    for tag, value in tags.items():
        table += tag + struct.pack(">II", start + len(data), len(value))
        data += value + b"\0" * (-len(value) % 4)
    header = struct.pack(
        ">I4xI4s4s4s6H4s28x12s48x",
        start + len(data),
        0x04000000,
        b"mntr",
        b"RGB ",
        b"XYZ ",
        *(2026, 12, 31, 0, 0, 0),
        b"acsp",
        _numbers(0.9642, 1.0, 0.8249),
    )
    return header + struct.pack(">I", len(tags)) + table + data


PROFILE = _build()
