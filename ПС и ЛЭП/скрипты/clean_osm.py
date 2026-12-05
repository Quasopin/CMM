"""Аудит и очистка выгрузки OpenStreetMap: ПС и ЛЭП Казахстана.

Читает папку «ПС и ЛЭП/исходные»: общее.kmz с правками Мади, 35кВ.kml, all_substations.json.
Пишет в «ПС и ЛЭП/очищено»: KML по классам напряжения, таблицы, сеть для модели, допущения и отчёт.
Только стандартная библиотека Python.

Запуск: python clean_osm.py "путь к папке ПС и ЛЭП"
Данные OpenStreetMap, лицензия ODbL, при публикации нужна атрибуция.
"""
import collections
import csv
import json
import math
import os
import re
import sys
import zipfile
import xml.etree.ElementTree as ET

K = '{http://www.opengis.net/kml/2.2}'
STD_KV = [1150, 500, 330, 220, 154, 110, 60, 35, 20, 15, 10, 6, 3, 0.4]
# Радиус примыкания конца ЛЭП к точке ПС, м: точка стоит в центре ограды, ЛЭП кончается у портала
R_ATTACH = {35: 400, 110: 700, 220: 1000, 330: 1200, 500: 1500, 1150: 2000}
R_SNAP = 25        # концы участков ЛЭП считаются одним узлом
R_DUP_PS = 150     # дубли точек ПС
R_DUP_BIG = 1000   # дубли ПС 220 кВ и выше одного класса
R_GAP = 1000       # разрыв оцифровки между тупиками одного класса
R_PASS = 200       # ЛЭП проходит через ПС, а не кончается на ней
# Энергоузел по области: допущение, поправить у Мади
ENERGY_NODE = {
    'Акмолинская область': 'Акмолинский', 'город Астана': 'Акмолинский',
    'Северо-Казахстанская область': 'Северо-Казахстанский', 'Костанайская область': 'Костанайский',
    'Павлодарская область': 'Павлодар-Экибастузский', 'Карагандинская область': 'Карагандинский',
    'Улытауская область': 'Жезказганский', 'Восточно-Казахстанская область': 'Восточно-Казахстанский',
    'Абайская область': 'Семейский', 'Алматинская область': 'Алматинский', 'город Алматы': 'Алматинский',
    'Жетысуская область': 'Талдыкорганский', 'Жамбылская область': 'Жамбылский',
    'Туркестанская область': 'Шымкентский', 'город Шымкент': 'Шымкентский',
    'Кызылординская область': 'Кызылординский', 'Актюбинская область': 'Актюбинский',
    'Западно-Казахстанская область': 'Западно-Казахстанский', 'Атырауская область': 'Атырауский',
    'Мангистауская область': 'Мангистауский',
}
ZONE = {'Актюбинская область': 'Актюбинская', 'Западно-Казахстанская область': 'Западная',
        'Атырауская область': 'Западная', 'Мангистауская область': 'Западная',
        'Алматинская область': 'Южная', 'город Алматы': 'Южная', 'Жетысуская область': 'Южная',
        'Жамбылская область': 'Южная', 'Туркестанская область': 'Южная', 'город Шымкент': 'Южная',
        'Кызылординская область': 'Южная'}
COLORS = {1150: 'ff800080', 500: 'ff0000ff', 330: 'ff0080ff', 220: 'ffff0000', 110: 'ff00ffff',
          60: 'ff00a5ff', 35: 'ff00ff00'}

LAT0 = math.radians(48.0)


def xy(lon, lat):
    return lon * 111320.0 * math.cos(LAT0), lat * 110574.0


def dist(a, b):
    """Расстояние в метрах по формуле гаверсинусов между точками lon, lat."""
    lo1, la1, lo2, la2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * 6371000 * math.asin(min(1.0, math.sqrt(h)))


def length_km(coords):
    return sum(dist(coords[i], coords[i + 1]) for i in range(len(coords) - 1)) / 1000.0


