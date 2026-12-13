# Sestavi mobilni graf teplot (index.html) pro GitHub Pages - bezi v GitHub Actions kazdych 10 min.
# Stahne poslednich 14 dni ze Supla Cloud (token v tajemstvi SUPLA_TOKEN) a venkovni teplotu z Open-Meteo,
# pouzije korekce cidel a vyrazena-mereni.txt a vlozi data do sablona-mobil.html.
import base64, json, os, shutil, sys, time, urllib.request
from datetime import datetime
from zoneinfo import ZoneInfo

DNY = 14
CIDLA = [  # poradi = barva v grafu (1..7)
    ('tc-privod', 'TČ (přívod)', 23541),
    ('tc-zpatecka', 'TČ (zpátečka)', 23542),
    ('akumulacka-nahore', 'AN (nahoře)', 10711),
    ('akumulacka-dole', 'AN (dole)', 20664),
    ('ut-privod', 'ÚT (přívod)', 20665),
    ('ut-zpatecka', 'ÚT (zpátečka)', 14558),
    ('kotel-privod', 'Kotel (přívod)', 20666),
]
# cidlo Supla je v jimce za cidlem TC -> dorovnani na hodnoty TC (EWPE), stejne jako ve vytvor-graf.ps1
KOREKCE = {'akumulacka-nahore': 1.3, 'akumulacka-dole': 0.3}
LAT, LON = '49.577', '18.765'  # Jablunkov
TZ = ZoneInfo('Europe/Prague')
SLOZKA = os.path.dirname(os.path.abspath(__file__))


def stahni(url, hlavicky=None):
    req = urllib.request.Request(url, headers={'User-Agent': 'graf-teplot', **(hlavicky or {})})
    for pokus in range(3):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.load(r)
        except Exception as e:
            if pokus == 2:
                raise
            print(f'  opakuji ({e})')
            time.sleep(5)


def supla_server(token):
    try:
        b = token.split('.')[1]
        url = base64.b64decode(b + '=' * (-len(b) % 4)).decode().rstrip('/')
        if url.startswith('https://'):
            return url
    except Exception:
        pass
    return 'https://cloud.supla.org'


def mereni_supla(token, od):
    server = supla_server(token)
    print('Server Supla:', server)
    h = {'Authorization': 'Bearer ' + token, 'Accept': 'application/json'}
    vse = {}
    for prefix, _, cid in CIDLA:
        body, odt = {}, od
        for _ in range(10):  # API vraci max. 5000 polozek na dotaz
            data = stahni(f'{server}/api/v3/channels/{cid}/measurement-logs?order=ASC&limit=5000&afterTimestamp={odt}', h)
            for m in data:
                v = m.get('temperature')
                if v is None or v == '':
                    continue
                v = float(v)
                if v < -270:  # chyba cidla (-275)
                    continue
                body[int(m['date_timestamp'])] = round(v + KOREKCE.get(prefix, 0), 2)
            if len(data) < 5000:
                break
            odt = max(int(m['date_timestamp']) for m in data)
        vse[prefix] = body
        print(f'{prefix:18} ID{cid:<6} {len(body):5} mereni')
    return vse


def vyrad(vse):
    soubor = os.path.join(SLOZKA, 'vyrazena-mereni.txt')
    if not os.path.exists(soubor):
        return
    for r in open(soubor, encoding='utf-8-sig'):
        r = r.strip()
        if not r or r.startswith('#'):
            continue
        c = [x.strip() for x in r.split(';')]
        try:
            od = int(datetime.strptime(c[1], '%Y-%m-%d %H:%M').replace(tzinfo=TZ).timestamp())
            do = int(datetime.strptime(c[2], '%Y-%m-%d %H:%M').replace(tzinfo=TZ).timestamp())
        except Exception:
            print(f'vyrazena-mereni.txt: spatny radek "{r}"')
            continue
        kde = [x.strip() for x in c[0].split(',') if x.strip()]
        if 'vse' in kde:
            kde = list(vse)
        for p in kde:
            if p not in vse:
                print(f'vyrazena-mereni.txt: nezname cidlo "{p}"')
                continue
            pryc = [t for t in vse[p] if od <= t <= do]
            for t in pryc:
                del vse[p][t]
            if pryc:
                print(f'Vyrazeno {p:18} {len(pryc):4} mereni ({c[1]} - {c[2]})')


def venku(od, do):
    try:
        f = stahni(f'https://api.open-meteo.com/v1/forecast?latitude={LAT}&longitude={LON}&past_days={DNY + 1}'
                   '&forecast_days=1&hourly=temperature_2m&timezone=GMT&timeformat=unixtime')
        pts = [[t, v] for t, v in zip(f['hourly']['time'], f['hourly']['temperature_2m'])
               if v is not None and od - 3600 <= t <= do + 3600]
        print(f'Venku (Open-Meteo)  {len(pts):5} hodnot')
        return {'name': 'Venku (Open-Meteo, Jablunkov)', 'barva': 8, 'gap': 5400, 'pts': pts}
    except Exception as e:
        print('Venkovni teplotu se nepodarilo stahnout:', e)
        return None


def main():
    token = os.environ.get('SUPLA_TOKEN', '').strip()
    if not token:
        sys.exit('Chybi tajemstvi SUPLA_TOKEN (Settings -> Secrets and variables -> Actions).')
    od = int(time.time()) - (DNY + 1) * 86400
    vse = mereni_supla(token, od)
    vyrad(vse)
    t_max = max((t for b in vse.values() for t in b), default=0)
    if not t_max:
        sys.exit('Ze Supla neprisla zadna mereni.')
    od = t_max - DNY * 86400
    casti = []
    for i, (prefix, nazev, _) in enumerate(CIDLA):
        pts = [[t, vse[prefix][t]] for t in sorted(vse[prefix]) if t >= od]
        if pts:
            casti.append({'name': nazev, 'barva': i + 1, 'pts': pts})
    v = venku(od, t_max)
    if v:
        casti.append(v)
    sablona = open(os.path.join(SLOZKA, 'sablona-mobil.html'), encoding='utf-8-sig').read()
    os.makedirs(os.path.join(SLOZKA, '_site'), exist_ok=True)
    vystup = os.path.join(SLOZKA, '_site', 'index.html')
    with open(vystup, 'w', encoding='utf-8') as f:
        f.write(sablona.replace('/*DATA*/', json.dumps(casti, ensure_ascii=False, separators=(',', ':'))))
    for soubor in ('manifest.webmanifest', 'sw.js', 'ikona-192.png', 'ikona-512.png'):  # soubory aplikace na plochu
        if os.path.exists(os.path.join(SLOZKA, soubor)):
            shutil.copy(os.path.join(SLOZKA, soubor), os.path.join(SLOZKA, '_site', soubor))
    print('Hotovo:', vystup, 'posledni mereni', datetime.fromtimestamp(t_max, TZ).strftime('%d. %m. %H:%M'))


if __name__ == '__main__':
    main()
