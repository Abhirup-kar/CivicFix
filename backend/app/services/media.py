"""Image validation, EXIF/GPS stripping, perceptual hashing, and pixel blur redaction."""

from dataclasses import dataclass
import hashlib
from io import BytesIO
from typing import Iterable

from fastapi import UploadFile
from PIL import Image, ImageFilter, ImageOps, UnidentifiedImageError

from app.core.config import Settings
from app.core.errors import AppError
from app.core.security import sign_media_token
from app.models.entities import Media

ALLOWED_FORMATS = {"JPEG", "PNG", "WEBP"}
CHUNK_SIZE = 64 * 1024


@dataclass(frozen=True)
class SanitizedImage:
    """Result of validating, stripping metadata, and creating thumbnail."""

    clean_bytes: bytes
    thumb_bytes: bytes
    sha256: str
    phash: str
    width: int
    height: int
    content_type: str = "image/jpeg"


async def read_upload_bounded(upload_file: UploadFile, max_bytes: int) -> bytes:
    """Read an uploaded file in bounded chunks, rejecting oversized files with 413."""
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = await upload_file.read(CHUNK_SIZE)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise AppError(
                413,
                "FILE_TOO_LARGE",
                f"Uploaded image exceeds maximum allowed size ({max_bytes // (1024 * 1024)} MB).",
            )
        chunks.append(chunk)
    data = b"".join(chunks)
    if not data:
        raise AppError(422, "EMPTY_FILE", "Uploaded image file is empty.")
    return data


def compute_dhash(im: Image.Image, hash_size: int = 8) -> str:
    """Compute 64-bit difference perceptual hash (16 hex chars) for near-duplicate checks."""
    gray = im.convert("L").resize((hash_size + 1, hash_size), Image.Resampling.LANCZOS)
    pixels = gray.tobytes()
    bits = 0
    for row in range(hash_size):
        row_start = row * (hash_size + 1)
        for col in range(hash_size):
            left = pixels[row_start + col]
            right = pixels[row_start + col + 1]
            bits = (bits << 1) | (1 if left > right else 0)
    return f"{bits:016x}"


def phash_similarity(h1: str | None, h2: str | None) -> float | None:
    """Return similarity in [0, 1] between two 64-bit hex dhash strings."""
    if not h1 or not h2 or len(h1) != len(h2):
        return None
    try:
        xor = int(h1, 16) ^ int(h2, 16)
    except ValueError:
        return None
    hamming = xor.bit_count()
    return max(0.0, 1.0 - (hamming / 64.0))


def sanitize_image(
    raw: bytes,
    max_bytes: int = 8 * 1024 * 1024,
    max_pixels: int = 20_000_000,
) -> SanitizedImage:
    """Validate format/dimensions, strip all EXIF/GPS metadata, and re-encode JPEG."""
    if len(raw) > max_bytes:
        raise AppError(413, "FILE_TOO_LARGE", "Uploaded image exceeds maximum allowed size.")

    prev_max_pixels = Image.MAX_IMAGE_PIXELS
    Image.MAX_IMAGE_PIXELS = max_pixels
    try:
        with Image.open(BytesIO(raw)) as im:
            if im.format not in ALLOWED_FORMATS:
                raise AppError(
                    422,
                    "UNSUPPORTED_IMAGE",
                    "Only valid JPEG, PNG, or WEBP images are accepted.",
                )
            if im.width <= 0 or im.height <= 0 or (im.width * im.height) > max_pixels:
                raise AppError(
                    422,
                    "IMAGE_DIMENSIONS_EXCEEDED",
                    "Image dimensions exceed safe decoding limits.",
                )
            transposed = ImageOps.exif_transpose(im).convert("RGB")
            transposed.thumbnail((1600, 1600), Image.Resampling.LANCZOS)

            # Copy pixels onto a fresh RGB canvas so all EXIF/XMP/GPS tags are stripped.
            clean = Image.new("RGB", transposed.size)
            clean.paste(transposed)

            out = BytesIO()
            clean.save(out, format="JPEG", quality=85, optimize=True)
            clean_bytes = out.getvalue()

            thumb_img = clean.copy()
            thumb_img.thumbnail((360, 360), Image.Resampling.LANCZOS)
            thumb_out = BytesIO()
            thumb_img.save(thumb_out, format="JPEG", quality=80)
            thumb_bytes = thumb_out.getvalue()

            return SanitizedImage(
                clean_bytes=clean_bytes,
                thumb_bytes=thumb_bytes,
                sha256=hashlib.sha256(clean_bytes).hexdigest(),
                phash=compute_dhash(clean),
                width=clean.width,
                height=clean.height,
            )
    except AppError:
        raise
    except Image.DecompressionBombError as exc:
        raise AppError(
            422, "IMAGE_DECOMPRESSION_BOMB", "Image pixel count exceeds safe limit."
        ) from exc
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise AppError(
            422, "INVALID_IMAGE", "Uploaded file is not a valid readable image."
        ) from exc
    finally:
        Image.MAX_IMAGE_PIXELS = prev_max_pixels


def apply_redaction_blur(
    image_bytes: bytes, boxes: Iterable[dict[str, float]]
) -> tuple[bytes, bytes, list[dict[str, float]]]:
    """Blur normalized [0..1] regions (x, y, width, height) for face/plate privacy redaction."""
    validated_boxes: list[dict[str, float]] = []
    with Image.open(BytesIO(image_bytes)) as im:
        base = im.convert("RGB")
        w, h = base.size

        for box in boxes:
            x = float(box.get("x", -1))
            y = float(box.get("y", -1))
            bw = float(box.get("width", -1))
            bh = float(box.get("height", -1))
            if not (
                0.0 <= x <= 1.0
                and 0.0 <= y <= 1.0
                and 0.0 < bw <= 1.0
                and 0.0 < bh <= 1.0
            ):
                raise AppError(
                    422,
                    "INVALID_REDACTION_BOX",
                    "Redaction boxes must have normalized coordinates in [0, 1].",
                )
            x0 = max(0, min(w - 1, int(round(x * w))))
            y0 = max(0, min(h - 1, int(round(y * h))))
            x1 = max(x0 + 1, min(w, int(round((x + bw) * w))))
            y1 = max(y0 + 1, min(h, int(round((y + bh) * h))))
            region = base.crop((x0, y0, x1, y1)).filter(ImageFilter.GaussianBlur(radius=22))
            base.paste(region, (x0, y0))
            validated_boxes.append(
                {
                    "x": round(x, 4),
                    "y": round(y, 4),
                    "width": round(bw, 4),
                    "height": round(bh, 4),
                }
            )

        out = BytesIO()
        base.save(out, format="JPEG", quality=85)
        redacted_bytes = out.getvalue()

        thumb = base.copy()
        thumb.thumbnail((360, 360), Image.Resampling.LANCZOS)
        thumb_out = BytesIO()
        thumb.save(thumb_out, format="JPEG", quality=80)
        return redacted_bytes, thumb_out.getvalue(), validated_boxes


def build_signed_media_url(
    media: Media,
    subject: str,
    settings: Settings,
    variant: str = "full",
) -> str:
    """Return short-lived signed API media URL (never exposing storage object keys)."""
    token = sign_media_token(
        media_id=str(media.id),
        variant=variant,
        subject=subject,
        secret=settings.media_signing_secret,
        ttl_seconds=settings.media_url_ttl_seconds,
    )
    return f"/api/v1/media/{media.id}?variant={variant}&token={token}"
