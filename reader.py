"""Locate the visible EVRIMA coordinates and read them with local Windows OCR."""
import asyncio
import re
from typing import NamedTuple

from PySide6.QtCore import QObject, QRectF, QRunnable, QThreadPool, Qt, Signal
from PySide6.QtGui import QImage

from navigation import Point, parse_location


class Discovery(NamedTuple):
    point: Point
    # Relative to the game strip supplied to this worker, not the desktop.
    region: tuple[float, float, float, float]


# Distinguish a visible but unreadable character panel from ordinary gameplay.
PANEL_ONLY = object()
_HEADING = re.compile(r'\b(?:asset\s*)?l[o0]cati[o0]n\b', re.I)
_LAT = re.compile(r'\blat(?:itude)?\b', re.I)
_LONG = re.compile(r'\bl[o0]ng?(?:itude)?\b', re.I)
_ALT = re.compile(r'\ba[lic1|]t(?:itude)?\b', re.I)


def panel_visible(rows):
    text = ' '.join(line for line, _ in rows)
    return bool((_LAT.search(text) and _LONG.search(text)) or
                re.search(r'\basset\s*l[o0]cati[o0]n\b', text, re.I))


def parse_scan(lines):
    # OCR sometimes places the label and its values on consecutive lines.
    clean = [_ALT.sub('ALT', _HEADING.sub('LOCATION', s.strip())) for s in lines if s.strip()]
    if pos := parse_location(' '.join(clean), ocr=True):
        return pos
    if len(clean) < 2:
        return None
    # Retry around unrelated HUD text, never dropping a conflicting label.
    field = re.compile(r'\b(?:lat(?:itude)?|l[o0]n(?:g(?:itude)?)?|a[li1|]t(?:itude)?|[xyz]|location)\b', re.I)
    rows = [s for s in clean if field.search(s) or re.match(r'[^a-zA-Z]*\d', s)]
    if rows and len(rows) < len(clean):
        return parse_location(' '.join(rows), ocr=True)


def find_field(rows, bounds):
    """Find a compact coordinate block, rejecting unrelated stats and ambiguous matches."""
    headers = [box for s, box in rows if _HEADING.search(s)]
    values = [(s, box) for s, box in rows if re.search(r'\d', s) or _LAT.search(s) or _LONG.search(s)]
    matches = []
    labelled_crop = None
    for s, box in values:
        height = max(8, box.height())
        # Values can be one line, three labelled rows, or columns. Do not mix
        # in numbers from a different part of the character panel.
        nearby = [(t, b) for t, b in values if b != box and
                  abs(b.center().y() - box.center().y()) < 6 * height and
                  max(b.left() - box.right(), box.left() - b.right()) < 6 * height]
        nearby.sort(key=lambda v: (v[1].center() - box.center()).manhattanLength())
        block = [(s, box)]
        for count in range(min(5, len(nearby)) + 1):
            if count:
                block.append(nearby[count - 1])
            ordered = sorted(block, key=lambda v: (round((v[1].center().y() - box.center().y()) / height), v[1].x()))
            lines = [line for line, _ in ordered]
            raw = ' '.join(lines)
            labelled = _LAT.search(raw) and _LONG.search(raw)
            rect = QRectF(box)
            for _, part in block[1:]:
                rect = rect.united(part)
            headed = any(header.adjusted(-height * 5, -height * 3, height * 5, height * 5).intersects(rect)
                         for header in headers)
            # A row of numeric stats alone is not a location. For a layout
            # without Lat/Long labels, require a triple below Asset Location.
            triple = headed and len(block) == 1 and len(re.findall(r'\d+\.\d+', raw)) == 3 and raw.count(',') >= 2
            if not (labelled or triple):
                continue
            # Leave room for a sign that Windows may have missed, extra digits
            # and small shifts as the dinosaur's other stats change.
            pad = min(height, 32)
            crop = rect.adjusted(-2.2 * pad, -.42 * pad, 2.2 * pad, .48 * pad).intersected(bounds)
            pos = parse_scan(lines)
            if not pos:
                # A tiny minus sign can look like a dot at overview scale.
                # Use the labels only to frame a second read, never guess a sign.
                if labelled and labelled_crop is None and sum(c.isdigit() for c in raw) >= 6:
                    labelled_crop = crop
                continue
            priority = 2 if labelled else 1
            matches.append((priority, pos, crop))
            break
    if not matches:
        return (None, labelled_crop) if labelled_crop is not None else None
    priority, pos, crop = max(matches, key=lambda hit: hit[0])
    if any(level == priority and p.distance(pos) > 2 for level, p, _ in matches):
        return None
    return pos, crop


