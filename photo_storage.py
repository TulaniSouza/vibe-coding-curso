from dataclasses import dataclass
from io import BytesIO
import os
from pathlib import Path
from uuid import uuid4
import warnings

from PIL import Image, ImageOps

DATA_DIR = Path(__file__).resolve().parent / "data"
PUBLIC_DIR = DATA_DIR / "public"
IMAGE_DIR = PUBLIC_DIR / "images"
MAX_PHOTO_BYTES = 5 * 1024 * 1024
MAX_IMAGE_PIXELS = 20_000_000
MAX_PHOTOS_PER_PRODUCT = 5

_FORMATS = {
    "JPEG": "jpg",
    "PNG": "png",
    "WEBP": "webp",
}


@dataclass(frozen=True)
class PreparedPhoto:
    content: bytes
    formato: str
    extensao: str


@dataclass(frozen=True)
class SavedPhoto:
    caminho: str
    formato: str
    tamanho_bytes: int


def prepare_photo(content):
    if not content:
        raise ValueError("O arquivo de imagem está vazio.")
    if len(content) > MAX_PHOTO_BYTES:
        raise ValueError("Cada imagem deve ter no máximo 5 MB.")

    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(BytesIO(content)) as image:
                image_format = image.format
                width, height = image.size
                if image_format not in _FORMATS:
                    raise ValueError("Use uma imagem JPEG, PNG ou WEBP.")
                if width * height > MAX_IMAGE_PIXELS:
                    raise ValueError("A imagem excede o limite de resolução permitido.")
                if getattr(image, "n_frames", 1) != 1:
                    raise ValueError("Imagens animadas não são aceitas.")
                image.verify()

            with Image.open(BytesIO(content)) as image:
                image = ImageOps.exif_transpose(image)
                if image_format == "JPEG":
                    image = image.convert("RGB")
                elif image.mode not in ("RGB", "RGBA"):
                    keep_transparency = (
                        "A" in image.getbands() or "transparency" in image.info
                    )
                    image = image.convert("RGBA" if keep_transparency else "RGB")

                output = BytesIO()
                save_options = {"optimize": True}
                if image_format == "JPEG":
                    save_options["quality"] = 90
                elif image_format == "WEBP":
                    save_options["quality"] = 90
                image.save(output, format=image_format, **save_options)
    except (Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise ValueError("A imagem excede o limite de resolução permitido.") from exc
    except (Image.UnidentifiedImageError, OSError) as exc:
        raise ValueError("O arquivo não é uma imagem válida.") from exc

    sanitized = output.getvalue()
    if len(sanitized) > MAX_PHOTO_BYTES:
        raise ValueError("A imagem processada excede o limite de 5 MB.")
    return PreparedPhoto(sanitized, image_format, _FORMATS[image_format])


def save_photos(photos):
    IMAGE_DIR.mkdir(mode=0o755, parents=True, exist_ok=True)
    if os.name == "posix":
        IMAGE_DIR.chmod(0o755)
    saved = []
    try:
        for photo in photos:
            filename = f"{uuid4().hex}.{photo.extensao}"
            path = IMAGE_DIR / filename
            with path.open("xb") as image_file:
                saved.append(
                    SavedPhoto(
                        caminho=f"images/{filename}",
                        formato=photo.formato,
                        tamanho_bytes=len(photo.content),
                    )
                )
                image_file.write(photo.content)
            if os.name == "posix":
                path.chmod(0o644)
    except Exception:
        delete_photos(saved)
        raise
    return saved


def delete_photos(photos):
    for photo in photos:
        get_photo_path(photo.caminho).unlink(missing_ok=True)


def get_photo_path(relative_path):
    image_root = IMAGE_DIR.resolve()
    image_path = (PUBLIC_DIR / relative_path).resolve()
    if not image_path.is_relative_to(image_root):
        raise ValueError("O caminho da imagem armazenado no banco não é válido.")
    return image_path
