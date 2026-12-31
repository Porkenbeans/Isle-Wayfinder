"""Build the local Gateway atlas from Coco.N's public VulnonaMAP community survey.

The app has no online component. Refresh the build cache deliberately; don't
silently apply new coordinates to an old or differently cropped chart.
"""
import argparse
import json
import re
from pathlib import Path
from urllib.request import urlopen

import cv2
import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / '.cache'
ASSETS = ROOT / 'assets'
SOURCE = 'https://vulnona.com/game/map/map/Gateway_v0.21.7/'  # also used for 0.22.x
FILES = {'survey.webp': 'base/3.webp', 'water.webp': 'water/3.webp',
         'data_1.txt': 'data_1.txt', 'data_2.txt': 'data_2.txt'}


def records(file):
    for record in (CACHE / file).read_text('utf-8-sig').split('#---'):
        lines = [line.strip() for line in record.splitlines() if line.strip()]
        if len(lines) < 2 or lines[0].startswith('#'):
            continue
        kind, tag, name, style, *_ = lines[0].split('\t') + ['', '', '']
        if kind in ('line', 'circle', 'path', 'text', 'food'):
            yield kind, tag, name, style, [row.split(',') for row in lines[1:]]


def point(row):
    # The survey's compact, latitude-first units are 10 metres each.
    return [round(float(n) * 1000) for n in row[:2]]


def data():
    config = dict(re.findall(r'^#cfg\t(\w+)\t([^\n]+)', (CACHE / 'data_1.txt').read_text('utf8'), re.M))
    bounds = [int(config[key]) * 1000 for key in ('min_X', 'min_Y', 'max_X', 'max_Y')]
    if bounds != [-607000, -505000, 509000, 607000] or config['axis_X'] != 'H':
        raise ValueError('Survey projection changed; check calibration before rebuilding.')
    places, zones, roads = [], [], []
    zone_names = {'mz': 'Migration', 'pz': 'Patrol', 'sanc': 'Sanctuary'}
    for kind, tag, name, style, rows in records('data_1.txt'):
        if kind == 'text' and '(REMOVED)' not in name:
            if name == 'Eastern Lake':
                name = 'Eastern Jungle'
            name = name.replace('Notrh', 'North').replace(' (Hexagon)', '').replace(' (Extinct)', '')
            key = {'area': 'regions', 'land': 'landmarks', 'water': 'water'}[tag]
            places.append([key, name, *point(rows[0]), 'large' in style])
        if tag == 'extra' and style and (label := style.split()[0]) in zone_names:
            title = re.sub(r'^\[\d+\]\s*', '', name.split(':')[0]) or zone_names[label]
            if kind == 'circle':
                if rows[0][2] != rows[0][3]:
                    raise ValueError('Found non-circular zone')
                zones.append([label, title, [point(rows[0])], round(float(rows[0][2]) * 1000)])
            elif kind == 'line':
                zones.append([label, title, [point(row) for row in rows], 0])
    wildlife = {'Boar', 'Chicken', 'Deer', 'Goat', 'Rabbit', 'Taco', 'Fish', 'Crab', 'Frog', 'Turtle'}
    for kind, tag, name, style, rows in records('data_2.txt'):
        if tag == 'road':
            segment = []
            for row in rows:
                if len(row) >= 3 and row[2] == 'M' and segment:
                    roads.append(['trail' in style, segment])
                    segment = []
                segment.append(point(row))
            roads.append(['trail' in style, segment])
        if kind == 'food' and tag not in ('SaltRock', 'ClamRock', 'Gastro'):
            key = 'wildlife' if tag in wildlife or tag.startswith('AI_') else 'food'
            places.append([key, re.sub(r'([a-z])([A-Z])', r'\1 \2', tag.replace('AI_', '')), *point(rows[0]), False])
    if not roads or len(zones) < 67 or len(places) < 800:
        raise ValueError('Incomplete Gateway data')
    out = {'bounds': bounds, 'places': places, 'roads': roads, 'zones': zones}
    (ASSETS / 'gateway.json').write_text(json.dumps(out, separators=(',', ':')), 'utf8')
    print(f'Gateway: {len(places)} reference points, {len(roads)} road segments, {len(zones)} zones')


