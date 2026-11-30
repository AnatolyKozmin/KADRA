import io
import math
import subprocess
from contextlib import closing

from PIL import Image, ImageOps
import pypdfium2 as pdfium
from pypdfium2 import raw as pdfium_raw


SCAN_DPI = 300
MAX_PDF_RENDER_SIDE = 4000
MAX_PHOTO_PIXELS = 25_000_000
MIN_TEXT_LAYER_LETTERS = 24
TESSERACT_SETUP = "Для распознавания сканов установите Tesseract и языковые данные rus, eng и osd."


def recognize(image):
    if image.has_transparency_data:
        rgba = image.convert("RGBA")
        background = Image.new("RGBA", rgba.size, "white")
        image = Image.alpha_composite(background, rgba)
    with io.BytesIO() as buffer:
        image.convert("L").save(buffer, format="PNG")
        try:
            result = subprocess.run(
                ["tesseract", "stdin", "stdout", "-l", "rus+eng", "--psm", "1", "--dpi", str(SCAN_DPI)],
                input=buffer.getvalue(), capture_output=True, timeout=60,
            )
        except FileNotFoundError:
            raise ValueError(TESSERACT_SETUP) from None
        except subprocess.TimeoutExpired:
            raise ValueError("Распознавание страницы заняло слишком много времени. Загрузите более чёткую копию.") from None
    if b"Error opening data file" in result.stderr or b"Failed loading language" in result.stderr:
        raise ValueError(TESSERACT_SETUP)
    if result.returncode:
        raise ValueError("Не удалось распознать изображение. Загрузите более чёткую копию.")
    return result.stdout.decode("utf-8").strip()


def extract_image(data):
    try:
        with Image.open(io.BytesIO(data), formats=["JPEG", "PNG"]) as image:
            if image.width * image.height > MAX_PHOTO_PIXELS:
                raise ValueError("Поддерживаются JPEG и PNG до 25 мегапикселей.")
            return recognize(ImageOps.exif_transpose(image))
    except Image.DecompressionBombError:
        raise ValueError("Поддерживаются JPEG и PNG до 25 мегапикселей.") from None


def extract_pdf_page(page):
    with closing(page.get_textpage()) as text_page:
        text = text_page.get_text_bounded().strip()
    letters = sum(character.isalpha() for character in text)
    if letters >= MIN_TEXT_LAYER_LETTERS:
        return text, False

    # A scan can have a short native footer or page number on top of the image.
    object_filter = [pdfium_raw.FPDF_PAGEOBJ_IMAGE] if text else None
    if next(page.get_objects(filter=object_filter), None) is None:
        return text, False

    width, height = page.get_size()
    longest_side = max(width, height)
    if not all(math.isfinite(side) and side > 0 for side in (width, height)):
        raise ValueError("Некорректный размер страницы PDF.")
    scale = min(SCAN_DPI / 72, MAX_PDF_RENDER_SIDE / longest_side)
    with closing(page.render(scale=scale, grayscale=True)) as bitmap:
        with bitmap.to_pil() as image:
            recognized = recognize(image)
    if sum(character.isalnum() for character in recognized) > sum(character.isalnum() for character in text):
        return recognized, False
    return text, True


def extract_pdf(data):
    pages = []
    unreadable_pages = []
    with pdfium.PdfDocument(data) as document:
        if len(document) > 60:
            raise ValueError("Максимум 60 страниц.")
        for index in range(len(document)):
            with closing(document[index]) as page:
                text, unreadable = extract_pdf_page(page)
            pages.append(text)
            if unreadable:
                unreadable_pages.append(index + 1)
    return pages, unreadable_pages
