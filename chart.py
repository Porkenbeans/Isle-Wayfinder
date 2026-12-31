"""North-up rendering and navigation for the atlas and the click-through HUD."""
import math
import time

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (QColor, QFontMetrics, QImage, QPainter, QPainterPath,
                           QPen, QPolygonF, QRadialGradient)
from PySide6.QtWidgets import QWidget, QToolTip

from art import AMBER, INK, MINT, WHITE, compass, font, glyph, text, tint
from navigation import ASSETS, LAYERS, Atlas, Point, course, metres, age


class View:
    def __init__(self, rect, centre, scale):
        self.rect, self.centre, self.scale = rect, centre, scale
        self.origin = rect.center()

    def xy(self, point):
        return self.origin + QPointF((point[1] - self.centre.lon) * self.scale,
                                     (point[0] - self.centre.lat) * self.scale)

    def world(self, xy):
        delta = (xy - self.origin) / self.scale
        return Point(self.centre.lat + delta.y(), self.centre.lon + delta.x())


def badge(p, xy, key, colour, r=9):
    p.setPen(QPen(QColor(colour), 1.05))
    p.setBrush(tint('#0a1a1b', 235))
    p.drawEllipse(xy, r, r)
    icon = glyph(key, colour, r + 3)
    p.drawPixmap(xy - QPointF((r + 3) / 2, (r + 3) / 2), icon)


def player(p, xy, stale):
    color = '#c2cecb' if stale else MINT
    p.setPen(QPen(tint(color, 180), 1.5, Qt.DashLine if stale else Qt.SolidLine))
    p.setBrush(tint(color, 58))
    p.drawEllipse(xy, 18, 18)
    p.setBrush(QColor('#0f3028'))
    p.setPen(QPen(QColor('#f3ffef'), 2))
    p.drawEllipse(xy, 9, 9)
    p.setBrush(QColor(color))
    p.setPen(Qt.NoPen)
    p.drawEllipse(xy, 5.5, 5.5)


