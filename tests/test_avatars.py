from io import BytesIO

import pytest
from PIL import Image

from app.avatars import normalize


def test_normalized_photo():
    original = BytesIO()
    Image.new("RGBA", (40, 80)).save(original, "PNG")
    with Image.open(BytesIO(normalize(original.getvalue()))) as image:
        assert image.size == (384, 384)
        assert image.format == "JPEG"


def test_invalid_photo():
    with pytest.raises(ValueError):
        normalize(b"<svg></svg>")
