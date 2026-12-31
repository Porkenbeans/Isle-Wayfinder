"""Small shared drawing vocabulary for the two map surfaces and controls."""
from functools import lru_cache

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPen, QPixmap, QPolygonF
from PySide6.QtSvg import QSvgRenderer

MINT = '#9aebbf'
AMBER = '#ffc477'
INK = '#0a181e'
WHITE = '#ecf3ec'
MUTED = '#9bb3b3'
MONO = 'Consolas'
FONT = 'Segoe UI'
PATHS = {
    'region': 'M2 19L9 5L16 19ZM12 11L15 7L22 19H16M6 13L9 11L12 13',
    'drop': 'M12 2C10 6 5 11 5 15A7 7 0 0 0 19 15C19 11 14 6 12 2ZM9 15Q9 18 12 18',
    'landmark': 'M4 21H20M6 21V10H18V21M4 10V6H20V10ZM9 6V3M15 6V3M10 21V16H14V21',
    'road': 'M3 21L8 3M21 21L16 3M12 21V17M12 12V10M12 6V4',
    'shield': 'M12 2L20 5V11Q20 18 12 22Q4 18 4 11V5ZM9 12L11 14L16 9',
    'migration': 'M2 16H16L12 20M16 16L12 12M7 8H22L18 4M22 8L18 12',
    'zone': 'M12 2L21 7V17L12 22L3 17V7ZM12 8L16 10V14L12 16L8 14V10Z',
    'leaf': 'M20 3C18 7 3 2 5 15Q6 19 10 19C19 20 21 11 20 3ZM3 22L15 10',
    'paw': 'M12 11C9 11 3 18 6 20Q8 21 12 20Q16 21 18 20C21 18 15 11 12 11ZM5 10A1.5 2 0 1 1 2 10A1.5 2 0 1 1 5 10ZM10 6A1.5 2.3 0 1 1 7 6A1.5 2.3 0 1 1 10 6ZM17 6A1.5 2.3 0 1 1 14 6A1.5 2.3 0 1 1 17 6ZM22 10A1.5 2 0 1 1 19 10A1.5 2 0 1 1 22 10Z',
    'trail': 'M8 6A3 3 0 1 1 2 6A3 3 0 1 1 8 6ZM8 6H16Q22 6 22 10Q22 14 16 14H8Q3 14 3 17.5Q3 21 8 21H16M20 21H21',
    'pin': 'M20 10C20 16 12 22 12 22S4 16 4 10A8 8 0 0 1 20 10ZM15 10A3 3 0 1 1 9 10A3 3 0 1 1 15 10Z',
    'flag': 'M5 22V3C11 0 14 6 21 3V14C14 17 11 11 5 14',
    'locate': 'M20 12A8 8 0 1 1 4 12A8 8 0 1 1 20 12ZM12 1V6M12 18V23M1 12H6M18 12H23M14 12A2 2 0 1 1 10 12A2 2 0 1 1 14 12Z',
    'mini': 'M22 12A10 10 0 1 1 2 12A10 10 0 1 1 22 12ZM15.5 7.5L13 14L7 16.5L10 10Z',
    'fit': 'M3 9V3H9M15 3H21V9M21 15V21H15M9 21H3V15M8 12H16M12 8V16',
    'plus': 'M5 12H19M12 5V19', 'minus': 'M5 12H19', 'close': 'M6 6L18 18M6 18L18 6',
    'search': 'M17 10A7 7 0 1 1 3 10A7 7 0 1 1 17 10ZM15 15L21 21',
    'layers': 'M2 8L12 3L22 8L12 13ZM2 12L12 17L22 12M2 16L12 21L22 16',
    'clipboard': 'M9 5H5V22H19V5H15M9 3H15V7H9ZM9 12H15M9 16H13',
    'settings': 'M3 6H7M13 6H21M3 18H13M19 18H21M13 6A3 3 0 1 1 7 6A3 3 0 1 1 13 6ZM19 18A3 3 0 1 1 13 18A3 3 0 1 1 19 18Z',
    'scan': 'M3 8V4H8M16 4H21V8M21 16V20H16M8 20H3V16M2 12H22',
    'back': 'M4 12L11 5M4 12L11 19M4 12H21',
    'hide': 'M4 7L12 15L20 7',
}


@lru_cache(maxsize=100)
def glyph(key, color=WHITE, size=18):
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
           f'<path d="{PATHS[key]}" stroke="{color}" stroke-width="1.85" stroke-linejoin="round" '
           'stroke-linecap="round" fill="none"/></svg>')
    pixmap = QPixmap(size * 2, size * 2)
    pixmap.fill(Qt.transparent)
    with QPainter(pixmap) as painter:
        QSvgRenderer(svg.encode()).render(painter)
    pixmap.setDevicePixelRatio(2)
    return pixmap


def icon_button(button, key, color=WHITE, size=18):
    button.setIcon(QIcon(glyph(key, color, size)))
    button.setIconSize(QSize(size, size))


@lru_cache(maxsize=60)
def font(size, bold=False, space=0, mono=False):
    f = QFont(MONO if mono else FONT)
    f.setPixelSize(size)
    if bold:
        f.setWeight(QFont.Bold if bold == 2 else QFont.DemiBold)
    if space:
        f.setLetterSpacing(QFont.AbsoluteSpacing, space)
    return f


def tint(code, alpha):
    c = QColor(code)
    c.setAlpha(alpha)
    return c


def text(p, rect, label, color, face, align=Qt.AlignCenter):
    p.setFont(face)
    p.setPen(QColor(color))
    p.drawText(rect, align, label)


def compass(p, centre, radius, mini=False):
    p.save()
    p.translate(centre)
    p.setBrush(Qt.NoBrush)
    p.setPen(QPen(tint('#b6d2cd', 100), 1))
    p.drawEllipse(QPointF(), radius, radius)
    for i in range(72):
        major = not i % 9
        length = (9 if major else 5 if not i % 3 else 2) if mini else (5 if major else 2)
        p.setPen(QPen(tint(MINT if not i else '#d5e2d5', 215 if major else 106), 1.5 if major else 1))
        p.drawLine(QPointF(0, -radius), QPointF(0, -radius + length))
        p.rotate(5)
    for i, letter in enumerate('NESW'):
        p.save()
        p.rotate(i * 90)
        p.translate(0, -radius - 8 if mini else -radius - 11)
        p.rotate(-i * 90)
        text(p, QRectF(-8, -9, 16, 18), letter, MINT if not i else '#b3c5c7', font(12 if not i else 10, 2))
        p.restore()
    if not mini:
        p.setPen(Qt.NoPen)
        for col in [MINT, '#6c898c']:
            p.setBrush(QColor(col))
            p.drawPolygon(QPolygonF([QPointF(0, -radius + 3), QPointF(6, 4), QPointF(0, 1), QPointF(-6, 4)]))
            p.rotate(180)
    p.restore()
