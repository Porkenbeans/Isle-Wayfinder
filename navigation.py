"""EVRIMA's first coordinate runs south, second runs east, in centimetres."""
import json
import math
import os
import re
import time
from collections import deque
from pathlib import Path
from typing import NamedTuple

ASSETS = Path(__file__).resolve().parent / 'assets'
USER_DIR = Path(os.environ.get('LOCALAPPDATA', Path.home())) / 'IsleWayfinder'
LAYERS = {
    'regions': ('Region names', '#dee9cf', 'region'),
    'water': ('Fresh water', '#65daf1', 'drop'),
    'landmarks': ('Landmarks', '#e7d6ad', 'landmark'),
    'roads': ('Roads & trails', '#d8bc8b', 'road'),
    'sanc': ('Sanctuaries', '#89f5b2', 'shield'),
    'mz': ('Migration zones', '#fac376', 'migration'),
    'pz': ('Patrol zones', '#d5a4ff', 'zone'),
    'food': ('Foraging', '#bfdf78', 'leaf'),
    'wildlife': ('Wildlife', '#ff9979', 'paw'),
    'trail': ('My trail', '#96efcd', 'trail'),
}
DEFAULTS = {'layers': ['regions', 'water', 'landmarks', 'trail'], 'mini': True, 'size': 260,
            'corner': 'Top right', 'opacity': 92, 'radius': 800, 'key': 'M', 'auto_tab': True,
            'refresh_on_map': True, 'region': None, 'clipboard': True, 'target': None}
KEYS = ('M', 'Alt+M', 'Ctrl+M', 'F7', 'F10')
CORNERS = ('Top right', 'Top left', 'Bottom right', 'Bottom left')


class Point(NamedTuple):
    lat: float
    lon: float

    def distance(self, other):
        return math.hypot(other.lon - self.lon, other.lat - self.lat) / 100

    def bearing(self, other):
        return math.degrees(math.atan2(other.lon - self.lon, self.lat - other.lat)) % 360

    def valid(self):
        return -607000 <= self.lat <= 509000 and -505000 <= self.lon <= 607000


def metres(m):
    return f'{m:.0f} m' if m < 1000 else f'{m / 1000:.2f} km'


