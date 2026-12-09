"""Normalize uploaded photos; never serve original untrusted file bytes."""

from io import BytesIO
from PIL import Image, ImageOps

MAX_UPLOAD = 5 * 1024 * 1024


def normalize(data):
    if not data or len(data) > MAX_UPLOAD:
        raise ValueError("Размер фото — до 5 МБ")
    try:
        with Image.open(BytesIO(data)) as original:
            if (
                original.format not in ("JPEG", "PNG", "WEBP")
                or original.width * original.height > 20_000_000
            ):
                raise ValueError("Допустимы JPG, PNG и WebP до 20 мегапикселей")
            photo = ImageOps.fit(
                ImageOps.exif_transpose(original).convert("RGB"), (384, 384)
            )
            stream = BytesIO()
            photo.save(stream, format="JPEG", quality=88)
            return stream.getvalue()
    except (OSError, Image.DecompressionBombError) as exc:
        raise ValueError("Не удалось прочитать изображение") from exc
