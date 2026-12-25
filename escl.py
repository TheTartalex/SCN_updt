"""SCN - scanner di rete senza driver: eSCL / AirScan (Apple), Mopria.

Quasi tutte le multifunzione e gli scanner di rete degli ultimi ~10 anni (HP, Canon, Epson, Brother, Kyocera, Xerox,
Ricoh, Samsung...) hanno un piccolo server web che parla eSCL. Si trovano da soli sulla rete (Bonjour/mDNS,
servizio _uscan._tcp) e si comandano con semplici richieste HTTP: niente driver, uguale su Windows, Mac e Linux.

Protocollo (specifica Mopria eSCL 2.x):
  GET  {base}/ScannerCapabilities   -> XML: misure del vetro, risoluzioni, colori, formati
  GET  {base}/ScannerStatus         -> XML: Idle / Processing / Stopped
  POST {base}/ScanJobs              -> 201 + Location: {base}/ScanJobs/<id>
  GET  {location}/NextDocument      -> l'immagine (PNG/JPEG/PDF); 404 = finite
  DELETE {location}                 -> chiude il lavoro
Le misure di eSCL sono in trecentesimi di pollice."""
import os, re, ssl, time, socket, threading, urllib.request, urllib.error, urllib.parse
import xml.etree.ElementTree as ET

NS = {'scan': 'http://schemas.hp.com/imaging/escl/2011/05/03', 'pwg': 'http://www.pwg.org/schemas/2010/12/sm'}
UA = 'SCN film & photo scanner'
_CTX = ssl.create_default_context(); _CTX.check_hostname = False; _CTX.verify_mode = ssl.CERT_NONE
# gli scanner di rete in https usano certificati auto-firmati: li accetto SOLO per indirizzi della rete di casa


_CGNAT = None


def _local(host):
    """indirizzo della rete di casa/ufficio? (certificato auto-firmato accettato solo qui). (5.31) anche le reti private
    di Tailscale e simili (100.64.0.0/10) e gli indirizzi IPv6 locali (fd00::/8, fe80::/10)"""
    global _CGNAT
    import ipaddress
    if _CGNAT is None: _CGNAT = ipaddress.ip_network('100.64.0.0/10')
    h = (host or '').strip('[]').lower()
    if h.endswith('.local'): return True
    try:
        ips = [ipaddress.ip_address(h)]
    except ValueError:
        try: ips = [ipaddress.ip_address(a[4][0].split('%')[0]) for a in socket.getaddrinfo(h, None)]
        except Exception: return False
    def ok(ip):
        if ip.version == 4: return ip.is_private or ip.is_loopback or ip.is_link_local or ip in _CGNAT
        return ip.is_loopback or ip.is_link_local or ip in ipaddress.ip_network('fc00::/7')
    v4 = [ip for ip in ips if ip.version == 4]           # uno scanner di casa puo' avere anche un IPv6 pubblico: conta l'IPv4
    return bool(ips) and all(ok(ip) for ip in (v4 or ips))


def _req(url, method='GET', data=None, timeout=20, headers=None):
    h = {'User-Agent': UA}
    if data is not None: h['Content-Type'] = 'text/xml'
    h.update(headers or {})
    r = urllib.request.Request(url, data=data, method=method, headers=h)
    ctx = _CTX if url.startswith('https') and _local(urllib.parse.urlparse(url).hostname or '') else None
    return urllib.request.urlopen(r, timeout=timeout, context=ctx)


def _t(el, path):
    x = el.find(path, NS)
    return x.text.strip() if x is not None and x.text else None


def normalize(base):
    """'192.168.1.20' / 'http://192.168.1.20' / '.../eSCL/' -> 'http://192.168.1.20/eSCL'"""
    b = (base or '').strip().rstrip('/')
    if not re.match(r'https?://', b): b = 'http://' + b
    u = urllib.parse.urlparse(b)
    if not u.path or u.path == '/': b = b + '/eSCL'
    return b


def host_of(url):
    """(4.63) l'indirizzo (IP o nome) dentro un id di scanner di rete: 'net:wsd:http://192.168.1.20:5358/x' -> '192.168.1.20'"""
    m = re.search(r'https?://(\[[^\]]+\]|[^/:]+)', url or '')
    if m: return m.group(1)
    u = (url or '').strip()
    return u if re.match(r'^[\w.\-]+$', u) else ''


