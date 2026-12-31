"""Exercise resources and the native reader from the packaged executable."""
import json
import tempfile
import traceback
from pathlib import Path

from PySide6.QtCore import Qt, QEventLoop, QTimer
from PySide6.QtGui import QFont, QImage, QPainter

from chart import Cartography, MiniFace
from interface import Window
from navigation import Point, Preferences, USER_DIR, Navigation
from reader import Discovery, Reader


def self_test(app):
    report = {'passed': False}
    try:
        with tempfile.TemporaryDirectory() as temp:
            nav = Navigation(Preferences(Path(temp) / 'settings.json'))
            atlas = Cartography(nav)
            win = Window(atlas)
            win.setAttribute(Qt.WA_DontShowOnScreen)
            win.show()
            app.processEvents()
            report['places'] = len(atlas.places)
            report['zones'] = len(atlas.zones)
            # Typical 3440 x 1440 upper-right panel, not a preselected strip.
            img = QImage(1926, 418, QImage.Format_RGB32)
            img.fill(0xff131c1a)
            with QPainter(img) as p:
                p.setPen(0xfff3f4ef)
                p.setFont(QFont('Segoe UI', 14))
                p.drawText(690, 60, 'Bite Force')
                p.drawText(690, 92, '123.5')
                p.drawText(1230, 60, 'Asset Location')
                p.drawText(1230, 92, 'Lat: -152,015.009')
                p.drawText(1450, 92, 'Alt: 4,101.2')
                p.drawText(1230, 124, 'Long: -132,767.13')
            loop, reader = QEventLoop(), Reader()
            outcome = []

            def result(tag, position, error):
                outcome.append(position)
                report['error'] = error
                loop.quit()

            reader.result.connect(result, Qt.QueuedConnection)
            reader.submit(img, 0, discover=True)
            QTimer.singleShot(10000, loop.quit)
            loop.exec()
            found = outcome[0] if outcome else None
            report['windows_ocr'] = isinstance(found, Discovery) and found.point == Point(-152015.009, -132767.13)
            report['automatic_area'] = isinstance(found, Discovery) and found.region[2] < .25 and found.region[3] < .4
            nav.locate(Point(-123456.7, 245678.9), 'Test')
            win.set_pin(Point(-137000, 460000), 'East Lake')
            win.chart.locate()
            hud = MiniFace(atlas, hud=True)
            hud.resize(260, 290)
            report['render'] = not win.grab().isNull() and not hud.grab().isNull()
            report['passed'] = report['render'] and report['places'] > 800 and report['windows_ocr'] and report['automatic_area']
    except Exception:
        report['error'] = traceback.format_exc()
    (USER_DIR / 'self-test.json').write_text(json.dumps(report, indent=2), 'utf8')
    return int(not report['passed'])
