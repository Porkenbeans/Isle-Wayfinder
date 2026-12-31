"""The desktop map doubles as the full-screen field view when called in game."""
import time

from PySide6.QtCore import QEvent, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QIcon, QKeySequence
from PySide6.QtWidgets import (QApplication, QComboBox, QDialog, QFrame, QGraphicsOpacityEffect, QHBoxLayout, QLabel,
                               QLineEdit, QListWidget, QPushButton, QScrollArea, QSlider,
                               QVBoxLayout, QWidget)

from art import AMBER, MINT, MUTED, WHITE, font, glyph, icon_button
from chart import Chart, MiniFace
from navigation import ASSETS, CORNERS, DEFAULTS, KEYS, LAYERS, age, course, metres

STYLE = '''
QWidget { color: #e4efeb; font-family: 'Segoe UI'; font-size: 14px; }
QWidget#Window, QDialog, QMenu {background:#101e21;}
QWidget#Header {background:#0b161a; border-bottom:1px solid #25373a;}
QWidget#Footer {background:#0b161a; border-top:1px solid #25373a;}
QWidget#Rail {background:#101e21; border-right:1px solid #293c3d;}
QFrame#Line {background:#293a3c;}
QLabel {background:transparent;}
QPushButton, QComboBox, QLineEdit, QListWidget {
 background:#1a2c2f; border:1px solid #314649; border-radius:6px; padding:7px 11px;
 font-weight:500; font-size:13px;
}
QPushButton:hover, QComboBox:hover, QLineEdit:focus {background:#213b3c; border-color:#53776e;}
QPushButton:pressed, QPushButton:checked {background:#254839; color:#bcf4d1; border-color:#477459;}
QPushButton:disabled {color:#688380; border-color:#273437; background:#132225;}
QPushButton#Action {background:#a0eac0;color:#10271f;font-weight:600; border:none; padding:10px 16px;}
QPushButton#Action:hover {background:#c3fad9;}
QPushButton#Link {color:#93c3b5; background:transparent; border:none; padding:4px 0px; font-size:12px;}
QPushButton#Link:hover {color:#c4ffda;}
QPushButton#Control {background:#102227; padding:0; border:1px solid #344d4e;}
QPushButton#Control:hover {background:#254039; border:1px solid #88b49f;}
QLineEdit, QListWidget {background:rgba(14,32,36,244); color:#d8e6e2;}
QLineEdit {padding:8px;}
QListWidget {outline:none; padding:4px;}
QListWidget::item {padding:7px 8px; border-radius:4px;}
QListWidget::item:selected, QListWidget::item:hover {background:#244439; color:#c1ffda;}
QToolTip, QMenu {background:#14282b; color:#e7efec; padding:6px; border:1px solid #3c5757;}
QMenu::item {padding:7px 18px;}
QMenu::item:selected {background:#295043;}
QScrollArea, QScrollArea > QWidget > QWidget {border:none; background:transparent;}
QScrollBar:vertical {width:6px; margin:0; background:transparent;}
QScrollBar::handle:vertical {background:#48605e; border-radius:3px; min-height:20px;}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {height:0;}
QSlider::groove:horizontal {height:4px; background:#37494b; border-radius:2px;}
QSlider::sub-page:horizontal {background:#8ed8b2; border-radius:2px;}
QSlider::handle:horizontal {width:14px; margin:-5px 0; border-radius:7px; background:#a2edc1;}
QComboBox QAbstractItemView {background:#152829; color:#e8f1ee;selection-background-color:#305443;}
'''


def layout(parent=None, horizontal=False, margins=(0, 0, 0, 0), spacing=0):
    box = (QHBoxLayout if horizontal else QVBoxLayout)(parent)
    box.setContentsMargins(*margins)
    box.setSpacing(spacing)
    return box


def label(message, size=14, color=WHITE, weight=400, spacing=0, mono=False):
    item = QLabel(message)
    item.setTextFormat(Qt.PlainText)
    family = 'Consolas' if mono else 'Segoe UI'
    item.setStyleSheet(f'font-family:"{family}"; font-size:{size}px; font-weight:{weight};'
                       f'color:{color}; letter-spacing:{spacing}px;')
    return item