def chart():
    # Re-map the fan survey to an ink and sage palette. A distance transform
    # of the shoreline supplies the engraved coastal rings, not depth data.
    survey = np.asarray(Image.open(CACHE / 'survey.webp').convert('RGB'))
    mask = np.array(Image.open(CACHE / 'water.webp').convert('RGBA').getchannel('A'))
    if survey.shape[:2] != mask.shape or mask.shape != (3908, 3900):
        raise ValueError('Unexpected chart or hydrography size')
    grey = cv2.cvtColor(survey, cv2.COLOR_RGB2GRAY)
    ocean = cv2.inRange(survey, (0, 5, 49), (39, 74, 105))
    ocean = cv2.medianBlur(ocean, 9)
    distance = cv2.distanceTransform(ocean, cv2.DIST_L2, 5)
    bands = np.exp(-distance / 88) * 0.74
    for n, amount in [(3, 1.25), (19, .33), (43, .24), (78, .21), (134, .15), (215, .12)]:
        bands += amount * np.clip(1 - np.abs(distance - n) / 3.2, 0, 1)
    ramp = np.array([[14, 34, 35], [26, 58, 49], [53, 86, 62], [86, 112, 75],
                     [127, 144, 94], [165, 166, 119], [216, 209, 167]], np.float32)
    stops = [0, 42, 83, 126, 160, 199, 255]
    mountain = np.clip((20 - cv2.subtract(survey[:, :, 1], survey[:, :, 2]).astype('f')) / 20, 0, 1)
    terrain = np.empty_like(survey)
    for i, (base, coast, rock) in enumerate(zip([10, 24, 30], [12, 44, 48], [5, -3, 13])):
        lut = np.interp(np.arange(256), stops, ramp[:, i]).astype('f')
        channel = lut[grey] + mountain * rock
        terrain[:, :, i] = np.where(ocean, base + coast * bands, channel).clip(0, 255).astype('uint8')
    Image.fromarray(terrain).save(ASSETS / 'terrain.webp', quality=92, method=5)
    water = Image.new('RGBA', (3900, 3908), '#3dcbe6')
    water.putalpha(Image.fromarray(cv2.dilate(mask, np.ones((3, 3), np.uint8))).point(lambda x: x * .68))
    water.save(ASSETS / 'rivers.webp', lossless=True)


def icon():
    pic = Image.new('RGBA', (512, 512))
    d = ImageDraw.Draw(pic)
    d.rounded_rectangle((8, 8, 504, 504), 112, fill='#102527', outline='#375453', width=9)
    d.arc((89, 89, 423, 423), -66, 107, fill='#6f9d90', width=13)
    d.arc((89, 89, 423, 423), 133, 260, fill='#6f9d90', width=13)
    d.polygon([(284, 44), (371, 398), (239, 309), (110, 368)], fill='#abf5bf')
    d.polygon([(284, 44), (371, 398), (239, 309)], fill='#5cb996')
    d.polygon([(232, 345), (281, 383), (215, 458), (190, 366)], fill='#e9ba72')
    pic.save(ASSETS / 'wayfinder.ico', sizes=[(s, s) for s in (16, 24, 32, 48, 64, 128, 256)])


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--refresh', action='store_true')
    args = parser.parse_args()
    CACHE.mkdir(exist_ok=True)
    ASSETS.mkdir(exist_ok=True)
    for f, url in FILES.items():
        if args.refresh or not (CACHE / f).exists():
            with urlopen(SOURCE + url, timeout=60) as remote:
                (CACHE / f).write_bytes(remote.read())
    data()
    chart()
    icon()