def labelled(p, xy, label, face, colour, outline=3):
    # Outlines preserve legibility over both bright beaches and dark canopies.
    path = QPainterPath()
    path.addText(0, 0, face, label)
    path.translate(xy - path.boundingRect().center())
    p.setBrush(QColor(colour))
    p.strokePath(path, QPen(tint('#051315', 213), outline, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.fillPath(path, QColor(colour))


class Cartography(Atlas):
    def __init__(self, nav):
        super().__init__()
        self.nav = nav
        self.images = []
        for filename in ('terrain.webp', 'rivers.webp'):
            image = QImage(str(ASSETS / filename))
            if image.isNull():
                raise RuntimeError(f'Cannot open {filename}. Rebuild the offline assets.')
            if image.hasAlphaChannel():
                image = image.convertToFormat(QImage.Format_ARGB32_Premultiplied)
            self.images.append([image.scaledToWidth(w, Qt.SmoothTransformation) for w in (1024, 1950)] + [image])
        self.store = {layer: [p for p in self.places if p.layer == layer] for layer in LAYERS}

    def render(self, p, v, mini=False):
        layers = self.nav.prefs['layers']
        p.fillRect(v.rect, QColor(INK))
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform | QPainter.TextAntialiasing)
        destination = QRectF(v.xy(self.nw), v.xy(self.se))
        visible = destination.intersected(v.rect)
        for i, images in enumerate(self.images):
            if i and 'water' not in layers:
                break
            image = next((im for im in images if im.width() >= destination.width() * .85), images[-1])
            part = visible.translated(-destination.topLeft())
            kx, ky = image.width() / destination.width(), image.height() / destination.height()
            p.drawImage(visible, image, QRectF(part.x() * kx, part.y() * ky, part.width() * kx, part.height() * ky))
        if mini and not self.nav.position:
            # At island scale a collection of HUD badges would obscure the chart.
            self.navigation(p, v, True)
            return []
        if not mini:
            self.grid(p, v)
        if 'roads' in layers:
            for trail, nodes in self.roads:
                pen = QPen(tint('#ffe0ad', 185), 1.2 if trail else 1.7, Qt.DashLine if trail else Qt.SolidLine)
                p.setPen(pen)
                p.drawPolyline(QPolygonF([v.xy(n) for n in nodes]))
        for layer, name, nodes, radius in self.zones:
            if layer not in layers:
                continue
            color = LAYERS[layer][1]
            p.setPen(QPen(tint(color, 211), 1.5, Qt.SolidLine if layer == 'sanc' else Qt.DashLine))
            p.setBrush(tint(color, 72 if layer == 'sanc' else 34))
            polygon = QPolygonF([v.xy(n) for n in nodes])
            centre = polygon.boundingRect().center()
            if radius:
                p.drawEllipse(centre, radius * v.scale, radius * v.scale)
            else:
                p.drawPolygon(polygon)
            if layer == 'sanc':
                badge(p, centre, 'shield', color)
            elif layer == 'mz' and not mini:
                labelled(p, centre + QPointF(0, 20), 'MMZ' if 'MMZ' in name else 'MZ', font(11, 2, 1), color)
        hits = self.markers(p, v, layers, mini)
        self.navigation(p, v, mini)
        return hits

    @staticmethod
    def grid(p, v):
        step = next(n for n in (5000, 10000, 25000, 50000, 100000, 200000, 500000) if n * v.scale > 66)
        step *= v.scale
        zero = v.xy((0, 0))
        p.setPen(QPen(tint('#c0dbe1', 19), .8))
        x = zero.x() % step
        while x < v.rect.width():
            p.drawLine(QPointF(x, 0), QPointF(x, v.rect.height()))
            x += step
        y = zero.y() % step
        while y < v.rect.height():
            p.drawLine(QPointF(0, y), QPointF(v.rect.width(), y))
            y += step

    def markers(self, p, v, layers, mini):
        hits, occupied = [], []
        zoom = v.scale * 1000000
        for loc in (self.nav.position, self.nav.target):
            if loc:
                occupied.append(QRectF(v.xy(loc).x() - 16, v.xy(loc).y() - 19, 32, 38))
        if not mini and 'regions' in layers:
            for place in sorted(self.regions, key=lambda a: not a.major):
                xy = v.xy(place.pos)
                if (not place.major and zoom < 1330) or not v.rect.contains(xy):
                    continue
                face = font(13 if place.major else 11, 2, 1.5)
                label = place.name.upper()
                width = QFontMetrics(face).horizontalAdvance(label) + 8
                rect = QRectF(xy.x() - width / 2, xy.y() - 11, width, 22)
                if not any(area.intersects(rect) for area in occupied):
                    occupied.append(rect)
                    labelled(p, xy, label, face, '#f5f5e0', 4)
        for layer in ('water', 'landmarks', 'food', 'wildlife'):
            if layer not in layers:
                continue
            _, col, shape = LAYERS[layer]
            resource = layer in ('food', 'wildlife')
            for i, place in enumerate(self.store[layer]):
                xy = v.xy(place.pos)
                if not v.rect.contains(xy):
                    continue
                if layer == 'landmarks' and i >= 10 and zoom < (1700 if i < 31 else 3100):
                    continue
                if resource and zoom < 2300:
                    p.setBrush(QColor(col))
                    p.setPen(QPen(tint(INK, 215), 1))
                    p.drawEllipse(xy, 3.3, 3.3)
                else:
                    rect = QRectF(xy.x() - 10, xy.y() - 10, 20, 20)
                    if any(area.intersects(rect) for area in occupied):
                        if any((a - xy).manhattanLength() < 10 for a, _ in hits):
                            continue
                        if not mini and zoom < 1500:
                            continue
                    badge(p, xy, shape, col, 8 if mini else 10)
                    occupied.append(rect)
                    if not mini and zoom >= (4300 if resource else 1850):
                        w = QFontMetrics(font(12, True)).horizontalAdvance(place.name) + 6
                        box = QRectF(xy.x() - w / 2, xy.y() + 11, w, 18)
                        if not any(area.intersects(box) for area in occupied):
                            labelled(p, box.center(), place.name, font(12, True), WHITE)
                            occupied.append(box)
                hits.append((xy, place))
        return hits

    def navigation(self, p, v, mini):
        nav = self.nav
        if 'trail' in nav.prefs['layers'] and len(nav.trail) > 1:
            trail = QPolygonF([v.xy(n) for n in nav.trail] + [v.xy(nav.position)])
            p.setPen(QPen(tint(INK, 180), 4))
            p.drawPolyline(trail)
            p.setPen(QPen(QColor(MINT), 2))
            p.drawPolyline(trail)
        if nav.target:
            goal = v.xy(nav.target)
            if nav.position:
                p.setPen(QPen(QColor(AMBER), 2, Qt.DashLine))
                p.drawLine(v.xy(nav.position), goal)
            delta = goal - v.origin
            if mini and nav.position and math.hypot(delta.x(), delta.y()) > v.rect.width() / 2 - 14:
                p.save()
                p.translate(v.origin)
                p.rotate(v.centre.bearing(nav.target))
                p.translate(0, -v.rect.width() / 2 + 10)
                p.setBrush(QColor(AMBER))
                p.setPen(QPen(QColor(INK), 1.5))
                p.drawPolygon(QPolygonF([QPointF(0, -9), QPointF(-8, 7), QPointF(0, 4), QPointF(8, 7)]))
                p.restore()
            else:
                p.setBrush(QColor(AMBER))
                p.setPen(QPen(QColor('#49351f'), 2))
                p.drawEllipse(goal, 4, 4)
                badge(p, goal - QPointF(0, 16), 'flag', AMBER, 11)
        if nav.position:
            player(p, v.xy(nav.position), time.monotonic() - nav.updated > 60)


class Chart(QWidget):
    cursorChanged = Signal(object)
    picked = Signal(object, str)
    viewChanged = Signal()

    def __init__(self, atlas):
        super().__init__()
        self.atlas = atlas
        self.centre = atlas.centre
        self.zoom = 1.
        self.follow = True
        self.drag = None
        self.hits = []
        self.setMouseTracking(True)
        self.setCursor(Qt.OpenHandCursor)
        self.setFocusPolicy(Qt.ClickFocus)

    def view(self):
        size = min(self.width() - 20, self.height() * 1.025)
        return View(QRectF(self.rect()), self.centre, self.zoom * max(10, size) / 1116000)

    def move_to(self, point, zoom=None, follow=False):
        a = self.atlas
        self.follow = follow
        if zoom is not None:
            self.zoom = max(1., min(20., zoom))
        self.centre = Point(max(a.nw.lat, min(a.se.lat, point.lat)), max(a.nw.lon, min(a.se.lon, point.lon)))
        self.update()
        self.viewChanged.emit()

    def fit(self):
        self.move_to(self.atlas.centre, 1, True)

    def locate(self):
        if self.atlas.nav.position:
            self.move_to(self.atlas.nav.position, max(3, self.zoom), True)

    def zoom_by(self, factor, cursor=None):
        zoom = min(20, max(1, self.zoom * factor))
        if zoom == 1:
            self.fit()
        elif cursor is None:
            self.move_to(self.centre, zoom)
        else:
            view = self.view()
            new = view.world(view.origin + (cursor - view.origin) * (1 - self.zoom / zoom))
            self.move_to(new, zoom)

    def wheelEvent(self, e):
        self.zoom_by(1.28 ** (e.angleDelta().y() / 120), e.position())

    def hit(self, xy):
        if self.hits:
            point, place = min(self.hits, key=lambda h: (h[0] - xy).manhattanLength())
            if (point - xy).manhattanLength() < 13:
                return place

    def mousePressEvent(self, e):
        if e.button() == Qt.RightButton:
            found = self.hit(e.position())
            where = self.view().world(e.position())
            if found:
                self.picked.emit(found.pos, found.name)
            elif where.valid():
                self.picked.emit(where, 'Waypoint')
        if e.button() == Qt.LeftButton:
            self.drag = e.position(), self.view()
            self.setCursor(Qt.ClosedHandCursor)

    def mouseDoubleClickEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.drag = None
            self.zoom_by(2, e.position())

    def mouseMoveEvent(self, e):
        if self.drag:
            start, v = self.drag
            self.move_to(v.world(v.origin + start - e.position()))
        else:
            place = self.hit(e.position())
            self.setCursor(Qt.PointingHandCursor if place else Qt.OpenHandCursor)
            if place:
                label = place.name
                if pos := self.atlas.nav.position:
                    label += '\n' + course(pos, place.pos)
                QToolTip.showText(e.globalPosition().toPoint(), label, self)
            else:
                QToolTip.hideText()
        where = self.view().world(e.position())
        self.cursorChanged.emit(where if where.valid() else None)

    def leaveEvent(self, e):
        self.cursorChanged.emit(None)

    def mouseReleaseEvent(self, e):
        if self.drag and (e.position() - self.drag[0]).manhattanLength() < 4:
            if place := self.hit(e.position()):
                self.picked.emit(place.pos, place.name)
        self.drag = None
        self.setCursor(Qt.OpenHandCursor)

    def paintEvent(self, e):
        v = self.view()
        with QPainter(self) as p:
            self.hits = self.atlas.render(p, v)
            if self.zoom > 1:
                for pt, radius in [(QPointF(89, 12), 236), (QPointF(self.width() - 54, 56), 110)]:
                    gradient = QRadialGradient(pt, radius)
                    gradient.setColorAt(0, tint(INK, 206))
                    gradient.setColorAt(1, Qt.transparent)
                    p.fillRect(QRectF(pt.x() - radius, pt.y() - radius, radius * 2, radius * 2), gradient)
            compass(p, QPointF(self.width() - 63, 65), 30)
            unit = max(n for n in [5, 10, 20, 50, 100, 200, 500, 1000, 2000, 5000] if n * v.scale * 100 <= 150)
            width = unit * v.scale * 100
            x, y = 28, self.height() - 28
            p.setPen(QPen(QColor('#c9d8d4'), 1.3))
            p.drawPolyline(QPolygonF([QPointF(x, y - 5), QPointF(x, y), QPointF(x + width, y), QPointF(x + width, y - 5)]))
            labelled(p, QPointF(x + width / 2, y - 15), metres(unit).replace('.00', ''), font(12, True, 0, True), WHITE)


class MiniFace(QWidget):
    """Painted identically for the settings preview and actual HUD."""
    def __init__(self, atlas, hud=False):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint |
                         Qt.WindowTransparentForInput | Qt.WindowDoesNotAcceptFocus if hud else Qt.Widget)
        self.atlas = atlas
        self.hud = hud
        self.setAttribute(Qt.WA_TranslucentBackground)
        if hud:
            self.setAttribute(Qt.WA_ShowWithoutActivating)
            self.setAttribute(Qt.WA_TransparentForMouseEvents)

    def paintEvent(self, e):
        nav = self.atlas.nav
        size = min(self.width(), self.height() - 30)
        r = size / 2 - 18
        centre = QPointF(self.width() / 2, size / 2)
        circle = QRectF(centre.x() - r, centre.y() - r, 2 * r, 2 * r)
        view = View(circle, nav.position or self.atlas.centre, r / (100 * nav.prefs['radius']) if nav.position else r / 604000)
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            p.setPen(QPen(tint('#98c3b7', 140), 1))
            p.setBrush(tint('#071519', 245))
            p.drawEllipse(centre, r + 16, r + 16)
            p.save()
            clip = QPainterPath()
            clip.addEllipse(circle)
            p.setClipPath(clip)
            self.atlas.render(p, view, True)
            shade = QRadialGradient(centre, r)
            shade.setColorAt(.66, Qt.transparent)
            shade.setColorAt(1, tint('#041113', 108))
            p.fillRect(circle, shade)
            p.restore()
            compass(p, centre, r, True)
            if nav.position:
                stamp = age(time.monotonic() - nav.updated)
                status = course(nav.position, nav.target) if nav.target else f'{metres(nav.prefs["radius"])}  ·  {stamp}'
                if nav.target:
                    labelled(p, centre + QPointF(0, r * .65), stamp, font(11, True), WHITE)
            else:
                status = 'Tab  ·  Find my position' if nav.prefs['auto_tab'] else 'Tab  ·  Copy location'
            rect = QRectF(centre.x() - 86, size + 1, 172, 26)
            p.setBrush(tint('#071519', 237))
            p.setPen(QPen(tint('#98c3b7', 110), 1))
            p.drawRoundedRect(rect, 12, 12)
            text(p, rect, status, AMBER if nav.position and nav.target else WHITE, font(12, True))