# (4.63) dove le multifunzione tengono l'eSCL (AirScan / Mopria). Kyocera: 9095 (http) e 9096 (https), come in
# sane-airscan e nelle segnalazioni SANE; HP, Canon, Brother, Epson: porta 80 o 443; alcune 8080.
ESCL_TRIES = (('http', ''), ('https', ''), ('http', ':9095'), ('https', ':9096'), ('http', ':8080'), ('https', ':8443'))


def find_on_host(host, timeout=3.0):
    """(4.63) L'eSCL di uno scanner di rete di cui si conosce l'indirizzo (trovato con WSD o scritto a mano): prova in
    parallelo le porte e le strade abituali. -> base ('http://ip:porta/eSCL') o None. Solo indirizzi della rete di casa."""
    host = (host or '').strip()
    if not host or not _local(host.strip('[]')): return None
    bases = [f'{s}://{host}{p}/eSCL' for s, p in ESCL_TRIES]
    ok = {}

    def one(b):
        try:
            capabilities(b, timeout=timeout); ok[b] = True
        except Exception:
            pass
    th = [threading.Thread(target=one, args=(b,), daemon=True) for b in bases]
    for t in th: t.start()
    for t in th: t.join(timeout + 1.5)
    return next((b for b in bases if ok.get(b)), None)


def capabilities(base, timeout=10):
    with _req(base + '/ScannerCapabilities', timeout=timeout) as r:
        root = ET.fromstring(r.read())
    caps = {'make_model': _t(root, 'pwg:MakeAndModel') or _t(root, 'scan:MakeAndModel') or 'eSCL scanner',
            'version': _t(root, 'pwg:Version'), 'sources': {}}
    for tag, name in (('scan:Platen/scan:PlatenInputCaps', 'Platen'), ('scan:Adf/scan:AdfSimplexInputCaps', 'Feeder')):
        ic = root.find(tag, NS)
        if ic is None: continue
        mw, mh = _t(ic, 'scan:MaxWidth'), _t(ic, 'scan:MaxHeight')
        num = lambda e, tag: int(_t(e, tag)) if (_t(e, tag) or '').strip().isdigit() else 0
        dd = [(num(e, 'scan:XResolution'), num(e, 'scan:YResolution')) for e in ic.iterfind('.//scan:DiscreteResolution', NS)]
        res = sorted({a for a, b in dd if a and b in (0, a)} or {a for a, b in dd if a})       # (5.33) SCN chiede la stessa in x e in y
        if not res:                                       # alcuni danno un intervallo invece dell'elenco
            mn, mx = _t(ic, './/scan:XResolutionRange/scan:Min'), _t(ic, './/scan:XResolutionRange/scan:Max')
            if mn and mx: res = [r for r in (75, 100, 150, 200, 300, 400, 600, 1200, 2400, 4800) if int(mn) <= r <= int(mx)]
        # (5.33) l'ottica vera: sopra, lo scanner allarga soltanto i pixel, e quegli scatti non si offrono
        from scanners import limite
        ott = [v for v in (num(ic, f'.//scan:{a}Optical{b}Resolution') for a in ('Max', '') for b in 'XY') if v]
        maxd = max(res or [0]); res, ott = limite(res, min(ott) if ott else None)
        modes = [x.text for x in ic.iterfind('.//scan:ColorMode', NS) if x.text]
        fmts = [x.text for x in ic.iterfind('.//pwg:DocumentFormat', NS) if x.text] + \
               [x.text for x in ic.iterfind('.//scan:DocumentFormatExt', NS) if x.text]
        caps['sources'][name] = {'w_in': int(mw) / 300 if mw else 8.5, 'h_in': int(mh) / 300 if mh else 11.7,
                                 'resolutions': res or [300], 'ottica': ott if ott and res and ott <= maxd else None, 'modes': modes, 'formats': list(dict.fromkeys(fmts))}
    if 'Feeder' in caps['sources']:                       # (5.31) fronte/retro dall'alimentatore
        caps['sources']['Feeder']['duplex'] = root.find('scan:Adf/scan:AdfDuplexInputCaps', NS) is not None
    if not caps['sources']:
        caps['sources']['Platen'] = {'w_in': 8.5, 'h_in': 11.7, 'resolutions': [75, 150, 300, 600], 'modes': ['RGB24'], 'formats': ['image/jpeg']}
    return caps


def status(base, timeout=5):
    """-> 'Idle' | 'Processing' | 'Testing' | 'Stopped' | 'Down' | None (non raggiungibile)"""
    try:
        with _req(base + '/ScannerStatus', timeout=timeout) as r:
            root = ET.fromstring(r.read())
        return _t(root, 'pwg:State') or _t(root, 'scan:State') or 'Idle'
    except Exception:
        return None


