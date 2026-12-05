"""Скачать границы областей, районов и сельских округов Казахстана из OpenStreetMap.

Запуск на ПК с интернетом: python скачать_границы.py "путь к папке ПС и ЛЭП"
Результат: исходные/границы.json, его читает clean_osm.py. Данные OSM, лицензия ODbL.
"""
import os
import sys
import urllib.parse
import urllib.request

Q = ('[out:json][timeout:900];area["ISO3166-1"="KZ"][admin_level=2]->.kz;'
     '(relation["boundary"="administrative"]["admin_level"~"^(4|6|8)$"](area.kz););out geom;')
URLS = ['https://overpass-api.de/api/interpreter', 'https://overpass.kumi.systems/api/interpreter']


def main(base):
    path = os.path.join(base, 'исходные', 'границы.json')
    data = urllib.parse.urlencode({'data': Q}).encode()
    for url in URLS:
        try:
            print('Скачиваю с', url, '— до 10 минут')
            req = urllib.request.Request(url, data=data, headers={'User-Agent': 'energo-calc-boundaries'})
            with urllib.request.urlopen(req, timeout=1200) as r, open(path, 'wb') as f:
                while True:
                    chunk = r.read(1 << 20)
                    if not chunk:
                        break
                    f.write(chunk)
            print('Готово:', path, os.path.getsize(path) // 1024, 'КБ')
            return
        except Exception as e:  # noqa: BLE001
            print('Не вышло:', e)
    sys.exit('Не удалось скачать границы')


if __name__ == '__main__':
    main(sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