async def read_lines(engine, image):
    from winrt.windows.graphics.imaging import SoftwareBitmap, BitmapPixelFormat, BitmapAlphaMode
    from winrt.windows.storage.streams import Buffer

    buff = Buffer(image.sizeInBytes())
    buff.length = image.sizeInBytes()
    memoryview(buff)[:] = image.constBits()
    bitmap = SoftwareBitmap(BitmapPixelFormat.BGRA8, image.width(), image.height(), BitmapAlphaMode.IGNORE)
    try:
        bitmap.copy_from_buffer(buff)
        result = await engine.recognize_async(bitmap)
        lines = []
        for line in result.lines:
            rect = QRectF()
            words = []
            for word in line.words:
                # The altitude column sits beside Lat on the current Tab panel.
                # Leave it out of the learned box, even if it was read as "AR:".
                if (words and _LAT.search(words[0]) and not _LONG.search(line.text)
                        and re.match(r'(?i)^a[a-z1|]{1,4}[:.]', word.text)):
                    break
                box = word.bounding_rect
                rect = rect.united(QRectF(box.x, box.y, box.width, box.height))
                words.append(word.text)
            if not rect.isEmpty():
                lines.append((' '.join(words), rect))
        return lines
    finally:
        bitmap.close()


async def read_crop(engine, image, limit):
    factor = min(3, limit / max(image.width(), image.height()))
    scaled = image.scaledToWidth(int(image.width() * factor), Qt.SmoothTransformation)
    # Windows OCR prefers dark text on a bright background for small HUD fonts.
    scaled = scaled.convertToFormat(QImage.Format_RGB32)
    fallback = None
    for _ in range(2):
        scaled.invertPixels()
        rows = await read_lines(engine, scaled)
        pos = parse_scan([line for line, _ in rows])
        if pos:
            return pos
        if panel_visible(rows):
            fallback = PANEL_ONLY
    return fallback


async def recognize(image, discover=False):
    import winrt.windows.foundation.collections  # register the WinRT collection projections
    from winrt.windows.media.ocr import OcrEngine

    engine = OcrEngine.try_create_from_user_profile_languages()
    if not engine:
        raise RuntimeError('No Windows OCR language installed')
    limit = OcrEngine.max_image_dimension
    if not discover:
        return await read_crop(engine, image, limit)

    # The initial scan is wider than subsequent reads. Use native pixels on
    # ultrawide displays and enlarge small HUDs before finding word bounds.
    width = min(limit, max(image.width(), min(2304, image.width() * 2)))
    strip = image.scaledToWidth(width, Qt.SmoothTransformation).convertToFormat(QImage.Format_RGB32)
    fallback = None
    for _ in range(2):
        strip.invertPixels()
        rows = await read_lines(engine, strip)
        if panel_visible(rows):
            fallback = PANEL_ONLY
        field = find_field(rows, QRectF(strip.rect()))
        if field:
            pos, r = field
            region = (r.x() / strip.width(), r.y() / strip.height(),
                      r.width() / strip.width(), r.height() / strip.height())
            # Re-read just the values at higher magnification. This also
            # catches negative signs lost in the first, wider recognition.
            scale = image.width() / strip.width()
            area = QRectF(r.topLeft() * scale, r.size() * scale).toAlignedRect().intersected(image.rect())
            refined = await read_crop(engine, image.copy(area), limit)
            if refined is PANEL_ONLY:
                fallback, refined = PANEL_ONLY, None
            if refined or pos:
                return Discovery(refined or pos, region)
    return fallback


class _Read(QRunnable):
    def __init__(self, image, done, tag, discover):
        super().__init__()
        self.image, self.done, self.tag = image, done, tag
        self.discover = discover

    def run(self):
        try:
            from winrt.runtime import init_apartment, uninit_apartment, MTA
            init_apartment(MTA)
            try:
                location = asyncio.run(recognize(self.image, self.discover))
            finally:
                uninit_apartment()
            self.done.emit(self.tag, location, '')
        except Exception as exc:
            self.done.emit(self.tag, None, f'{type(exc).__name__}: {exc}')


class Reader(QObject):
    result = Signal(object, object, str)

    def __init__(self):
        super().__init__()
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(1)

    def submit(self, image, tag, *, discover=False):
        if not image.isNull():
            self.pool.start(_Read(image, self.result, tag, discover))