def discover(seconds=2.5):
    """Scanner eSCL sulla rete (mDNS: _uscan._tcp e _uscans._tcp). -> [{'backend':'escl','id':base,'name':...}]"""
    out = {}
    try:
        from zeroconf import Zeroconf, ServiceBrowser
    except Exception:
        return []
    found = []

    class L:
        def add_service(self, zc, typ, name): found.append((typ, name))
        def update_service(self, *a): pass
        def remove_service(self, *a): pass
    zc = Zeroconf()
    try:
        ServiceBrowser(zc, ['_uscan._tcp.local.', '_uscans._tcp.local.'], L())
        time.sleep(seconds)
        for typ, name in found:
            info = zc.get_service_info(typ, name, timeout=1500)
            if not info: continue
            props = {k.decode(errors='ignore'): (v or b'').decode(errors='ignore') for k, v in (info.properties or {}).items()}
            addrs = info.parsed_addresses()
            if not addrs: continue
            ip = next((a for a in addrs if ':' not in a), addrs[0])
            host = f'[{ip}]' if ':' in ip else ip
            rs = (props.get('rs') or 'eSCL').strip('/')
            scheme = 'https' if typ.startswith('_uscans') else 'http'
            base = f'{scheme}://{host}:{info.port}/{rs}'
            label = props.get('ty') or name.split('.')[0]
            key = (label, ip)
            if key in out and scheme == 'https': continue      # stesso scanner in http e https: tengo http
            # (5.32) uno scanner USB condiviso da LanUSB (opzione "scanner di rete senza driver") si dice com'e'
            via = 'LAN USB' if props.get('note') == 'LanUSB' else 'network'
            out[key] = {'backend': 'escl', 'id': base, 'name': f'{label} · {via}'}
    finally:
        zc.close()
    return list(out.values())


class ScanBusy(RuntimeError):
    pass