def picture(key, color, size):
    item = QLabel()
    item.setPixmap(glyph(key, color, size))
    return item


def line():
    item = QFrame()
    item.setObjectName('Line')
    item.setFixedHeight(1)
    return item


def button(title, slot, key=None, style='', tip='', color=WHITE):
    item = QPushButton(('  ' if key and title else '') + title)
    item.setObjectName(style)
    item.setCursor(Qt.PointingHandCursor)
    item.setFocusPolicy(Qt.NoFocus)
    item.setToolTip(tip)
    item.setAutoDefault(False)
    item.clicked.connect(lambda: slot())
    if key:
        icon_button(item, key, color, 18)
    if style == 'Control':
        item.setFixedSize(41, 41)
        item.setAccessibleName(tip)
    return item


def heading(title, key, color, extra=None):
    row = layout(horizontal=True, spacing=9)
    row.addWidget(picture(key, color, 18))
    row.addWidget(label(title, 11, color, 700, 1.75))
    row.addStretch()
    if extra:
        row.addWidget(extra)
    return row


class Toggle(QPushButton):
    def __init__(self, title, checked, changed, shape=None, color=MINT):
        super().__init__(title)
        self.shape, self.color = shape, color
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedHeight(34 if shape else 38)
        self.setCheckable(True)
        self.setChecked(checked)
        self.setAutoDefault(False)
        self.toggled.connect(changed)

    def paintEvent(self, e):
        on = self.isChecked()
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            if not self.isEnabled():
                p.setOpacity(.45)
            p.setPen(Qt.NoPen)
            if self.underMouse() or self.hasFocus():
                p.setBrush(QColor('#1d3133'))
                p.drawRoundedRect(self.rect(), 5, 5)
            y = self.height() / 2
            if self.shape:
                p.drawPixmap(1, int(y - 9), glyph(self.shape, self.color, 18))
            p.setFont(font(14, on))
            p.setPen(QColor(WHITE if on else '#b1c5c4'))
            p.drawText(self.rect().adjusted(32 if self.shape else 1, 0, -39, 0), Qt.AlignVCenter | Qt.AlignLeft, self.text())
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(MINT if on else '#34494c'))
            p.drawRoundedRect(QRectF(self.width() - 34, y - 8, 32, 16), 8, 8)
            p.setBrush(QColor('#143127' if on else '#9eb3b3'))
            p.drawEllipse(QRectF(self.width() - (16 if on else 32), y - 6, 12, 12))