class Grid:
    """Сетка для поиска соседей в радиусе."""

    def __init__(self, cell=2000.0):
        self.cell = cell
        self.d = collections.defaultdict(list)

    def key(self, lon, lat):
        x, y = xy(lon, lat)
        return int(x // self.cell), int(y // self.cell)

    def add(self, lon, lat, obj):
        self.d[self.key(lon, lat)].append(((lon, lat), obj))

    def near(self, lon, lat, r):
        kx, ky = self.key(lon, lat)
        n = int(r // self.cell) + 1
        out = []
        for i in range(kx - n, kx + n + 1):
            for j in range(ky - n, ky + n + 1):
                for p, o in self.d.get((i, j), ()):
                    dd = dist((lon, lat), p)
                    if dd <= r:
                        out.append((dd, o))
        out.sort(key=lambda t: t[0])
        return out


def snap_kv(v):
    if v is None:
        return None
    best = min(STD_KV, key=lambda s: abs(s - v) / s)
    return best if abs(best - v) / best < 0.15 else round(v, 1)


def kv_from_volts(text):
    out = []
    for p in re.split(r'[;,_\\/]+', text or ''):
        p = p.strip()
        try:
            v = float(p)
        except ValueError:
            continue
        out.append(volts_to_kv(p, v))
    return [snap_kv(v) for v in out if v and v > 0]


def volts_to_kv(text, v):
    """OSM хранит вольты; встречаются киловольты и склеенные классы вроде 1103 или 22011."""
    if v >= 1000:
        kv = v / 1000.0
    elif v in (230, 380, 400):
        kv = v / 1000.0
    else:
        kv = v
    if kv > 1200:
        digits = re.sub(r'\D', '', text)
        for s in (1150, 500, 330, 220, 110, 35):
            if digits.startswith(str(s)):
                return s
        return None
    return kv


RX_NAME_KV = re.compile(r'(\d{1,4}(?:[.,]\d+)?)\s*(?:/\s*\d+(?:[.,]\d+)?\s*)*к+\s*в', re.I)
RX_LOW = re.compile(r'(^|[^а-яa-z])(к?тп|зтп|мтп|ктпн|рп|трп|тп-|ктп-)', re.I)


def kv_from_name(name):
    m = RX_NAME_KV.search(name or '')
    if m:
        v = volts_to_kv(m.group(1), float(m.group(1).replace(',', '.')))
        return snap_kv(v) if v else None
    return None


def walk(el, path):
    for ch in el:
        if ch.tag in (K + 'Folder', K + 'Document'):
            yield from walk(ch, path + [ch.findtext(K + 'name') or ''])
        elif ch.tag == K + 'Placemark':
            yield path, ch


def coords_of(pm):
    t = pm.findtext('.//' + K + 'coordinates') or ''
    return [tuple(float(v) for v in p.split(',')[:2]) for p in t.split()]


def load(src):
    root = ET.fromstring(zipfile.ZipFile(os.path.join(src, 'общее.kmz')).read('doc.kml'))
    pts, ways = [], []
    for path, pm in walk(root, []):
        c = coords_of(pm)
        if pm.find('.//' + K + 'Point') is not None:
            pts.append({'name': (pm.findtext(K + 'name') or '').strip(), 'folder': path[-1],
                        'group': path[-2] if len(path) > 1 else '', 'desc': pm.findtext(K + 'description') or '',
                        'lon': c[0][0], 'lat': c[0][1]})
        elif len(c) >= 2:
            ways.append(({x.get('name'): x.findtext(K + 'value') for x in pm.iter(K + 'Data')}, c))
    root35 = ET.parse(os.path.join(src, '35кВ.kml')).getroot()
    for _, pm in walk(root35, []):
        c = coords_of(pm)
        if len(c) >= 2:
            ways.append(({x.get('name'): x.findtext(K + 'value') for x in pm.iter(K + 'Data')}, c))
    raw = json.load(open(os.path.join(src, 'all_substations.json'), encoding='utf-8'))['elements']
    return pts, ways, raw


class Log:
    def __init__(self):
        self.rows = []
        self.cnt = collections.Counter()

    def add(self, group, obj, was, now, why, lon=None, lat=None):
        self.cnt[group] += 1
        self.rows.append([group, obj, was, now, why,
                          '' if lat is None else f'{lat:.6f}', '' if lon is None else f'{lon:.6f}'])


def build_stations(pts, raw, log):
    tags_by_xy = {}
    for e in raw:
        lat = e.get('lat') or (e.get('center') or {}).get('lat')
        lon = e.get('lon') or (e.get('center') or {}).get('lon')
        if lat is not None:
            tags_by_xy[(round(lon, 5), round(lat, 5))] = (f"{e['type']}/{e['id']}", e.get('tags', {}))
    st = []
    for p in pts:
        osm_id, tags = tags_by_xy.get((round(p['lon'], 5), round(p['lat'], 5)), ('', {}))
        s = {'name': p['name'] if p['name'] not in ('-', '?', '') else '', 'lon': p['lon'], 'lat': p['lat'],
             'osm': osm_id, 'traction': 'Тяговая' in p['folder'] or 'тягов' in p['name'].lower()
             or tags.get('substation') == 'traction', 'kv': None, 'src': 'нет', 'all_kv': [],
             'names': [p['name']] if p['name'] not in ('-', '?', '') else [], 'flags': []}
        if p['group'] == 'ПС':  # ручная сортировка Мади
            m = re.search(r'(\d+)\s*кВ', p['folder'])
            if m:
                s['kv'], s['src'], s['prio'] = float(m.group(1)), 'Мади', 3
            else:
                s['kv'], s['src'], s['prio'] = kv_from_name(p['name']), 'Мади НДИ', 3
                if s['kv']:
                    s['flags'].append('класс со знаком вопроса у Мади')
        else:
            vv = kv_from_volts(tags.get('voltage') or p['desc'].replace('Напряжение:', ''))
            if vv:
                s['kv'], s['all_kv'], s['src'], s['prio'] = max(vv), sorted(set(vv), reverse=True), 'OSM', 2
            else:
                s['kv'], s['prio'] = kv_from_name(p['name']), 1 if p['name'] not in ('-', '') else 0
                s['src'] = 'название' if s['kv'] else 'нет'
                if not s['kv'] and (RX_LOW.search(p['name']) or tags.get('substation') in
                                    ('minor_distribution', 'distribution')):
                    s['low_hint'] = True
        if s['kv'] is not None:
            s['kv'] = snap_kv(s['kv'])
        st.append(s)
    # дубли точек
    g = Grid(500)
    order = sorted(range(len(st)), key=lambda i: -st[i]['prio'])
    keep = []
    for i in order:
        s = st[i]
        hit = None
        for d, j in g.near(s['lon'], s['lat'], R_DUP_BIG):
            k = keep[j]
            if d > R_DUP_PS and not (s['kv'] and s['kv'] == k['kv'] and s['kv'] >= 220):
                continue
            if s['src'] == 'Мади' and k['src'] == 'Мади':
                if d < 30:
                    hit = j
                    break
                log.add('ПС близко друг к другу, обе у Мади', k['names'][0] if k['names'] else '?',
                        s['names'][0] if s['names'] else '?', 'оставлены обе', f'{d:.0f} м', s['lon'], s['lat'])
                continue
            hit = j
            break
        if hit is None:
            g.add(s['lon'], s['lat'], len(keep))
            keep.append(s)
        else:
            k = keep[hit]
            for n in s['names']:
                if n not in k['names']:
                    k['names'].append(n)
            k['osm'] = k['osm'] or s['osm']
            if k['kv'] is None and s['kv'] is not None:
                k['kv'], k['src'] = s['kv'], s['src']
            elif s['kv'] and k['kv'] and s['kv'] > k['kv'] and s['src'] == 'OSM' and k['src'] != 'Мади':
                k['kv'] = s['kv']
            if s['kv'] and k['kv'] and s['kv'] != k['kv']:
                k['flags'].append(f'дубль с другим классом {s["kv"]:g} кВ')
            log.add('Дубль точки ПС объединён', k['names'][0] if k['names'] else '?',
                    s['names'][0] if s['names'] else '?', 'одна ПС', f'точки ближе {R_DUP_PS} м', s['lon'], s['lat'])
    for i, s in enumerate(keep):
        s['id'] = f'PS{i + 1:04d}'
        s['lines'] = []
    return keep


def build_ways(ways, log):
    out, seen_id, seen_geo = [], set(), set()
    for tags, c in ways:
        oid = tags.get('@id', '')
        if oid in seen_id:
            log.add('Дубль ЛЭП удалён', oid, '', 'удалён', 'тот же OSM id', *c[0])
            continue
        geo = tuple((round(a, 5), round(b, 5)) for a, b in c)
        if geo in seen_geo or geo[::-1] in seen_geo:
            log.add('Дубль ЛЭП удалён', oid, '', 'удалён', 'та же трасса', *c[0])
            continue
        seen_id.add(oid)
        seen_geo.add(geo)
        if tags.get('line') in ('busbar', 'bay'):
            log.add('Ошиновка ПС исключена', oid, tags.get('line'), 'исключена', 'не ЛЭП', *c[0])
            continue
        kvs = kv_from_volts(tags.get('voltage'))
        if not kvs:
            log.add('ЛЭП без напряжения исключена', oid, tags.get('voltage', ''), 'исключена', '', *c[0])
            continue
        circ = tags.get('circuits')
        try:
            circ = int(circ)
        except (TypeError, ValueError):
            circ = 2 if tags.get('cables') in ('6', '12') else 1
        w = {'osm': [oid], 'kv': max(kvs), 'coords': c, 'circuits': circ, 'name': tags.get('name', ''),
             'flags': [], 'disused': bool(tags.get('disused') or tags.get('disused:route'))}
        if len(set(kvs)) > 1:
            w['flags'].append('на опорах цепи разного напряжения ' + '/'.join(f'{v:g}' for v in kvs))
        if tags.get('location') in ('underground', 'underwater'):
            w['flags'].append('кабель')
        if tags.get('fixme'):
            w['flags'].append('fixme в OSM')
        out.append(w)
    return out


def split_ways(ways, stations, log):
    """Резка участков в промежуточной точке: отпайка от середины участка и проход через ПС."""
    ends = Grid(500)
    for wi, w in enumerate(ways):
        ends.add(*w['coords'][0], (wi, 0))
        ends.add(*w['coords'][-1], (wi, 1))
    sg = Grid(2000)
    for s in stations:
        sg.add(s['lon'], s['lat'], s)
    cuts = collections.defaultdict(set)
    for wi, w in enumerate(ways):
        c = w['coords']
        for vi in range(1, len(c) - 1):
            for d, (wj, _) in ends.near(c[vi][0], c[vi][1], R_SNAP):
                if wj != wi:
                    cuts[wi].add(vi)
                    break
            if vi in cuts[wi]:
                continue
            if dist(c[vi], c[0]) < 1500 or dist(c[vi], c[-1]) < 1500:
                continue
            for d, s in sg.near(c[vi][0], c[vi][1], R_PASS):
                if s['kv'] and s['src'] in ('Мади', 'OSM') and s['kv'] >= w['kv'] and s['kv'] >= 35:
                    cuts[wi].add(vi)
                    log.add('ЛЭП проходит через ПС, разрезана', w['osm'][0], 'один участок',
                            'заход и выход на ' + (s['names'][0] if s['names'] else s['id']),
                            f'промежуточная точка в {d:.0f} м от ПС', c[vi][0], c[vi][1])
                    break
    out = []
    for wi, w in enumerate(ways):
        idx = sorted(cuts.get(wi, ()))
        if not idx:
            out.append(w)
            continue
        b = 0
        for vi in idx + [len(w['coords']) - 1]:
            part = dict(w, coords=w['coords'][b:vi + 1], flags=list(w['flags']))
            if len(part['coords']) >= 2:
                out.append(part)
            b = vi
    return out


def topology(ways, stations, log):
    # узлы концов
    g = Grid(500)
    nodes = []  # {'lon','lat','ends':[(wi,side)], 'ps':None}
    for wi, w in enumerate(ways):
        for side in (0, 1):
            p = w['coords'][0 if side == 0 else -1]
            hit = g.near(p[0], p[1], R_SNAP)
            if hit:
                nodes[hit[0][1]]['ends'].append((wi, side))
            else:
                g.add(p[0], p[1], len(nodes))
                nodes.append({'lon': p[0], 'lat': p[1], 'ends': [(wi, side)], 'ps': None})
    sg = Grid(2000)
    for s in stations:
        sg.add(s['lon'], s['lat'], s)

    def node_kv(n):
        return max(ways[wi]['kv'] for wi, _ in n['ends'])

    def attach(n, r, flag):
        kv = node_kv(n)
        cand = sg.near(n['lon'], n['lat'], r)
        ok = [(d, s) for d, s in cand if s['kv'] is None or s['kv'] >= kv]
        low = [(d, s) for d, s in cand if s['kv'] is not None and kv / 3.2 <= s['kv'] < kv]
        if ok:
            n['ps'] = ok[0][1]
        elif low:
            n['ps'] = low[0][1]
            n['low'] = True
        if n['ps'] is not None and flag:
            log.add('Дальнее примыкание ЛЭП к ПС', ways[n['ends'][0][0]]['osm'][0], 'конец ЛЭП без ПС',
                    n['ps']['names'][0] if n['ps']['names'] else n['ps']['id'],
                    f'ПС в {dist((n["lon"], n["lat"]), (n["ps"]["lon"], n["ps"]["lat"])):.0f} м',
                    n['lon'], n['lat'])

    for n in nodes:
        attach(n, R_ATTACH.get(int(node_kv(n)) if node_kv(n) in R_ATTACH else 110, 700), False)
    # тупики: дальнее примыкание и разрывы оцифровки
    dead = [n for n in nodes if n['ps'] is None and len(n['ends']) == 1]
    dg = Grid(1000)
    for i, n in enumerate(dead):
        dg.add(n['lon'], n['lat'], i)
    merged = set()
    for i, n in enumerate(dead):
        if i in merged:
            continue
        for d, j in dg.near(n['lon'], n['lat'], R_GAP):
            m = dead[j]
            if j == i or j in merged or node_kv(m) != node_kv(n) or m['ends'][0][0] == n['ends'][0][0]:
                continue
            n['ends'] += m['ends']
            m['ends'] = []
            merged.update((i, j))
            log.add('Разрыв оцифровки ЛЭП закрыт', ways[n['ends'][0][0]]['osm'][0],
                    f'тупики в {d:.0f} м', 'соединены', f'одно напряжение {node_kv(n):g} кВ', n['lon'], n['lat'])
            break
    nodes = [n for n in nodes if n['ends']]
    for n in nodes:
        if n['ps'] is None and len(n['ends']) == 1:
            kv = node_kv(n)
            attach(n, 3 * R_ATTACH.get(int(kv), 700), True)
    for n in nodes:
        if n.get('low'):
            n['ps']['flags'].append('к ПС подходит ЛЭП выше её класса')
    return nodes


def chains(ways, nodes, log):
    """Логические ЛЭП: цепочки участков между ПС, отпайками и тупиками."""
    for i, n in enumerate(nodes):
        n['i'] = i
    at = {}
    for n in nodes:
        for wi, side in n['ends']:
            at[(wi, side)] = n
    used = set()
    lines = []

    def terminal(n):
        return n['ps'] is not None or len(n['ends']) != 2

    def run(start, wi, side):
        seg, n = [], start
        while True:
            used.add(wi)
            seg.append((wi, side))
            n = at[(wi, 1 - side)]
            if terminal(n) or n is start:
                return seg, n
            nxt = [(w, s) for w, s in n['ends'] if w != wi]
            if not nxt or nxt[0][0] in used:
                return seg, n
            wi, side = nxt[0]

    for n in nodes:
        if not terminal(n):
            continue
        for wi, side in n['ends']:
            if wi not in used:
                seg, m = run(n, wi, side)
                lines.append((n, m, seg))
    for wi in range(len(ways)):
        if wi not in used:  # кольцо без концов
            seg, m = run(at[(wi, 0)], wi, 0)
            lines.append((at[(wi, 0)], m, seg))
    out = []
    for a, b, seg in lines:
        coords = []
        bykv = collections.Counter()
        osm, flags, names, circ, disused = [], [], [], [], False
        for wi, side in seg:
            w = ways[wi]
            c = w['coords'] if side == 0 else w['coords'][::-1]
            coords += c if not coords else c[1:]
            bykv[w['kv']] += length_km(w['coords'])
            osm += [o for o in w['osm'] if o not in osm]
            flags += [f for f in w['flags'] if f not in flags]
            if w['name'] and w['name'] not in names:
                names.append(w['name'])
            circ.append(w['circuits'])
            disused = disused or w['disused']
        kv = bykv.most_common(1)[0][0]
        if len(bykv) > 1:
            log.add('Участки ЛЭП разного напряжения в одной линии', osm[0],
                    '/'.join(f'{v:g}' for v in bykv), f'{kv:g}', 'по большей длине', *coords[0])
            flags.append('напряжение участков приведено к одному')
        if a['ps'] is not None and a['ps'] is b['ps']:
            log.add('Участок внутри ПС исключён', osm[0], f'{length_km(coords):.2f} км', 'исключён',
                    'оба конца на одной ПС', *coords[0])
            continue
        out.append({'a': a, 'b': b, 'kv': kv, 'coords': coords, 'osm': osm, 'flags': flags,
                    'osm_name': '; '.join(names),
                    'circuits': max(set(circ), key=circ.count), 'disused': disused,
                    'len': length_km(coords)})
    return out


def classify(lines, stations, nodes, log):
    for s in stations:
        s['lines'] = []
    for ln in lines:
        for end in (ln['a'], ln['b']):
            if end['ps'] is not None:
                end['ps']['lines'].append(ln)
    # напряжение ЛЭП выше обеих ПС с известным классом: ЛЭП ошибочна
    for ln in lines:
        pa, pb = ln['a']['ps'], ln['b']['ps']
        if pa and pb and pa is not pb and pa['kv'] and pb['kv'] and pa['src'] != 'нет' and pb['src'] != 'нет':
            top = max(pa['kv'], pb['kv'])
            if ln['kv'] > top and top >= 35:
                log.add('Напряжение ЛЭП исправлено по ПС на концах', ln['osm'][0], f'{ln["kv"]:g}', f'{top:g}',
                        f'обе ПС ниже: {pa["kv"]:g} и {pb["kv"]:g} кВ', *ln['coords'][0])
                ln['kv'] = top
                ln['flags'].append('напряжение исправлено по ПС')
    for s in stations:
        top = max((ln['kv'] for ln in s['lines']), default=None)
        if top is None:
            continue
        if s['kv'] is None:
            log.add('Класс ПС определён по ЛЭП', s['names'][0] if s['names'] else s['id'], 'не определён',
                    f'{top:g}', 'наибольшее напряжение подходящих ЛЭП', s['lon'], s['lat'])
            s['kv'], s['src'] = top, 'по ЛЭП'
        elif top > s['kv']:
            log.add('Класс ПС поднят по ЛЭП', s['names'][0] if s['names'] else s['id'], f'{s["kv"]:g}',
                    f'{top:g}', f'класс был от источника: {s["src"]}', s['lon'], s['lat'])
            s['flags'].append(f'класс поднят с {s["kv"]:g} кВ')
            s['kv'], s['src'] = top, s['src'] + ', поднят по ЛЭП'
    for s in stations:
        if s['lines']:
            continue
        nm = s['names'][0] if s['names'] else s['id']
        if s['kv'] is None:
            s['cat'] = 'ниже 35 кВ по названию' if s.get('low_hint') else 'класс не определён'
            log.add('ПС без связей и без класса', nm, '', s['cat'], 'вероятно ТП или РП 6–10 кВ', s['lon'], s['lat'])
        elif s['kv'] >= 35:
            log.add('ПС 35 кВ и выше без ЛЭП в OSM', nm, f'{s["kv"]:g}', 'оставлена без связей',
                    'ЛЭП нет в выгрузке', s['lon'], s['lat'])
    # отпайки и тупики
    for n in nodes:
        if n['ps'] is None:
            n['kind'] = 'тупик' if len(n['ends']) == 1 else 'отпайка'
    for ln in lines:
        dead = [e for e in (ln['a'], ln['b']) if e['ps'] is None and e['kind'] == 'тупик']
        ln['in_service'] = not dead and not ln['disused'] and ln['a'] is not ln['b']
        ln['loop'] = ln['a'] is ln['b']
        if dead:
            log.add('ЛЭП с концом без ПС, отключена', ln['osm'][0], 'тупик', 'не в работе',
                    f'{len(dead)} конец без ПС', *ln['coords'][0])
        elif ln['disused']:
            log.add('ЛЭП выведена из работы в OSM, отключена', ln['osm'][0], 'disused', 'не в работе', '',
                    *ln['coords'][0])
    kvset = collections.defaultdict(set)
    for ln in lines:
        for e in (ln['a'], ln['b']):
            if e['ps'] is None:
                kvset[e['i']].add(ln['kv'])
    for n in nodes:
        if n['ps'] is None and n['kind'] == 'отпайка' and len(kvset[n['i']]) > 1:
            log.add('Отпайка соединяет ЛЭП разного напряжения', '', '/'.join(f'{v:g}' for v in kvset[n['i']]),
                    'оставлено', 'нет ПС в узле, проверить', n['lon'], n['lat'])


class Bounds:
    """Границы из исходные/границы.json: admin_level 4 область, 6 район, 8 сельский округ."""

    LEVEL = {'4': 'область', '6': 'район', '8': 'округ'}

    def __init__(self, path):
        self.polys = []
        if not os.path.exists(path):
            return
        for e in json.load(open(path, encoding='utf-8')).get('elements', []):
            tags = e.get('tags', {})
            lvl = self.LEVEL.get(tags.get('admin_level'))
            name = tags.get('name:ru') or tags.get('name') or ''
            if not lvl or not name:
                continue
            mem = [m for m in e.get('members', []) if m.get('type') == 'way' and m.get('geometry')]
            outer = rings_of([[(q['lon'], q['lat']) for q in m['geometry']] for m in mem if m.get('role') != 'inner'])
            inner = rings_of([[(q['lon'], q['lat']) for q in m['geometry']] for m in mem if m.get('role') == 'inner'])
            if outer:
                bb = (min(q[0] for r in outer for q in r), min(q[1] for r in outer for q in r),
                      max(q[0] for r in outer for q in r), max(q[1] for r in outer for q in r))
                self.polys.append((lvl, name, outer, inner, bb))

    def at(self, lon, lat):
        out = {}
        for lvl, name, rings, holes, bb in self.polys:
            if lvl in out or not (bb[0] <= lon <= bb[2] and bb[1] <= lat <= bb[3]):
                continue
            if sum(inside(lon, lat, r) for r in rings) % 2 and not any(inside(lon, lat, h) for h in holes):
                out[lvl] = name
        return out


def rings_of(parts):
    """Склеить участки границы в замкнутые кольца."""
    parts = [list(q) for q in parts if len(q) >= 2]
    rings = []
    while parts:
        ring = parts.pop()
        changed = True
        while ring[0] != ring[-1] and changed:
            changed = False
            for i, q in enumerate(parts):
                if q[0] == ring[-1]:
                    ring += q[1:]
                elif q[-1] == ring[-1]:
                    ring += q[::-1][1:]
                elif q[-1] == ring[0]:
                    ring = q + ring[1:]
                elif q[0] == ring[0]:
                    ring = q[::-1] + ring[1:]
                else:
                    continue
                parts.pop(i)
                changed = True
                break
        if len(ring) >= 4:
            rings.append(ring)
    return rings


def inside(x, y, ring):
    c = False
    j = len(ring) - 1
    for i in range(len(ring)):
        xi, yi = ring[i]
        xj, yj = ring[j]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
            c = not c
        j = i
    return c


class Places:
    """Расположение: по границам OSM, если они скачаны, иначе по ближайшей ПС из прошлого анализа."""

    def __init__(self, path, bounds=None):
        self.bounds = bounds
        self.g = Grid(5000)
        if not os.path.exists(path):
            return
        with open(path, encoding='utf-8-sig') as f:
            r = csv.reader(f, delimiter=';')
            next(r)
            for row in r:
                try:
                    self.g.add(float(row[8]), float(row[7]), (row[4], row[5], row[6]))
                except (ValueError, IndexError):
                    pass

    def at(self, lon, lat):
        hit = self.g.near(lon, lat, 2000) or self.g.near(lon, lat, 30000)
        res = {'область': '', 'район': '', 'округ': '', 'местность': '', 'точность': 'нет'}
        if hit:
            d, (obl, rn, loc) = hit[0]
            res.update({'область': obl, 'район': rn, 'местность': loc,
                        'точность': 'по прошлому анализу' if d < 2000 else f'по соседней ПС в {d / 1000:.0f} км'})
        if self.bounds and self.bounds.polys:
            b = self.bounds.at(lon, lat)
            if b.get('область'):
                res.update(b)
                res['точность'] = 'по границам OSM'
            else:
                res.update({'область': 'За пределами Казахстана', 'район': '', 'округ': '',
                            'точность': 'вне границ OSM'})
        return res


def place_cols(p):
    obl = p['область']
    return [obl, p['район'], p.get('округ', ''), ENERGY_NODE.get(obl, ''), ZONE.get(obl, 'Северная' if obl else '')]


def kml_doc(name, body, styles):
    st = ''.join(f'<Style id="{k}"><IconStyle><color>{c}</color><scale>1.0</scale></IconStyle>'
                 f'<LineStyle><color>{c}</color><width>2</width></LineStyle></Style>' for k, c in styles.items())
    return ('<?xml version="1.0" encoding="UTF-8"?><kml xmlns="http://www.opengis.net/kml/2.2"><Document>'
            f'<name>{esc(name)}</name><description>Данные OpenStreetMap, лицензия ODbL</description>'
            f'{st}{body}</Document></kml>')


def esc(t):
    return str(t).replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')


def ext(d):
    return '<ExtendedData>' + ''.join(f'<Data name="{esc(k)}"><value>{esc(v)}</value></Data>'
                                      for k, v in d.items()) + '</ExtendedData>'


def kv_label(kv):
    return 'класс не определён' if kv is None else f'{kv:g} кВ'


def main(base):
    src = os.path.join(base, 'исходные')
    out = os.path.join(base, 'очищено')
    os.makedirs(os.path.join(out, 'ПС'), exist_ok=True)
    os.makedirs(os.path.join(out, 'ЛЭП'), exist_ok=True)
    log = Log()
    pts, raw_ways, raw = load(src)
    stations = build_stations(pts, raw, log)
    ways = build_ways(raw_ways, log)
    ways = split_ways(ways, stations, log)
    nodes = topology(ways, stations, log)
    lines = chains(ways, nodes, log)
    classify(lines, stations, nodes, log)
    places = Places(os.path.join(base, 'Анализ по областям', 'ПС_по_областям.csv'),
                    Bounds(os.path.join(src, 'границы.json')))

    for s in stations:
        s['place'] = places.at(s['lon'], s['lat'])
        if not s['names']:
            s['names'] = [f'ПС {s["kv"]:g} кВ б/н {s["id"]}' if s['kv'] else f'ПС б/н {s["id"]}']
    for n in nodes:
        if n['ps'] is None:
            n['id'] = f'{"T" if n["kind"] == "отпайка" else "D"}{n["i"] + 1:05d}'
    def end_name(e):
        return e['ps']['names'][0] if e['ps'] else e['kind'] + ' ' + e['id']
    def end_id(e):
        return e['ps']['id'] if e['ps'] else e['id']
    for i, ln in enumerate(sorted(lines, key=lambda l: (-l['kv'], -l['len']))):
        ln['id'] = f'L{i + 1:05d}'
        ln['name'] = f'ВЛ {ln["kv"]:g} кВ {end_name(ln["a"])} – {end_name(ln["b"])}'
        mids = ln['coords'][::max(1, len(ln['coords']) // 10)] + [ln['coords'][-1]]
        pl = [places.at(*p) for p in mids]
        ln['place'] = {k: ', '.join(dict.fromkeys(p[k] for p in pl if p[k])) for k in ('область', 'район', 'округ')}
    # компоненты связности по ЛЭП в работе
    parent = {}
    def find(x):
        while parent.setdefault(x, x) != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    for ln in lines:
        if ln['in_service']:
            parent[find(end_id(ln['a']))] = find(end_id(ln['b']))
    comp = collections.defaultdict(list)
    for ln in lines:
        if ln['in_service']:
            comp[find(end_id(ln['a']))].append(ln)
    for ln in lines:
        ln['island'] = ''
    islands = sorted(comp.values(), key=lambda c: -sum(l['len'] for l in c))
    for k, c in enumerate(islands):
        for ln in c:
            ln['island'] = k + 1

    # --- ПС по классам
    hdr_ps = ['Код', 'Название', 'Класс кВ', 'Класс по', 'Тяговая', 'Область', 'Район', 'Сельский округ',
              'Энергоузел', 'Зона ЕЭС', 'Точность расположения', 'Число ЛЭП', 'Замечания', 'Другие названия',
              'OSM', 'Широта', 'Долгота']
    def ps_row(s):
        return [s['id'], s['names'][0], '' if s['kv'] is None else f'{s["kv"]:g}', s['src'],
                'да' if s['traction'] else '', *place_cols(s['place']), s['place']['точность'], len(s['lines']),
                '; '.join(dict.fromkeys(s['flags'])), '; '.join(s['names'][1:]), s['osm'],
                f'{s["lat"]:.6f}', f'{s["lon"]:.6f}']
    def ps_group(s):
        if s['kv'] is None:
            return 'ПС ниже 35 кВ' if s.get('low_hint') else 'ПС класс не определён'
        return f'ПС {s["kv"]:g} кВ' if s['kv'] >= 35 else 'ПС ниже 35 кВ'
    groups = collections.defaultdict(list)
    for s in stations:
        groups[ps_group(s)].append(s)
    write_csv(os.path.join(out, 'таблица ПС.csv'), hdr_ps,
              [ps_row(s) for s in sorted(stations, key=lambda s: (-(s['kv'] or 0), s['place']['область'],
                                                                  s['names'][0]))])
    for gname, items in groups.items():
        body = ''.join(
            f'<Placemark><name>{esc(s["names"][0])}</name><styleUrl>#c</styleUrl>'
            + ext(dict(zip(hdr_ps, ps_row(s))))
            + f'<Point><coordinates>{s["lon"]:.7f},{s["lat"]:.7f},0</coordinates></Point></Placemark>'
            for s in sorted(items, key=lambda s: (s['place']['область'], s['names'][0])))
        col = COLORS.get(int(items[0]['kv']) if items[0]['kv'] and items[0]['kv'] >= 35 else 0, 'ff808080')
        write(os.path.join(out, 'ПС', gname + '.kml'), kml_doc(gname, body, {'c': col}))

    # --- ЛЭП по классам
    hdr_ln = ['Код', 'Название', 'Класс кВ', 'Начало', 'Конец', 'Длина км', 'Цепей', 'В работе', 'Область',
              'Район', 'Сельский округ', 'Энергоузел', 'Зона ЕЭС', 'Остров', 'Замечания', 'Название в OSM', 'OSM']
    def ln_row(ln):
        obl = ln['place']['область']
        first = obl.split(', ')[0] if obl else ''
        return [ln['id'], ln['name'], f'{ln["kv"]:g}', end_id(ln['a']), end_id(ln['b']), f'{ln["len"]:.2f}',
                ln['circuits'], 'да' if ln['in_service'] else 'нет', obl, ln['place']['район'], ln['place']['округ'],
                ', '.join(dict.fromkeys(ENERGY_NODE[o] for o in obl.split(', ') if o in ENERGY_NODE)),
                ZONE.get(first, 'Северная' if first else ''), ln['island'], '; '.join(ln['flags']),
                ln['osm_name'], ' '.join(ln['osm'])]
    write_csv(os.path.join(out, 'таблица ЛЭП.csv'), hdr_ln,
              [ln_row(l) for l in sorted(lines, key=lambda l: l['id'])])
    lg = collections.defaultdict(list)
    for ln in lines:
        lg[f'ЛЭП {ln["kv"]:g} кВ'].append(ln)
    for gname, items in lg.items():
        body = ''.join(
            f'<Placemark><name>{esc(l["name"])}</name><styleUrl>#c</styleUrl>' + ext(dict(zip(hdr_ln, ln_row(l))))
            + '<LineString><tessellate>1</tessellate><coordinates>'
            + ' '.join(f'{a:.7f},{b:.7f},0' for a, b in l['coords']) + '</coordinates></LineString></Placemark>'
            for l in sorted(items, key=lambda l: l['id']))
        write(os.path.join(out, 'ЛЭП', gname + '.kml'),
              kml_doc(gname, body, {'c': COLORS.get(int(items[0]['kv']), 'ff808080')}))

    # --- сеть для модели
    used_nodes = {id(n): n for ln in lines for n in (ln['a'], ln['b']) if n['ps'] is None}
    net = {'meta': {'source': 'OpenStreetMap, лицензия ODbL, © участники OpenStreetMap',
                    'note': 'ПС: узлы с классом; отпайка и тупик: узлы без нагрузки; длины по трассе'},
           'substations': [{'id': s['id'], 'name': s['names'][0], 'kv': s['kv'], 'kv_source': s['src'],
                            'traction': s['traction'], 'lat': s['lat'], 'lon': s['lon'],
                            'oblast': s['place']['область'], 'district': s['place']['район'],
                            'rural_district': s['place']['округ'],
                            'energy_node': ENERGY_NODE.get(s['place']['область'], ''),
                            'n_lines': len(s['lines']), 'flags': s['flags']} for s in stations],
           'junctions': [{'id': n['id'], 'kind': n['kind'], 'lat': n['lat'], 'lon': n['lon']}
                         for n in used_nodes.values()],
           'lines': [{'id': l['id'], 'name': l['name'], 'kv': l['kv'], 'from': end_id(l['a']), 'to': end_id(l['b']),
                      'length_km': round(l['len'], 3), 'circuits': l['circuits'], 'in_service': l['in_service'],
                      'island': l['island'], 'osm': l['osm'], 'flags': l['flags']} for l in lines]}
    write(os.path.join(out, 'сеть РК.json'), json.dumps(net, ensure_ascii=False, indent=1))

    # --- допущения и места для проверки
    write_csv(os.path.join(out, 'допущения для проверки.csv'),
              ['Группа', 'Объект', 'Было', 'Стало', 'Основание', 'Широта', 'Долгота'], log.rows)
    folders = collections.defaultdict(list)
    for r in log.rows:
        if r[5] and r[0] != 'Дубль точки ПС объединён':
            folders[r[0]].append(r)
    body = ''.join(f'<Folder><name>{esc(g)} {len(rs)}</name>' + ''.join(
        f'<Placemark><name>{esc(r[1])}</name><description>{esc(f"{r[2]} → {r[3]}. {r[4]}")}</description>'
        f'<styleUrl>#c</styleUrl><Point><coordinates>{r[6]},{r[5]},0</coordinates></Point></Placemark>'
        for r in rs) + '</Folder>' for g, rs in sorted(folders.items()))
    write(os.path.join(out, 'места для проверки.kml'), kml_doc('Места для проверки', body, {'c': 'ff00ffff'}))

    # --- отчёт
    rep = report(stations, lines, nodes, islands, groups, lg, log)
    write(os.path.join(out, 'отчёт по качеству данных.md'), rep)
    print(rep)


def report(stations, lines, nodes, islands, groups, lg, log):
    L = ['# Отчёт по качеству данных OSM: ПС и ЛЭП Казахстана', '',
         'Источник: OpenStreetMap, лицензия ODbL.',
         'Исходники: общее.kmz с правками Мади, 35кВ.kml, all_substations.json.',
         '', '## Итог очистки', '', '| Группа | Количество |', '|---|---|']
    for g in sorted(groups, key=lambda g: -(float(re.search(r'[\d.]+', g).group()) if re.search(r'\d', g) else 0)):
        L.append(f'| {g} | {len(groups[g])} |')
    for g in sorted(lg, key=lambda g: -float(re.search(r'[\d.]+', g).group())):
        km = sum(l['len'] for l in lg[g])
        L.append(f'| {g} | {len(lg[g])} линий, {km:.0f} км |')
    on = [l for l in lines if l['in_service']]
    L += [f'| ЛЭП в работе | {len(on)} |', f'| ЛЭП не в работе | {len(lines) - len(on)} |',
          f'| Отпаечные узлы | {sum(1 for n in nodes if n["ps"] is None and n["kind"] == "отпайка")} |',
          f'| Тупики, концы ЛЭП без ПС | {sum(1 for n in nodes if n["ps"] is None and n["kind"] == "тупик")} |',
          '', '## Найденные ошибки и исправления', '', '| Группа | Количество |', '|---|---|']
    for g, c in log.cnt.most_common():
        L.append(f'| {g} | {c} |')
    L += ['', '## Острова связности', '',
          f'Всего островов из ЛЭП в работе: {len(islands)}. Первые десять по длине:', '',
          '| Остров | ЛЭП | Длина км | Классы кВ | Области |', '|---|---|---|---|---|']
    for k, c in enumerate(islands[:10]):
        kvs = sorted({l['kv'] for l in c}, reverse=True)
        obl = collections.Counter(o for l in c for o in l['place']['область'].split(', ') if o)
        L.append(f'| {k + 1} | {len(c)} | {sum(l["len"] for l in c):.0f} | {", ".join(f"{v:g}" for v in kvs)} | '
                 f'{", ".join(o for o, _ in obl.most_common(3))} |')
    small = sum(1 for c in islands if len(c) <= 2)
    L += ['', f'Мелких островов из одной-двух ЛЭП: {small}. Это обычно ЛЭП, у которых в OSM нет одной из ПС.', '',
          '## Допущения', '',
          f'- Точки ПС ближе {R_DUP_PS} м, а ПС 220 кВ и выше одного класса ближе {R_DUP_BIG} м считаются одной ПС; '
          'две ПС из ручной сортировки Мади не сливаются.',
          f'- Конец ЛЭП примыкает к ПС в радиусе 400 м для 35 кВ, 700 м для 110 кВ, 1000 м для 220 кВ, '
          '1500 м для 500 кВ: '
          'точка ПС стоит в центре ограды. Тупик ищет ПС в тройном радиусе, такие места помечены.',
          f'- Тупики одного напряжения ближе {R_GAP} м соединены как разрыв оцифровки.',
          f'- Участок, промежуточная точка которого ближе {R_PASS} м к ПС того же или старшего класса, '
          'разрезан на заход и выход.',
          '- Класс ПС без класса берётся по наибольшему напряжению подходящих ЛЭП. Класс ниже подходящей ЛЭП '
          'поднимается, кроме случая, когда обе ПС на концах ниже ЛЭП: тогда исправляется напряжение ЛЭП.',
          '- ЛЭП с концом без ПС и ЛЭП с пометкой disused в OSM оставлены, но не в работе.',
          '- ПС без связей и без класса отнесены к ниже 35 кВ, если название похоже на ТП, КТП, РП; '
          'остальные в группе класс не определён.',
          '- Область, район и сельский округ по границам OSM из исходные/границы.json, если файл скачан; '
          'иначе область и район по ближайшей ПС из прошлого анализа, сельский округ пустой. '
          'Энергоузел и зона ЕЭС назначены по области, '
          'таблица в начале скрипта.',
          '', 'Все исправления по одному с координатами: допущения для проверки.csv и места для проверки.kml.']
    return '\n'.join(L) + '\n'


def write(path, text):
    with open(path, 'w', encoding='utf-8') as f:
        f.write(text)


def write_csv(path, hdr, rows):
    with open(path, 'w', encoding='utf-8-sig', newline='') as f:
        w = csv.writer(f, delimiter=';')
        w.writerow(hdr)
        w.writerows(rows)


if __name__ == '__main__':
    main(sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(os.path.abspath(__file__)))