class EsclScanner:
    backend = 'escl'

    def __init__(self, base, log=print):
        self.base = normalize(base); self.log = log; self.id = self.base
        try:
            self.caps = capabilities(self.base)
        except Exception as e:
            raise ConnectionError(f'eSCL scanner not reachable at {self.base}: {e}')
        self.name = self.caps['make_model']
        self.src = 'Platen' if 'Platen' in self.caps['sources'] else next(iter(self.caps['sources']))
        sc = self.caps['sources'][self.src]
        self.bed = (sc['w_in'], sc['h_in'])

    def resolutions(self):
        return self.caps['sources'][self.src]['resolutions']

    def _snap(self, dpi):
        rs = self.resolutions()
        up = [r for r in rs if r >= dpi]
        return min(up) if up else max(rs)

    def _settings(self, dpi, x, y, w, h, color, fmt, src=None, bits16=False, duplex=False):
        src = src or self.src
        mode = ('RGB48' if bits16 else 'RGB24') if color else ('Grayscale16' if bits16 else 'Grayscale8')
        modes = self.caps['sources'][src]['modes']
        if modes and mode not in modes: mode = ('RGB24' if color else 'Grayscale8') if ('RGB24' if color else 'Grayscale8') in modes else modes[0]
        px = lambda v: int(round(v * 300))
        return (f'<?xml version="1.0" encoding="UTF-8"?>'
                f'<scan:ScanSettings xmlns:scan="{NS["scan"]}" xmlns:pwg="{NS["pwg"]}">'
                f'<pwg:Version>{self.caps.get("version") or "2.0"}</pwg:Version>'
                f'<pwg:ScanRegions pwg:MustHonor="true"><pwg:ScanRegion>'
                f'<pwg:ContentRegionUnits>escl:ThreeHundredthsOfInches</pwg:ContentRegionUnits>'
                f'<pwg:XOffset>{px(x)}</pwg:XOffset><pwg:YOffset>{px(y)}</pwg:YOffset>'
                f'<pwg:Width>{px(w)}</pwg:Width><pwg:Height>{px(h)}</pwg:Height>'
                f'</pwg:ScanRegion></pwg:ScanRegions>'
                f'<pwg:InputSource>{src}</pwg:InputSource>'
                + ('<scan:Duplex>true</scan:Duplex>' if duplex else '') +
                f'<scan:ColorMode>{mode}</scan:ColorMode>'
                f'<scan:XResolution>{dpi}</scan:XResolution><scan:YResolution>{dpi}</scan:YResolution>'
                f'<pwg:DocumentFormat>{fmt}</pwg:DocumentFormat><scan:DocumentFormatExt>{fmt}</scan:DocumentFormatExt>'
                f'</scan:ScanSettings>').encode('utf-8')

    def _job(self, body):
        try:
            with _req(self.base + '/ScanJobs', 'POST', body, timeout=30) as r:
                loc = r.headers.get('Location') or ''
        except urllib.error.HTTPError as e:
            if e.code == 503: raise ScanBusy('SCANNER_OCCUPATO')
            raise
        if not loc: raise RuntimeError('eSCL: the scanner did not return a job')
        if not loc.startswith('http'): loc = urllib.parse.urljoin(self.base + '/', loc)
        from scanners import FERMA                            # (5.33) STOP: si annulla il lavoro sullo scanner, come vuole eSCL
        FERMA.quando(lambda: _req(loc, 'DELETE', timeout=10).close())
        return loc

    def _fetch(self, loc, timeout=600, budget=120, more=False):
        """la pagina pronta. 503 = lo scanner sta ancora scaldando o acquisendo: si aspetta. (5.31) l'attesa dipende da
        quanto e' grande la scansione (budget, in secondi) e finche' lo scanner dice 'Processing' si continua ad aspettare
        (al massimo 30 minuti): prima ci si arrendeva dopo 2 minuti anche con una scansione lunga ad alta risoluzione.
        more=True (alimentatore): 404 = non ci sono altre pagine -> None."""
        from scanners import FERMA
        t0 = time.time()
        while True:
            FERMA.controlla()
            try:
                with _req(loc.rstrip('/') + '/NextDocument', timeout=timeout) as r:
                    return r.read(), (r.headers.get('Content-Type') or '')
            except urllib.error.HTTPError as e:
                if more and e.code in (404, 410): return None
                el = time.time() - t0
                if e.code == 503 and (el < budget or (el < 1800 and status(self.base) in ('Processing', 'Testing'))):
                    time.sleep(1.5); continue
                raise

    def _budget(self, dpi, w_in, h_in, bits16=False):
        """secondi di attesa ragionevoli per una scansione di quella misura (lampada, testina, trasferimento)"""
        mpx = max(0.1, w_in * h_in) * dpi * dpi / 1e6
        return max(120, int((90 + mpx * 4) * (2 if bits16 else 1)))

    def _decode(self, data, ctype):
        import numpy as np, cv2
        if 'pdf' in ctype.lower():
            raise RuntimeError('eSCL: this scanner only returns PDF, which SCN cannot use yet')
        img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_UNCHANGED)     # (5.31) anche 16 bit per canale
        if img is None: raise RuntimeError(f'eSCL: unreadable image ({ctype}, {len(data)} bytes)')
        if img.ndim == 2: img = cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
        elif img.shape[2] == 4: img = cv2.cvtColor(img, cv2.COLOR_BGRA2BGR)
        return img

    def feeder_info(self):
        f = self.caps['sources'].get('Feeder')
        return {'feeder': f is not None, 'duplex': bool(f and f.get('duplex'))}

    def _paper(self):
        """alimentatore vuoto, inceppato o aperto: si dice cosa fare invece di un errore HTTP"""
        try:
            with _req(self.base + '/ScannerStatus', timeout=5) as r: st = _t(ET.fromstring(r.read()), 'scan:AdfState') or ''
        except Exception:
            return
        msg = {'ScannerAdfEmpty': ('no_paper', 'The document feeder is empty: load the pages and try again.'),
               'ScannerAdfJam': ('jam', 'Paper jam in the document feeder: clear it and try again.'),
               'ScannerAdfHatchOpen': ('cover_open', 'The document feeder cover is open: close it and try again.'),
               'ScannerAdfMispick': ('paper_problem', 'The document feeder could not pick up the page: reload the pages and try again.')}.get(st)
        if msg:
            from scanners import ScannerNeedsUser
            raise ScannerNeedsUser(*msg)

    def scan_feeder(self, dpi, out_prefix, color=True, duplex=False, max_pages=None):
        """(5.31) tutte le pagine dall'alimentatore: prima si usava sempre il vetro se lo scanner aveva anche quello"""
        import cv2
        fi = self.feeder_info()
        if not fi['feeder']:
            from scanners import ScannerNeedsUser
            raise ScannerNeedsUser('no_feeder', 'This scanner has no document feeder (ADF): place the pages on the glass instead.')
        sc = self.caps['sources']['Feeder']
        rs = sc['resolutions']; up = [r for r in rs if r >= dpi]; real = min(up) if up else max(rs)
        fmts = sc['formats']
        fmt = 'image/png' if 'image/png' in fmts else 'image/jpeg' if ('image/jpeg' in fmts or not fmts) else fmts[0]
        dup = bool(duplex and fi['duplex']); self.dpi_fogli = real
        self._paper()
        try:
            loc = self._job(self._settings(real, 0, 0, sc['w_in'], sc['h_in'], color, fmt, src='Feeder', duplex=dup))
        except (ScanBusy, urllib.error.HTTPError):
            self._paper(); raise                              # l'alimentatore vuoto o inceppato spesso si scopre solo qui
        pages = []
        try:
            while not max_pages or len(pages) < max_pages:
                got = self._fetch(loc, budget=self._budget(real, sc['w_in'], sc['h_in']), more=True)
                if got is None: break
                img = self._decode(*got)
                if img.dtype != 'uint8': img = (img >> 8).astype('uint8')
                f = f'{out_prefix}_{len(pages) + 1:03d}.png'
                cv2.imencode('.png', img)[1].tofile(f); pages.append(f)
                self.log(f'alimentatore: pagina {len(pages)}')
        except Exception:
            from scanners import FERMA
            if not (pages and FERMA.adesso()): raise          # (5.33) STOP: le pagine gia' fatte restano
        finally:
            try: _req(loc, 'DELETE', timeout=10).close()
            except Exception: pass
        return {'pages': pages, 'dpi': real, 'duplex': dup, 'name': self.name, 'id': self.id, 'backend': 'escl'}

    def scan(self, dpi, x_in, y_in, w_in, h_in, path, color=True):
        import numpy as np, cv2
        bw, bh = self.bed
        full = w_in <= 0 or h_in <= 0
        if full: x_in, y_in, w_in, h_in = 0.0, 0.0, bw, bh
        x_in = max(0.0, min(x_in, bw - 0.1)); y_in = max(0.0, min(y_in, bh - 0.1))
        w_in = min(w_in, bw - x_in); h_in = min(h_in, bh - y_in)
        real = self._snap(dpi)
        fmts = self.caps['sources'][self.src]['formats']
        fmt = 'image/png' if 'image/png' in fmts else 'image/jpeg' if ('image/jpeg' in fmts or not fmts) else fmts[0]
        # (5.31) 48 bit (16 per canale) se SCN li chiede (stampe a 48 bit) e lo scanner li da': servono PNG e il modo RGB48
        modes = self.caps['sources'][self.src]['modes']
        b16 = os.environ.get('SCN_BITS16') == '1' and fmt == 'image/png' and (('RGB48' in modes) if color else ('Grayscale16' in modes))
        crop_after = False
        try:
            loc = self._job(self._settings(real, x_in, y_in, w_in, h_in, color, fmt, bits16=b16))
        except ScanBusy:
            raise
        except urllib.error.HTTPError as e:
            # zona rifiutata (alcuni scanner accettano solo il vetro intero): scansiono tutto e ritaglio io
            self.log(f'eSCL: zone refused ({e.code}), scanning the whole glass and cropping')
            loc = self._job(self._settings(real, 0, 0, bw, bh, color, fmt, bits16=b16)); crop_after = True
        try:
            data, ctype = self._fetch(loc, budget=self._budget(real, bw if crop_after else w_in, bh if crop_after else h_in, b16))
        finally:
            try: _req(loc, 'DELETE', timeout=10).close()
            except Exception: pass
        img = self._decode(data, ctype)
        if crop_after and not full:
            f = img.shape[1] / bw
            img = img[int(y_in * f):int((y_in + h_in) * f), int(x_in * f):int((x_in + w_in) * f)]
        if not color and img.ndim == 3: img = cv2.cvtColor(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), cv2.COLOR_GRAY2BGR)
        cv2.imencode('.png', img)[1].tofile(path)                       # 16 bit restano 16 bit nel PNG
        return {'dpi': real, 'bed': [bw, bh], 'name': self.name, 'id': self.id, 'backend': 'escl', 'bits': 16 if img.dtype == np.uint16 else 8,
                'area': [x_in, y_in, w_in, h_in], 'resolutions': self.resolutions(),
                'res_max': max(self.resolutions()), 'ottica': self.caps['sources'][self.src].get('ottica')}