class Settings(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle('Wayfinder  ·  Preferences')
        self.setFixedWidth(720)
        self.main = parent
        self.prefs = parent.nav.prefs
        box = layout(self, margins=(26, 22, 26, 22), spacing=14)
        box.addWidget(label('Overlay settings', 23, WHITE, 600))
        box.addWidget(line())
        row = layout(horizontal=True, spacing=24)
        box.addLayout(row)
        panel = layout(spacing=6)
        row.addLayout(panel, 1)
        preview_area = QWidget()
        preview_area.setFixedSize(272, 302)
        row.addWidget(preview_area)
        self.preview = MiniFace(parent.atlas)
        layout(preview_area).addWidget(self.preview, 0, Qt.AlignCenter)
        self.transparency = QGraphicsOpacityEffect(self.preview)
        self.preview.setGraphicsEffect(self.transparency)
        self.redraw()
        panel.addWidget(Toggle('Show mini-map in game', self.prefs['mini'], lambda b: self.edit('mini', b)))
        for key, caption, choices in [('key', 'Full map shortcut', KEYS), ('corner', 'Mini-map corner', CORNERS)]:
            col = layout(horizontal=True)
            col.addWidget(label(caption))
            col.addStretch()
            combo = QComboBox()
            combo.setMinimumWidth(134)
            combo.addItems(choices)
            combo.setCurrentText(self.prefs[key])
            combo.currentTextChanged.connect(lambda value, k=key: self.edit(k, value))
            col.addWidget(combo)
            panel.addLayout(col)
        for key, caption, lo, hi, step, suffix in [('size', 'Diameter', 180, 420, 10, ' px'),
                                                    ('radius', 'View radius', 300, 2000, 50, ' m'),
                                                    ('opacity', 'Opacity', 35, 100, 1, '%')]:
            col = layout(horizontal=True, spacing=12)
            name = label(caption)
            name.setFixedWidth(86)
            col.addWidget(name)
            slider = QSlider(Qt.Horizontal)
            slider.setAccessibleName(caption)
            slider.setRange(lo // step, hi // step)
            slider.setValue(self.prefs[key] // step)
            col.addWidget(slider, 1)
            result = label(str(self.prefs[key]) + suffix, 13, MINT, mono=True)
            result.setFixedWidth(54)
            result.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            col.addWidget(result)
            slider.valueChanged.connect(lambda v, n=step, k=key, s=suffix, out=result:
                                        self.edit(k, v * n, out, s))
            panel.addLayout(col)
        panel.addWidget(label('F8 toggles the mini-map while playing.', 12, MUTED))
        box.addWidget(line())
        tracking = layout(horizontal=True, spacing=14)
        box.addLayout(tracking)
        for key, name in [('clipboard', 'Copy Location updates'), ('auto_tab', 'Automatic Tab scan')]:
            tracking.addWidget(Toggle(name, self.prefs[key], lambda state, k=key: self.edit(k, state)), 1)
        self.map_refresh = Toggle('', self.prefs['refresh_on_map'], lambda state: self.edit('refresh_on_map', state))
        tracking.addWidget(self.map_refresh, 1)
        self.guide = label('', 13, MUTED)
        self.guide.setWordWrap(True)
        self.guide.setMinimumHeight(41)
        box.addWidget(self.guide)
        base = layout(horizontal=True, spacing=16)
        box.addLayout(base)
        base.addWidget(button('Clear position && trail', self.reset, 'trail'))
        self.automatic = button('Use automatic area', self.forget, 'scan')
        base.addWidget(self.automatic)
        base.addStretch()
        base.addWidget(button('Done', self.accept, style='Action'))
        self.describe()

    def describe(self):
        self.automatic.setVisible(bool(self.prefs['region']))
        self.map_refresh.setText(f'Refresh on {self.prefs["key"]}')
        self.map_refresh.setEnabled(self.prefs['auto_tab'])
        if not self.prefs['auto_tab']:
            message = 'Automatic scans are paused for both Tab and the full map. You can still paste coordinates.'
        else:
            message = ('Tab scans your custom area first. ' if self.prefs['region'] else
                       'Tab finds and reads your coordinates. ')
            if self.prefs['refresh_on_map']:
                message += f'Press {self.prefs["key"]} to briefly open Tab, read your position and show the map. If Tab is already open, it stays open.'
            else:
                message += f'{self.prefs["key"]} opens the map at your last reading without sending Tab.'
        self.guide.setText(message)

    def edit(self, key, value, output=None, suffix=''):
        self.prefs[key] = value
        if output is not None:
            output.setText(str(value) + suffix)
        self.redraw()
        self.describe()

    def redraw(self):
        diameter = 180 + round((self.prefs['size'] - 180) * 92 / 240)
        self.preview.setFixedSize(diameter, diameter + 30)
        self.transparency.setOpacity(self.prefs['opacity'] / 100)
        self.preview.update()

    def reset(self):
        self.main.nav.reset()
        self.main.chart.fit()
        self.main.refresh()
        self.preview.update()

    def forget(self):
        self.edit('region', None)

    def done(self, result):
        self.prefs.save()
        self.main.refresh()
        super().done(result)


class Window(QWidget):
    dismiss = Signal()
    paste = Signal()
    miniToggled = Signal()
    prefsChanged = Signal()

    def __init__(self, atlas):
        super().__init__()
        self.atlas, self.nav = atlas, atlas.nav
        self.prefs = self.nav.prefs
        self.in_game = False
        self.game_active = False
        self.setObjectName('Window')
        self.setWindowTitle('Isle Wayfinder  ·  Gateway')
        self.setWindowIcon(QIcon(str(ASSETS / 'wayfinder.ico')))
        self.setMinimumSize(900, 610)
        area = QApplication.primaryScreen().availableGeometry()
        self.resize(min(area.width() - 80, 1480), min(area.height() - 104, 960))
        self.move(area.center() - self.rect().center())
        self.chart = Chart(atlas)
        self.chart.picked.connect(self.set_pin)
        self.chart.viewChanged.connect(self.view_changed)
        self.chart.cursorChanged.connect(self.cursor_changed)
        main = layout(self)
        main.addWidget(self.header())
        centre = layout(horizontal=True)
        main.addLayout(centre, 1)
        centre.addWidget(self.rail())
        centre.addWidget(self.chart, 1)
        self.map_controls()
        main.addWidget(self.footer())
        self.timeout = QTimer(self, singleShot=True, interval=4800)
        self.timeout.timeout.connect(self.notice_reset)
        self.refresh()

    def header(self):
        bar = QWidget(objectName='Header')
        bar.setFixedHeight(68)
        row = layout(bar, True, (22, 0, 22, 0), 12)
        logo = QLabel()
        logo.setPixmap(self.windowIcon().pixmap(40, 40))
        row.addWidget(logo)
        row.addWidget(label('WAYFINDER', 19, WHITE, 700, 3))
        row.addSpacing(10)
        row.addWidget(label('/', 18, '#516969'))
        row.addSpacing(8)
        row.addWidget(label('THE ISLE   ·   EVRIMA', 11, '#9eb5b4', 600, 1.65))
        row.addStretch()
        self.status = label('', 13, MUTED)
        row.addWidget(self.status)
        row.addSpacing(8)
        self.mini_button = button('Mini-map', self.miniToggled.emit, 'mini', tip='Toggle the in-game mini-map  ·  F8', color=MINT)
        self.mini_button.setCheckable(True)
        row.addWidget(self.mini_button)
        row.addWidget(button('Settings', self.settings, 'settings'))
        self.back = button('Back to game', self.dismiss.emit, 'back', color=MINT)
        row.addWidget(self.back)
        return bar

    def rail(self):
        rail = QWidget(objectName='Rail')
        rail.setFixedWidth(308)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        layout(rail).addWidget(scroll)
        content = QWidget()
        scroll.setWidget(content)
        box = layout(content, margins=(23, 22, 23, 18))
        box.addLayout(heading('YOUR POSITION', 'locate', MINT, button('Paste', self.paste.emit, style='Link', tip='Read coordinates from clipboard  ·  Ctrl+V')))
        box.addSpacing(9)
        self.location = label('', 20, WHITE, 600)
        box.addWidget(self.location)
        box.addSpacing(6)
        self.detail = label('', 13, '#adc2bf')
        self.detail.setMinimumHeight(40)
        self.detail.setWordWrap(True)
        box.addWidget(self.detail)
        self.freshness = label('', 12, MINT)
        box.addWidget(self.freshness)
        box.addSpacing(18)
        box.addWidget(line())
        box.addSpacing(17)
        self.remove = button('Clear', self.clear_pin, style='Link')
        box.addLayout(heading('WAYPOINT', 'flag', AMBER, self.remove))
        box.addSpacing(9)
        self.destination = label('', 16, WHITE, 600)
        self.destination.setWordWrap(True)
        box.addWidget(self.destination)
        self.range = label('', 13, '#b4c7c6')
        self.range.setWordWrap(True)
        self.range.setMinimumHeight(34)
        box.addWidget(self.range)
        self.jump = button('Show waypoint', self.show_pin, style='Link')
        box.addWidget(self.jump, 0, Qt.AlignLeft)
        box.addSpacing(18)
        box.addWidget(line())
        box.addSpacing(16)
        box.addLayout(heading('MAP LAYERS', 'layers', '#b5c8c6', button('Reset', self.reset_layers, style='Link')))
        box.addSpacing(6)
        self.toggles = {}
        for key, (name, colour, shape) in LAYERS.items():
            toggle = Toggle(name, key in self.prefs['layers'], self.set_layers, shape, colour)
            self.toggles[key] = toggle
            if key in ('food', 'wildlife', 'mz', 'pz'):
                toggle.setToolTip('Community survey locations, not live activity. Zoom for detail.')
            box.addWidget(toggle)
        box.addSpacing(15)
        box.addStretch(1)
        box.addWidget(line())
        box.addSpacing(11)
        box.addWidget(label('Survey  ·  VulnonaMAP   /   Dec 2026', 12, '#829e9c'))
        return rail

    def map_controls(self):
        self.title = label('GATEWAY', 27, WHITE, 700, 3)
        self.title.setParent(self.chart)
        self.title.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.title.adjustSize()
        self.title.move(25, 19)
        self.search = QLineEdit(self.chart)
        self.search.setClearButtonEnabled(True)
        self.search.setPlaceholderText('Find a place or resource')
        self.search.setFixedSize(246, 39)
        self.search.addAction(QIcon(glyph('search', MUTED)), QLineEdit.LeadingPosition)
        self.search.move(26, 68)
        self.search.textChanged.connect(self.results)
        self.search.installEventFilter(self)
        self.matches = QListWidget(self.chart)
        self.matches.setFocusPolicy(Qt.NoFocus)
        self.matches.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.matches.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.matches.move(26, 112)
        self.matches.itemClicked.connect(self.pick_search)
        self.matches.hide()
        self.candidates = []
        self.tools = QWidget(self.chart)
        stack = layout(self.tools, spacing=6)
        self.here = button('', self.chart.locate, 'locate', 'Control', 'Centre on your position  ·  Space', MINT)
        stack.addWidget(self.here)
        stack.addSpacing(5)
        stack.addWidget(button('', lambda: self.chart.zoom_by(1.4), 'plus', 'Control', 'Zoom in'))
        stack.addWidget(button('', lambda: self.chart.zoom_by(1 / 1.4), 'minus', 'Control', 'Zoom out'))
        stack.addWidget(button('', self.chart.fit, 'fit', 'Control', 'Fit island  ·  Home'))
        self.tools.adjustSize()
        self.chart.installEventFilter(self)

    def footer(self):
        bar = QWidget(objectName='Footer')
        bar.setFixedHeight(41)
        row = layout(bar, True, (23, 0, 21, 0), 21)
        self.hint = label('', 12, '#b4cbc6')
        self.pointer = label('', 12, '#a9c5c3', mono=True)
        self.zoom_label = label('', 13, WHITE, mono=True)
        row.addWidget(self.hint)
        row.addStretch()
        row.addWidget(self.pointer)
        row.addWidget(self.zoom_label)
        return bar

    def eventFilter(self, obj, e):
        if obj is self.chart and e.type() == QEvent.Resize:
            self.tools.move(self.chart.width() - self.tools.width() - 25, self.chart.height() - self.tools.height() - 25)
        if obj is self.search and e.type() == QEvent.KeyPress:
            if e.key() in (Qt.Key_Return, Qt.Key_Enter):
                self.pick_search()
                return True
            if e.key() in (Qt.Key_Down, Qt.Key_Up):
                self.matches.setCurrentRow(max(0, min(self.matches.count() - 1, self.matches.currentRow() + (1 if e.key() == Qt.Key_Down else -1))))
                return True
            if e.key() == Qt.Key_Escape:
                self.search.clear()
                self.chart.setFocus()
                return True
        if obj is self.chart and e.type() == QEvent.MouseButtonPress:
            self.search.clear()
        return super().eventFilter(obj, e)

    def results(self, query):
        self.matches.clear()
        if not query.strip():
            self.matches.hide()
            return
        origin = self.nav.position or self.chart.centre
        self.candidates = self.atlas.search(query, origin)
        for place in self.candidates:
            distance = '   ·   ' + metres(place.pos.distance(origin)) if self.nav.position else ''
            self.matches.addItem(place.name + distance)
            self.matches.item(self.matches.count() - 1).setIcon(QIcon(glyph(LAYERS[place.layer][2], LAYERS[place.layer][1])))
        if not self.candidates:
            self.matches.addItem('No matches')
        self.matches.setCurrentRow(0)
        self.matches.resize(330, 13 + sum(self.matches.sizeHintForRow(i) for i in range(self.matches.count())))
        self.matches.show()

    def pick_search(self):
        if self.candidates and self.matches.currentRow() >= 0:
            place = self.candidates[self.matches.currentRow()]
            self.set_pin(place.pos, place.name)
            self.show_pin()
            self.search.clear()
            self.chart.setFocus()

    def set_pin(self, point, name):
        self.nav.pin(point, name)
        self.refresh()

    def clear_pin(self):
        self.nav.pin()
        self.refresh()

    def show_pin(self):
        self.chart.move_to(self.nav.target, max(3., self.chart.zoom))

    def set_layers(self):
        self.prefs['layers'] = [k for k, toggle in self.toggles.items() if toggle.isChecked()]
        self.prefs.save()
        self.refresh()

    def reset_layers(self):
        for key, toggle in self.toggles.items():
            toggle.blockSignals(True)
            toggle.setChecked(key in DEFAULTS['layers'])
            toggle.blockSignals(False)
        self.set_layers()

    def view_changed(self):
        self.zoom_label.setText(f'{self.chart.zoom:.1f}×')

    def cursor_changed(self, point):
        self.pointer.setText(f'LAT  {point.lat:,.0f}    LONG  {point.lon:,.0f}' if point else '')

    def notice(self, message):
        self.hint.setText(message)
        self.timeout.start()

    def notice_reset(self):
        action = 'Tab  Update location' if self.prefs['auto_tab'] else 'Ctrl+V  Paste location'
        command = 'Map + refresh' if self.prefs['auto_tab'] and self.prefs['refresh_on_map'] else 'Full map'
        if self.in_game:
            command = 'Back to game'
        self.hint.setText(f'{self.prefs["key"]}  {command}      F8  Mini-map      {action}      •      Drag to pan     /     Scroll to zoom')

    def settings(self):
        Settings(self).exec()

    def refresh(self):
        nav = self.nav
        self.back.setVisible(self.in_game)
        self.status.setText('●   EVRIMA active' if self.game_active else '○   Waiting for game')
        self.mini_button.setChecked(self.prefs['mini'])
        self.here.setEnabled(bool(nav.position))
        self.freshness.setVisible(bool(nav.position) or self.prefs['auto_tab'])
        if pos := nav.position:
            self.location.setText('Near ' + self.atlas.nearest_region(pos))
            self.detail.setText(f'Lat   {pos.lat:,.1f}\nLong   {pos.lon:,.1f}')
            self.update_age()
        else:
            self.location.setText('Waiting for location')
            if self.prefs['auto_tab'] and self.prefs['refresh_on_map'] and not self.in_game:
                info = f'Press {self.prefs["key"]} in EVRIMA to refresh and open the map, or open Tab as usual.'
            elif self.prefs['auto_tab']:
                info = 'Open Tab in EVRIMA. Wayfinder will find your coordinates automatically.'
            elif self.prefs['clipboard']:
                info = 'In EVRIMA, press Tab and click your Asset Location coordinates.'
            else:
                info = 'Paste your coordinates here or turn on Automatic Tab scan in Settings.'
            self.detail.setText(info)
            self.freshness.setText('Automatic Tab scan on')
        for widget in (self.remove, self.destination, self.jump):
            widget.setVisible(bool(nav.target))
        if nav.target:
            self.destination.setText(nav.target_name)
            self.range.setText(course(nav.position, nav.target) if nav.position else
                               f'{nav.target.lat:,.0f}  /  {nav.target.lon:,.0f}')
        else:
            self.range.setText('Right-click anywhere on the map to set a destination.')
        self.chart.update()
        if not self.timeout.isActive():
            self.notice_reset()
        self.view_changed()
        self.prefsChanged.emit()

    def update_age(self):
        if self.nav.position:
            self.freshness.setText(self.nav.source + '   ·   ' + age(time.monotonic() - self.nav.updated))

    def keyPressEvent(self, event):
        if event.isAutoRepeat() and event.key() not in (Qt.Key_Plus, Qt.Key_Minus):
            return
        if event.matches(QKeySequence.Paste):
            self.paste.emit()
        elif event.key() == Qt.Key_Escape or event.keyCombination().toCombined() == self.map_key:
            self.dismiss.emit()
        elif event.key() == Qt.Key_F8:
            self.miniToggled.emit()
        elif event.key() == Qt.Key_Space:
            self.chart.locate()
        elif event.key() == Qt.Key_Home:
            self.chart.fit()
        else:
            super().keyPressEvent(event)

    @property
    def map_key(self):
        return QKeySequence(self.prefs['key'])[0].toCombined()

    def closeEvent(self, event):
        if self.in_game:
            event.ignore()
            self.dismiss.emit()
        else:
            QApplication.quit()