def course(pos, target):
    distance = pos.distance(target)
    if distance < 1:
        return 'At waypoint'
    angle = round(pos.bearing(target)) % 360
    direction = ('N', 'NE', 'E', 'SE', 'S', 'SW', 'W', 'NW')[int((angle + 22.5) // 45) % 8]
    return f'{metres(distance)}   ·   {direction}  {angle:03}°'


def age(seconds):
    if seconds < 5:
        return 'Just now'
    if seconds < 60:
        return f'{int(seconds)}s ago'
    if seconds < 3600:
        return f'{int(seconds // 60)}m ago'
    return f'{int(seconds // 3600)}h ago'


# Commas group thousands in US coordinates and separate the three values.
# Keep spaces following delimiters intact, so e.g. 123, 456 is never 123456.
_NUMBER = r'[+-]?(?:\d{1,3}(?:,\d{3})+|\d{1,7})(?:\.\d{1,9})?'
_SEP = r'(?:\s*[,;|]\s*|\s+)'
_RAW = re.compile(fr'({_NUMBER}){_SEP}({_NUMBER}){_SEP}({_NUMBER})')
_PAIR = re.compile(fr'({_NUMBER}){_SEP}({_NUMBER})')
_LABEL = re.compile(fr'\b(LAT(?:ITUDE)?|LON(?:G(?:ITUDE)?)?|ALT(?:ITUDE)?|X|Y|Z)\b\s*[.:=]*\s*({_NUMBER})', re.I)


def parse_location(text, *, ocr=False, manual=False):
    if not isinstance(text, str) or not text or len(text) > 256:
        return None
    s = text.translate(str.maketrans('−–—﹣‐', '-----')).replace('\u00a0', ' ').strip()
    s = re.sub(r'([+-])\s+(?=\d)', r'\1', s)
    s = re.sub(r'(?i)^\s*(?:asset\s*)?location\s*[:=]?\s*', '', s).strip(' ()[]\n\r')
    if ocr:
        s = re.sub(r'(?i)\ba[i1|]t\b', 'ALT', s)
        s = re.sub(r'(?i)\bl0ng?\b', 'LONG', s)
        # The Tab panel can put all three headings above the values.
        s = re.sub(r'(?i)^lat\s*:?\s+long?\s*:?\s+alt\s*:?\s+', '', s)
        s = re.sub(r'(?<=\d)\s*\.\s*(?=\d)', '.', s)
        s = re.sub(r'(?<=\d)\s+,', ',', s)
        s = re.sub(r'(?<=\d)[oO](?=\d|[.,])', '0', s)
    # A compact English triple ending in e.g. 288696.110,0 can look like
    # swapped locale punctuation. Prefer intact field boundaries.
    swapped = re.search(r'\d{1,3}\.\d{3},\d+(?:[,;]\s|\s+[A-Za-z]|$)', s)
    if swapped and not (_RAW.fullmatch(s) or _PAIR.fullmatch(s)):
        s = re.sub(r'(?<=\d)[.,](?=\d)', lambda m: '.' if m[0] == ',' else ',', s)
    if ocr and not _RAW.fullmatch(s):
        # Labels also disambiguate thousands groups without a decimal part.
        if _LABEL.search(s):
            s = re.sub(r'(?<=\d),\s+(?=\d{3}\b)', ',', s)
        else:
            s = re.sub(r'(?<![.\d])(\d{1,3}),\s+(?=\d{3}\.)', r'\1,', s)
    labels = list(_LABEL.finditer(s))
    if labels:
        # The Tab panel may wrap the altitude onto another line. Use labels,
        # not word positions, and reject truncated or duplicated fields.
        if _LABEL.sub('', s).strip(' ,;|\n\t\r'):
            return None
        fields = {}
        for m in labels:
            k = m[1].lower()[:2]
            k = {'x': 'la', 'y': 'lo', 'z': 'al'}.get(k, k)
            if k in fields:
                return None
            fields[k] = m[2]
        if not {'la', 'lo'} <= fields.keys():
            return None
        parts = (fields['la'], fields['lo'])
    else:
        # Don't backtrack into a thousands group to invent a missing field.
        match = _PAIR.fullmatch(s) or _RAW.fullmatch(s)
        if not match or (match.re is _PAIR and not manual) or re.fullmatch(_NUMBER, s):
            return None
        if ocr and not ('.' in s or s.count(',') >= 3):
            return None
        parts = match.groups()[:2]
    p = Point(*(float(v.replace(',', '')) for v in parts))
    return p if p.valid() else None


class Place(NamedTuple):
    layer: str
    name: str
    pos: Point
    major: bool = False


class Atlas:
    def __init__(self):
        d = json.loads((ASSETS / 'gateway.json').read_text('utf8'))
        self.nw, self.se = Point(*d['bounds'][:2]), Point(*d['bounds'][2:])
        self.centre = Point((self.nw.lat + self.se.lat) / 2, (self.nw.lon + self.se.lon) / 2)
        self.places = [Place(key, name, Point(lat, lon), major) for key, name, lat, lon, major in d['places']]
        self.regions = [p for p in self.places if p.layer == 'regions']
        self.zones = d['zones']
        self.roads = d['roads']

    def nearest_region(self, position):
        return min(self.regions, key=lambda p: p.pos.distance(position)).name

    def search(self, query, origin):
        query = query.strip().casefold()
        found = [p for p in self.places if query in p.name.casefold()]
        return sorted(found, key=lambda p: (p.name.casefold() != query, not p.name.casefold().startswith(query),
                                           p.pos.distance(origin)))[:8]


class Preferences(dict):
    def __init__(self, path=USER_DIR / 'settings.json'):
        super().__init__(DEFAULTS, layers=DEFAULTS['layers'].copy())
        self.path = path
        try:
            d = json.loads(path.read_text('utf8'))
            if not isinstance(d, dict):
                return
            for key, default in DEFAULTS.items():
                if type(default) is bool and type(d.get(key)) is bool:
                    self[key] = d[key]
            for key, lo, hi in [('size', 180, 420), ('opacity', 35, 100), ('radius', 300, 2000)]:
                if type(d.get(key)) is int:
                    self[key] = max(lo, min(hi, d[key]))
            for key, allowed in [('key', KEYS), ('corner', CORNERS)]:
                if d.get(key) in allowed:
                    self[key] = d[key]
            if isinstance(d.get('layers'), list):
                self['layers'] = [k for k in LAYERS if k in d['layers']]
            r = d.get('region')
            if (isinstance(r, list) and len(r) == 4 and all(type(n) in (int, float) and 0 <= n <= 1 for n in r)
                    and 0 < r[2] <= 1.001 - r[0] and 0 < r[3] <= 1.001 - r[1]):
                self['region'] = r
                # Older builds wrote ocr=false until the user had drawn a box.
                # Only carry over an explicit pause on an already configured box.
                if 'auto_tab' not in d and d.get('ocr') is False:
                    self['auto_tab'] = False
            t = d.get('target')
            if isinstance(t, list) and len(t) == 3 and isinstance(t[0], str) and Point(*t[1:]).valid():
                self['target'] = t
        except (OSError, ValueError, TypeError):
            pass

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp = self.path.with_suffix('.tmp')
        temp.write_text(json.dumps(self, indent=2), 'utf8')
        temp.replace(self.path)


class Navigation:
    def __init__(self, settings):
        self.prefs = settings
        self.trail = deque(maxlen=500)
        self.position = None
        self.updated = 0
        self.source = ''
        self.target = None
        self.target_name = ''
        if t := settings['target']:
            self.target_name, self.target = t[0], Point(*t[1:])

    def locate(self, p, source):
        now = time.monotonic()
        # Keep discontinuities (respawns, long breaks) out of the drawn trail.
        if self.position and (now - self.updated > 600 or p.distance(self.position) > 2500):
            self.trail.clear()
        if not self.trail or p.distance(self.trail[-1]) >= 2:
            self.trail.append(p)
        self.position, self.source, self.updated = p, source, now

    def pin(self, point=None, name='Waypoint'):
        self.target, self.target_name = point, name
        self.prefs['target'] = [name, *point] if point else None
        self.prefs.save()

    def reset(self):
        self.trail.clear()
        self.position = None
