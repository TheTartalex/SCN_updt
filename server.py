"""SCN - server locale + interfaccia nel browser (finestra app di Edge).
Avvio: SCN.bat  (oppure: python server.py)"""
import os, re, sys, json, time, threading, queue, traceback, datetime, socket, subprocess, webbrowser, csv
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs, unquote

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
T_START = time.time()
VERSION = '5.32'
JXL_OK = None                 # JPEG XL: componente pillow-jxl presente? (si controlla all'avvio)


def code_stamp():
    """Impronta dei file dell'app (nome, data, dimensione). Se cambia mentre una copia e' aperta (aggiornamento),
    quella copia NON va riusata: va chiusa e riaperta, altrimenti continua a girare il codice vecchio."""
    import hashlib
    h = hashlib.sha1()
    here = os.path.dirname(os.path.abspath(__file__))
    for n in sorted(os.listdir(here)):
        if n.endswith(('.py', '.html')):
            try:
                st = os.stat(os.path.join(here, n)); h.update(f'{n}:{st.st_size}:{int(st.st_mtime)};'.encode())
            except OSError:
                pass
    return h.hexdigest()[:12]


CODE = code_stamp()                 # impronta del codice con cui QUESTA copia e' partita
PORT = 8765
_NOWIN = 0x08000000 if os.name == 'nt' else 0
SPLASH = False


def find_edge():
    for p in (os.path.expandvars(r'%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe'),
              os.path.expandvars(r'%ProgramFiles%\Microsoft\Edge\Application\msedge.exe'),
              os.path.expandvars(r'%LocalAppData%\Microsoft\Edge\Application\msedge.exe')):
        if os.path.exists(p): return p
    return None


def _edge_window(url):
    edge = find_edge()
    if not edge: return False
    prof = os.path.join(HERE, '.finestra')
    subprocess.Popen([edge, f'--app={url}', '--window-size=1560,980', f'--user-data-dir={prof}',
                      '--no-first-run', '--disable-features=Translate'], creationflags=_NOWIN)
    return True


def open_splash():
    """Finestra di caricamento SUBITO, prima di caricare numpy/OpenCV e di pulire lo scanner: la pagina interroga
    le porte e passa all'app appena il server risponde. Cosi' si vede che sta partendo."""
    global SPLASH
    if '--no-window' in sys.argv or '--hosted' in sys.argv or os.name != 'nt': return
    page = os.path.join(HERE, 'splash.html')
    if not os.path.exists(page): return
    from urllib.request import pathname2url
    url = 'file:' + pathname2url(page) + f'?ports={PORT}-{PORT + 9}&v={VERSION}'
    try:
        SPLASH = _edge_window(url)
    except Exception:
        SPLASH = False


if __name__ == '__main__':
    try:                                               # (5.32) prima di caricare il resto: aperto mentre si aggiorna, si riapre da solo alla fine
        import aggiorna
        _via = aggiorna.in_corso()
    except Exception: _via = False
    if _via: sys.exit(0)
    open_splash()


def _fatal(msg):
    """Un errore all'avvio (pythonw non ha console): lo scrivo in log.txt e lo mostro in una finestra."""
    try:
        with open(os.path.join(HERE, 'log.txt'), 'a', encoding='utf-8') as fh:
            fh.write(f'{datetime.datetime.now():%Y-%m-%d %H:%M:%S}  AVVIO FALLITO\n{msg}\n')
    except Exception:
        pass
    if os.name == 'nt':
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, msg[-1500:], 'SCN - cannot start', 0x10)   # (5.01) titolo in inglese
        except Exception:
            pass
    sys.exit(1)


try:
    import numpy as np
    import cv2
    from PIL import Image
    import engine
    import core
    import deep
    try: core.MODEL_RANK.update(deep.RANK)          # chi legge meglio: cambiando modello non si rifa' tutto in peggio
    except Exception: pass
    import colour
    from core import NOWIN, log_line, load_state, save_state, PREVIEW_DPI, DIR_PRONTE   # (5.03) OUT: si usa core.OUT
except Exception:
    _fatal('A component is missing or a file is damaged. Run DIAGNOSI.bat and send diagnosi.txt.\n'   # (5.01) prima della finestra: inglese + italiano
           'Manca un componente o un file e\' danneggiato. Esegui DIAGNOSI.bat e manda diagnosi.txt.\n\n'
           f'Python: {sys.executable}\n\n' + traceback.format_exc())

import macchina
import layout as LY                                                     # (5.03) i nomi dell'archivio
DIR_MINI = core.DIR_MINI; os.makedirs(DIR_MINI, exist_ok=True)          # (5.03) quella di core (era definita due volte)


# ------------------------------------------------------------------ archivio: conteggio reale dalla cartella
import re as _re
def backs_count():
    """(4.82) quanti retro ci sono in archivio (le foto con il retro scansionato)"""
    try: return sum(1 for f in os.listdir(DIR_PRONTE) if f.lower().endswith('.png') and LY.mentions_back(f))   # (5.03)
    except OSError: return 0


def folder_stats():
    """(foto in archivio, numero CS più alto). Fronte e retro contano come una foto sola;
    un retro senza il suo fronte conta come una foto."""
    try:
        fs = [f for f in os.listdir(DIR_PRONTE) if f.lower().endswith('.png')]
    except OSError:
        return 0, 0
    fronts = {f[:7] for f in fs if _re.fullmatch(r'CS_\d{4}\.png', f)}
    orphans = [f for f in fs if LY.mentions_back(f) and not (_re.match(r'CS_\d{4}', f) and f[:7] in fronts)]   # (5.03)
    nums = [int(_re.match(r'CS_(\d{4})', f).group(1)) for f in fs if _re.match(r'CS_\d{4}', f)]
    return len(fronts) + len(orphans), (max(nums) if nums else 0)


# ------------------------------------------------------------------ stato condiviso
FILM_OPTS = {'profilo': 'generica', 'bit16': True, 'blocco': False, 'ir': False, 'passate': 1, 'formato_35': 'auto', 'formato_120': 'auto', 'temp': 0.0, 'tinta': 0.0, 'nitid': 0.0, 'bordo': 0.0, 'specchia': False, 'ruota': 0, 'autoimg': True, 'lineare': False}
FMT35 = ('auto', '24x36', 'mezzo formato', 'panoramica')
FMT120 = ('auto', '6x4.5', '6x6', '6x7', '6x8', '6x9', '6x12', '6x17')
def _keep_text(im):
    """I testi dentro il PNG (lettura del retro) devono sopravvivere a rotazioni e abbinamenti a mano."""
    from PIL import PngImagePlugin
    info = PngImagePlugin.PngInfo()
    for k, v in (getattr(im, 'text', None) or {}).items():
        try: info.add_itxt(k, str(v))
        except Exception: pass
    return info


def _num(v, d):
    """Numero dalle impostazioni; qualsiasi valore strano -> il predefinito (mai impostazioni rotte salvate)."""
    try:
        x = float(v)
        return x if x == x and abs(x) < 1e7 else d
    except Exception:
        return d


class Hub:
    def __init__(self):
        self.lock = threading.RLock()
        self.clients = []
        self.state = load_state()
        self.state.setdefault('dpi', 600); self.state.setdefault('uscita', 'colore')
        self.state.setdefault('lato', 'fronte'); self.state.setdefault('volti', True); self.state.setdefault('controlla', False)
        self.state.setdefault('ai_auto', True); core.AI_AUTO['on'] = bool(self.state['ai_auto'])
        self.state.setdefault('deep', 'off')   # (4.19) nuova installazione: lettura spenta; ITA-OCR si installa da READING quando serve
        # (3.56) chiavi PROPRIE delle stampe: 'bit16' e 'passate' sono gia' quelle della pellicola
        for k_, v_ in (('pr48', False), ('prpass', 1), ('polvere', False), ('restauro', False), ('svg', False)):
            self.state.setdefault(k_, v_)
        core.QUALITY.update(bit16=bool(self.state['pr48']), passate=int(self.state['prpass'] or 1),
                            polvere=bool(self.state['polvere']), restauro=bool(self.state['restauro']), svg=bool(self.state['svg']))
        # (4.53) SCONTORNO: on (SCN scontorna) / off (il riquadro com'e') / pezzi (strappata in pezzi). 'pezzi' vale per una
        # sessione: alla riapertura si torna a 'on', cosi' le foto normali non escono a pezzi per una scelta dimenticata
        if self.state.get('taglio') not in ('on', 'instant', 'off'): self.state['taglio'] = 'on'      # (5.32) instant resta: le altre foto si tagliano come sempre
        core.QUALITY['taglio'] = self.state['taglio']
        self.state.setdefault('supporto', 'auto'); self.state.setdefault('tipo', 'auto')
        if not self.state.get('auto_328'):                # da questa versione si parte in AUTO (stampe, negativi, diapositive)
            self.state.update(supporto='auto', tipo='auto', auto_328=True)
        self.state['volti'] = True                        # rotazione automatica sempre attiva
        self.state['controlla'] = False                   # niente piu' 'controlla prima': per quello c'e' PREVIEW ONLY
        self.state.setdefault('spazio', 'srgb')
        self.state.setdefault('dpi_film', 3200); self.state.setdefault('luce', 0.0); self.state.setdefault('contrasto', 1.0)
        for k, v in FILM_OPTS.items(): self.state.setdefault(k, v)
        self.state['profilo'] = 'generica'
        self.sync_film()
        self.preview = None; self.preview_ver = 0; self.preview_size = None
        self.preview_raw = None; self.film_live = False; self.film_geo = []; self.film_pv = None; self.film_kind = None
        self.boxes = []; self.bg = None; self.contrast = None; self.reviewed = False; self.source = None
        self.preview_img = None                            # (3.49) anteprima vera, per il clic sulla foto
        self.ready = False                                # True quando la pulizia iniziale dello scanner e' finita
        sc = self.state.setdefault('scanner', {'backend': 'wia', 'id': None, 'name': ''})
        core.CFG.update(sc)
        global JXL_OK
        JXL_OK = core.jxl_available()
        if self.state.get('formato') == 'jxl' and not JXL_OK: self.state['formato'] = 'png'
        core.EXPORT['formato'] = self.state.get('formato', 'png') if self.state.get('formato') in core.EXPORT_FORMATS else 'png'
        info = self.state.get('scanner_info') or {}
        if info.get('bed'): engine.set_bed(*info['bed'])
        self.results = []; self.busy = False; self.status = 'Ready. Place your photos on the glass and press SCAN ALL.'
        self.status_kind = 'ok'; self.progress = (0, 0); self.health = 'sconosciuto'; self.scanner_name = ''
        self.job_t0 = None; self.last_ping = time.time(); self.pinged = False
        self.worker = core.Worker(queue.Queue())

    def sync_film(self):
        s = self.state
        sc = s.get('scanner') or {}; info = s.get('scanner_info') or {}
        colour.SETTINGS.update(space=s.get('spazio', 'srgb'), scanner=sc.get('name') or info.get('name') or '')
        core.FILM.update(supporto=s['supporto'], tipo=s['tipo'], volti=True, dpi=int(s.get('dpi_film', 3200)),
                         luce=float(s.get('luce', 0.0)), contrasto=float(s.get('contrasto', 1.0)),
                         **{k: s.get(k, v) for k, v in FILM_OPTS.items()})

    def film_max(self):
        # limite misurato sul driver per UN fotogramma 35 mm con la luce del coperchio (mai oltre l'ottica)
        lim = self.state.get('film_limits') or {}
        v = (lim.get('pellicola') or {}).get('foto_35') or (lim.get('riflessione') or {}).get('foto_35')
        opt = lim.get('ottica') if isinstance(lim.get('ottica'), (int, float)) else None
        top = 6400
        try:
            if v: top = int(min(float(v), float(opt) if opt else float(v), 12800))
            else:
                # (4.0) senza la misura TWAIN: mai offrire piu' di quello che lo scanner dichiara di saper fare
                # (solo verso il basso: il massimo di un driver puo' essere interpolato, quindi non si sale oltre 6400)
                info = self.state.get('scanner_info') or {}
                rm = float(info.get('res_max') or (max(info.get('resolutions') or [0]) if len(info.get('resolutions') or []) < 60 else 0) or 0)
                rm = max(rm, float(info.get('ottica') or 0))
                if 0 < rm < top: top = int(rm)
        except Exception:
            pass
        return max(1200, top) if v else max(300, top)

    def res_steps(self):
        """(4.0) gli scatti VERI di questo scanner per il vetro, quando il driver ne dichiara un elenco (eSCL, WSD, SANE,
        molti WIA): la guida della risoluzione usa quelli, non i nostri. None = intervallo continuo o ancora non si sa."""
        raw = (self.state.get('scanner_info') or {}).get('resolutions') or []
        if not (3 <= len(raw) < 60): return None
        try: r = sorted({int(float(x)) for x in raw if float(x) >= 50})
        except Exception: return None
        if len(r) < 3: return None
        # (5.32) l'elenco del driver puo' valere per il vetro intero e fermarsi prima dell'ottica: sopra si aggiungono gli scatti tondi
        m = self.print_max()
        return r + [d for d in (1600, 2400, 3200, 4800, 6400, 9600, 12800) if r[-1] < d < m] + ([m] if m > r[-1] else [])

    def print_max(self):
        """il massimo VERO dello scanner per le stampe: risoluzione ottica dal driver (TWAIN), se no la piu' alta che
        il driver accetta (WIA, eSCL, SANE). Prima le stampe erano ferme a 1200 dpi su qualsiasi scanner."""
        lim = self.state.get('film_limits') or {}; info = self.state.get('scanner_info') or {}
        opt = lim.get('ottica') if isinstance(lim.get('ottica'), (int, float)) and lim.get('ottica') > 0 else None
        top = info.get('res_max') or (max(info.get('resolutions') or [0]) if len(info.get('resolutions') or []) < 60 else 0)
        try:
            ott = float(info.get('ottica') or 0); top = float(top or 0)
            if ott < 2400: ott = max(ott, top)          # (5.32) un'ottica cosi' bassa puo' essere un driver che non la sa: vale il massimo
            v = int(float(opt or ott or 1200))      # l'ottica (TWAIN) vince: il massimo WIA vale per il vetro intero
        except Exception:
            v = 1200
        return max(300, min(12800, v))

    def print_budget(self):
        """quanti milioni di pixel il driver accetta in UNA passata (misurato zona per zona con TWAIN). None se non si sa.
        Serve a dire, foto per foto, qual e' il massimo possibile: sul V600 ~140 Mpx = 2400 dpi su una 10x15."""
        lim = self.state.get('film_limits') or {}
        r = lim.get('riflessione') or {}; opt = float(lim.get('ottica') or 0)
        sizes = {'tutto': tuple(r.get('vetro_pollici') or (8.5, 11.7)), 'striscia_35': (1.125, 9.07), 'striscia_120': (2.4, 9.07),
                 'foto_35': (1.5, 1.0), 'foto_6x7': (2.3, 2.8), 'foto_6x6': (2.3, 2.3)}
        vals = []
        for k, (w, h) in sizes.items():
            try: d = float(r.get(k) or 0)
            except Exception: d = 0
            if d > 0 and (not opt or d < opt * 0.99): vals.append(d * d * w * h / 1e6)
        return round(min(vals), 1) if vals else None

    # --- eventi verso le finestre aperte
    def push(self, kind, **data):
        msg = json.dumps({'kind': kind, **data}, default=float)
        with self.lock:
            for q in list(self.clients):
                q.put(msg)

    def snapshot(self):
        with self.lock:
            return dict(kind='snapshot', version=VERSION, busy=self.busy, status=self.status, status_kind=self.status_kind,
                        progress=self.progress, health=self.health, scanner=self.scanner_name,
                        counter=folder_stats()[0], backs=backs_count(), settings=self.settings(), boxes=self.boxes_json(),
                        preview=self.preview_ver if self.preview is not None else 0, preview_size=self.preview_size,
                        results=self.results[:60], contrast=self.contrast, reviewed=self.reviewed,
                        t0=self.job_t0, pending_fronts=len(self.fronts()), device=self.device_json(),
                        first_run=not self.state.get('setup_done'), film_preview=self.film_live,
                        has_raw=self.preview_raw is not None, film_geo=self.film_geo, fkind=getattr(self, 'film_kind', None),
                        nomi=core.nomi_load(), layout=LY.public_info(), update=dict(UPDATE) or None, agg=agg_json(), cond=cond_json())                         # (5.29) versione nuova                                                        # (5.03) i nomi dell'archivio per la pagina

    def device_json(self):
        sc = self.state.get('scanner') or {}; info = self.state.get('scanner_info') or {}
        return dict(backend=core.CFG.get('backend') or sc.get('backend', 'wia'), id=sc.get('id'),
                    fallback=core.CFG.get('backend') == 'cartella' and sc.get('backend') != 'cartella', name=sc.get('name') or info.get('name') or '',
                    bed=[engine.BED_W_IN, engine.BED_H_IN], max_dpi=self.print_max() if (info or self.state.get('film_limits')) else None,
                    budget_mp=self.print_budget(),
                    arrivo=len(core.pending_arrivals()), cal=self.cal_json())

    def cal_json(self):
        out = {}
        for m in ('stampe', 'diapo'):
            c = colour.calibration(m)
            if c: out[m] = {'before': c.get('dE_before'), 'after': c.get('dE_after'), 'when': c.get('when')}
        return out

    def cmd_calibrate(self, ref_text, name):
        """Calibrazione IT8 dall'ultima scansione del target (stampa sul vetro o diapositiva nel porta-pellicola)."""
        fp = film_paths(name)
        if fp:
            if self.film_kind and self.film_kind != 'diapo':
                return self.set_status('IT8 on film works with the SLIDE target scanned as SLIDE: choose SLIDE and scan it again.', 'warn')
            medium, path = 'diapo', (fp[0] if os.path.exists(fp[0]) else fp[1])
        else:
            medium, path = 'stampe', os.path.join(DIR_PRONTE, name + '.png')
        if not os.path.exists(path):
            return self.set_status('Scan the IT8 target first (like a normal photo, or as a slide), then press CALIBRATE.', 'warn')
        self.set_status('Calibrating: looking for the IT8 patches in ' + name + '… (about 10 s)')

        def run():
            try:
                img = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_UNCHANGED)
                if img is None: raise ValueError('cannot read ' + os.path.basename(path))
                if img.ndim == 2: raise ValueError('the target was saved in black & white: set FILE to COLOUR and scan it again')
                img = colour.undo(img[..., :3], medium)              # come la darebbe SCN senza correzioni
                res = colour.calibrate(img, ref_text, medium, log=log_line)
                what = 'prints' if medium == 'stampe' else 'slides'
                self.set_status(f'Scanner calibrated for {what}: average colour error {res["dE_before"]:.1f} → {res["dE_after"]:.1f} '
                                f'(below 2 the eye cannot see it). From now on every scan uses it.', 'ok')
            except Exception as e:
                log_line(traceback.format_exc())
                self.set_status(f'Calibration failed: {e}', 'err')
            self.push('device', device=self.device_json())
        threading.Thread(target=run, daemon=True).start()

    def settings(self):
        s = self.state
        return dict(dpi=s['dpi'], uscita=s['uscita'], lato=s['lato'], volti=s['volti'], controlla=s['controlla'],
                    supporto=s.get('supporto', 'auto'), tipo=s.get('tipo', 'auto'), dpi_film=int(s.get('dpi_film', 3200)),
                    luce=float(s.get('luce', 0.0)), contrasto=float(s.get('contrasto', 1.0)), film_max=self.film_max(),
                    print_max=self.print_max(), print_steps=self.res_steps(), res_known=bool(s.get('scanner_info') or s.get('film_limits')), formato=s.get('formato', 'png'), jxl_ok=JXL_OK,
                    film_speed=core.film_speed(), spazio=s.get('spazio', 'srgb'), deep=s.get('deep', 'off'), aggiorna='on' if s.get('aggiorna', True) else 'off', aggiorna_auto='on' if s.get('aggiorna_auto') else 'off', film_lega='on' if s.get('film_lega') else 'off', ai_auto='on' if s.get('ai_auto', True) else 'off', pr48=bool(s.get('pr48')), taglio=s.get('taglio', 'on'), prpass=str(int(s.get('prpass') or 1)), polvere=bool(s.get('polvere')), restauro=bool(s.get('restauro')), svg=bool(s.get('svg')), deep_status=deep.status(), sempre=bool(s.get('sempre_attivo')),
                    ocr_engine=core.ocr.engine_name(), **{k: s.get(k, v) for k, v in FILM_OPTS.items()})

    def cmd_pick(self, x, y):
        """(3.49) UN CLIC SULLA FOTO: trova da solo i bordi della stampa sotto il punto e la aggiunge come le altre."""
        if self.busy: return {'error': 'busy'}
        img = self.preview_img
        if img is None or self.film_live or self.state.get('supporto') == 'pellicola':
            return {'error': 'nopreview'}
        r = engine.detect_at(img, PREVIEW_DPI, self.bg, self.contrast, float(x), float(y))
        if r is None:
            self.set_status('I can’t see the edges of a photo there. Click right in the middle of the photo, '
                            'or drag a box around it.', 'warn')
            return {'found': False}
        if core.QUALITY.get('taglio') == 'instant':                         # (5.32) la carta intera dell'istantanea
            try: r = engine.instant_attorno(img, PREVIEW_DPI, r, self.bg, self.contrast)
            except Exception as e: core.log_line(f'instant, clic: {e}')
        (cx, cy), (w, h), a = r
        r = ((float(cx), float(cy)), (float(w), float(h)), float(a))
        with self.lock:
            # stessa foto gia' nella lista (centro dentro un riquadro esistente)? si riaccende invece di raddoppiarla
            for b in self.boxes:
                if cv2.pointPolygonTest(np.float32(cv2.boxPoints(b['rect'])), (r[0][0], r[0][1]), False) >= 0:
                    b['rect'] = r; b['on'] = True; b['state'] = 'todo'; break
            else:
                self.boxes.append({'rect': r, 'on': True, 'state': 'todo'})
            self.reviewed = True
        n = sum(1 for b in self.boxes if b['on'])
        wmm, hmm = w / PREVIEW_DPI * 25.4, h / PREVIEW_DPI * 25.4
        self.set_status(f'Photo found ({wmm:.0f} × {hmm:.0f} mm). {n} ready: click any other photo, then SCAN.')
        self.push('boxes', boxes=self.boxes_json())
        return {'found': True, 'n': n}

    def cmd_instant(self):
        """(5.32) INSTANT acceso o spento con l'anteprima gia' sul vetro: i riquadri si ricalcolano da soli, ma solo se sono
        ancora quelli trovati da SCN (spostati, disegnati a mano o gia' scansionati: non si toccano)"""
        img = self.preview_img; ora = [b['rect'] for b in self.boxes]
        if (self.busy or img is None or self.preview is None or self.film_live or self.state.get('supporto') == 'pellicola'
                or img.ndim != 3 or not ora or any(b.get('state') != 'todo' or b.get('whole') for b in self.boxes)): return
        acceso = core.QUALITY.get('taglio') == 'instant'
        def lavora():
            try:
                def uguali(a, b): return len(a) == len(b) and all(np.allclose(np.hstack([*x[:2], x[2]]), np.hstack([*y[:2], y[2]]), atol=0.6) for x, y in zip(a, b))
                prima, _, _ = engine.find_prints(img, PREVIEW_DPI, instant=not acceso)
                if not uguali(ora, [r for r, _ in prima]):
                    return self.set_status('You changed the boxes by hand, so they stay as they are. To find the photos again, press PREVIEW ONLY.')
                nuove = [r for r, _ in engine.find_prints(img, PREVIEW_DPI, instant=acceso)[0]]
                if uguali(ora, nuove): return
                with self.lock:
                    if self.busy or self.preview_img is not img or [b['rect'] for b in self.boxes] != ora: return
                    self.boxes = [{'rect': r, 'on': True, 'state': 'todo', 'whole': False} for r in nuove]
                self.push('boxes', boxes=self.boxes_json())
            except Exception as e: core.log_line(f'instant: {e}')
        threading.Thread(target=lavora, daemon=True).start()

    def boxes_json(self):
        out = []
        for b in self.boxes:
            (cx, cy), (w, h), a = b['rect']
            out.append(dict(cx=cx, cy=cy, w=w, h=h, a=a, on=b['on'], state=b.get('state', 'todo' if b['on'] else 'off'), fi=b.get('fi'), pv=b.get('pv')))
        return out

    def fronts(self):
        return [f for f in self.state.get('last_front', []) if 'w_mm' in f and not f.get('abbinato')]

    def guess_side(self, img):
        """FRONTE/RETRO automatico: guarda cosa c'e' nei riquadri (carta quasi vuota = retro, fotografia = fronte)
        e se le misure coincidono con i fronti appena scansionati. Sposta l'interruttore da solo quando e' sicuro."""
        if not self.boxes or self.state.get('lato_auto', True) is False: return ''
        try:
            scores = [engine.back_score(img, b['rect']) for b in self.boxes]
        except Exception:
            log_line(traceback.format_exc()[-300:]); return ''
        # casi incerti o decisi senza certezza: chiedo al modello visivo locale (se acceso), che distingue una foto
        # da un retro a colpo d'occhio. Se non risponde, resta quello che dicono le misure.
        asked = 0
        t_end = time.time() + 12         # se il modello sta ancora entrando in memoria lo aspetto 12 s IN TUTTO, non per riquadro
        for b, sc in zip(self.boxes, scores):
            if (sc['side'] == 'unsure' or sc.get('weak')) and deep.ready() and core.AI_AUTO['on']:
                try:
                    v = deep.classify_side(engine.box_crop(img, b['rect']), max_wait=max(0.0, t_end - time.time()))
                except Exception:
                    v = None
                asked += 1
                if v: sc['side'] = v; sc['qwen'] = v
        n = len(scores); nb = sum(1 for sc in scores if sc['side'] == 'back'); nf = sum(1 for sc in scores if sc['side'] == 'front')
        fr = self.fronts(); nm = 0
        for b in self.boxes:
            w_mm, h_mm = b['rect'][1][0] / PREVIEW_DPI * 25.4, b['rect'][1][1] / PREVIEW_DPI * 25.4
            lo, hi = min(w_mm, h_mm), max(w_mm, h_mm)
            if any(abs(lo - min(f['w_mm'], f['h_mm'])) < 3 and abs(hi - max(f['w_mm'], f['h_mm'])) < 3 for f in fr): nm += 1
        cur = self.state['lato']; new = cur
        unsure = n - nb - nf
        # sul vetro c'e' un lato solo per volta: decide la maggioranza. A pari merito (o tutti incerti), se le misure
        # sono quelle dei fronti appena scansionati e ancora senza retro, sono i loro retri (10/11/2026: 2 retri
        # stampati fitti presi per fronti + 2 vuoti = pari, e restava FRONTE: CS_0393-0396).
        if nb > nf: new = 'retro'
        elif nf > nb: new = 'fronte'
        elif fr and nm >= 1 and nm * 2 >= n: new = 'retro'
        log_line(f'auto lato: {nb} retro, {nf} fronte, {unsure} incerti ({asked} chiesti al modello) su {n}, {nm} con le misure dei fronti '
                 f'in attesa -> {new} ' + str([(sc["flat"], sc["L"], sc["std"], sc.get("lstd"), sc.get("hstd"), sc["side"] + ("?" if sc.get("weak") and not sc.get("qwen") else "")) for sc in scores]))
        if new == cur: return ''
        self.state['lato'] = new; save_state(self.state)
        self.push('settings', settings=self.settings())
        if new == 'retro':
            return f' AUTO: these look like BACKS{f" of the {len(fr)} photos just scanned" if fr and nm else ""} → switched to BACK, matching each one to its front.'
        return ' AUTO: these look like photos → switched to FRONT.'

    def set_status(self, text, kind='ok'):
        if os.sep == '/' and LY.ROOT_NAME + '\\' in text:      # (4.17) Mac/Linux: i percorsi nei messaggi con la barra giusta (5.03: radice del profilo)
            text = re.sub(re.escape(LY.ROOT_NAME) + r'(?:\\[\w.-]+)+\\?', lambda m: m.group(0).replace('\\', '/'), text)
        self.status, self.status_kind = text, kind
        self.push('status', text=text, status_kind=kind)

    def set_busy(self, on):
        self.busy = on
        self.job_t0 = time.time() if on else None
        self.push('busy', on=on, t0=self.job_t0, reviewed=self.reviewed)
        if not on: import copie; copie.sveglia()              # (5.32) finito un lavoro: le copie di FOLDER

    # --- comandi
    def cmd_preview(self, auto=False, path=None):
        if self.busy: return
        self.set_busy(True); self.progress = (0, 0); self.push('progress', i=0, n=0)
        self.worker.jobs.put(('preview', {'auto': auto, 'path': path}))
        # il modello locale dorme finche' non serve: comincia a caricarsi ADESSO, mentre lo scanner fa l'anteprima,
        # cosi' e' pronto per dire fronte/retro nei casi incerti e per leggere le foto appena scansionate
        try:
            if self.state.get('supporto', 'stampe') == 'stampe' and core.AI_AUTO['on']: deep.wake()
        except Exception:
            pass

    def cmd_auto(self):
        if self.busy: return
        # (4.57) SCAN ALL fa la preview nuova, a meno che sul vetro ci siano riquadri controllati e NON ancora
        # scansionati: quelli gia' fatti si rifanno solo col tasto RESCAN (prima, dopo una scansione bastava un clic
        # sul vetro e SCAN ALL riscansionava le stesse foto invece di guardare quelle nuove)
        todo = any(b.get('on') and b.get('state', 'todo') == 'todo' for b in self.boxes)
        if self.preview is not None and self.reviewed and todo:
            self.reviewed = False; self.cmd_scan()
            if not self.busy: self.reviewed = True
        else:
            self.cmd_preview(auto=True)

    def cmd_scan(self):
        if self.busy: return
        if self.film_live and self.state.get('supporto') != 'stampe':
            return self.cmd_film_scan()
        sel = [b for b in self.boxes if b['on']]
        if not sel:
            return self.set_status('No photos selected: run a preview first.', 'warn')
        side = self.state['lato']; dpi = int(self.state['dpi'])
        fronts = self.fronts()
        if side == 'fronte':
            names = []
            n0 = folder_stats()[1]                       # si riparte dal numero più alto davvero presente
            self.state['counter'] = n0
            for _ in sel:
                self.state['counter'] += 1; names.append(f'CS_{self.state["counter"]:04d}')
            self.state['last_front'] = []
            save_state(self.state)
            if set(names) & set(core.nomi_load()): self.push('nomi', nomi=core.nomi_set({n_: '' for n_ in names}))   # (5.32) numero riusato: il nome era della foto di prima
        else:
            stamp = datetime.datetime.now().strftime('%H%M%S')
            names = [LY.inflight_name(stamp, i + 1) for i in range(len(sel))]   # (5.03)
        for i, b in enumerate(self.boxes):
            b['idx'] = i; b['state'] = 'todo' if b['on'] else 'off'
        for b in sel: b['bbox'] = engine.rect_bbox_in(b['rect'], PREVIEW_DPI)
        self.push('boxes', boxes=self.boxes_json())
        self.set_busy(True); self.progress = (0, len(sel)); self.push('progress', i=0, n=len(sel))
        src = self.source if (self.source and os.path.exists(self.source[0])) else None
        self.worker.jobs.put(('scan', dict(boxes=sel, dpi=dpi, side=side, orient=True, names=names, budget_mp=self.print_budget(),
                                          bg=self.bg, contrast=self.contrast, out_color=self.state['uscita'] == 'colore', fronts=fronts,
                                          source=src[0] if src else None, src_dpi=src[1] if src else None)))
        self.source = None

    def cmd_rescan(self):
        """(4.57) RESCAN: le stesse foto (i riquadri sul vetro, come sono adesso) scansionate di nuovo, senza preview"""
        if self.busy: return
        if self.preview is None or not any(b.get('on') for b in self.boxes):
            return self.set_status('Nothing to scan again: no boxes on the glass. Press SCAN ALL.', 'warn')
        for b in self.boxes:
            if b.get('on'): b['state'] = 'todo'
        log_line('RESCAN: le stesse %d foto di nuovo' % sum(1 for b in self.boxes if b.get('on')))
        self.reviewed = False
        self.cmd_scan()

    def cmd_film_scan(self):
        sel = [{'idx': i, 'rect': b['rect'], 'fi': b.get('fi'), 'pv': b.get('pv')} for i, b in enumerate(self.boxes) if b['on']]
        if not sel:
            return self.set_status('No frames selected: click the boxes to include them, or drag to draw one.', 'warn')
        for b in self.boxes: b['state'] = 'todo' if b['on'] else 'off'
        self.push('boxes', boxes=self.boxes_json())
        self.set_busy(True); self.progress = (0, len(sel)); self.push('progress', i=0, n=len(sel))
        self.worker.jobs.put(('film_scan', dict(boxes=sel, dpi=int(self.state.get('dpi_film', 3200)))))

    def cmd_film_reanalyze(self, job='film_reanalyze'):
        if self.busy or not self.film_live: return
        self.set_busy(True); self.worker.jobs.put((job, {}))

    def cmd_stop(self):
        if not self.busy: return
        if getattr(self, 'tool', None):                    # (3.72) rifai scontorno / PDF in corso: si ferma dopo il file che sta facendo
            self.tool_stop = True
            return self.set_status(f'{self.tool}: stopping after the current one…', 'warn')
        if not self.worker.cancel.is_set():
            self.worker.cancel.set()
            self.set_status('Stopping after the current pass. Press STOP again to stop right now.', 'warn')
            self.push('stopping', level=1)
        else:
            self.worker.hard.set(); self.worker.kill_current()
            self.set_status('Stopping as soon as the current pass ends (a few seconds): cutting it mid-way would lock the scanner.', 'warn')
            self.push('stopping', level=2)

    # --- messaggi dal worker
    def on_worker(self, kind, kw):
        if kind == 'status':
            self.set_status(kw['text'])
        elif kind == 'busy':
            if kw.get('text'): self.set_status(kw['text'])
            if not kw['on']:
                self.progress = (self.progress[1], self.progress[1]); self.push('progress', i=self.progress[0], n=self.progress[1])
                self.push('speed', tab=core.film_speed())
        elif kind == 'frac':
            self.push('frac', **kw)
        elif kind == 'scanner_stuck':
            self.push('scanner_stuck', on=bool(kw.get('on')))
        elif kind == 'preview':
            self.on_preview(kw)
        elif kind == 'step':
            b = self.boxes[kw['idx']]; b['state'] = 'doing'
            self.push('box_state', idx=kw['idx'], state='doing')
            self.set_status(kw['text'])
        elif kind == 'done_one':
            if 0 <= kw['idx'] < len(self.boxes):
                self.boxes[kw['idx']]['state'] = 'done'; self.push('box_state', idx=kw['idx'], state='done')
            self.progress = (min(self.progress[0] + 1, self.progress[1]), self.progress[1])
            self.push('progress', i=self.progress[0], n=self.progress[1])
            r = dict(name=kw['name'], note=kw.get('note', ''), warn=bool(kw.get('warn')), k=kw['k'], secs=kw['secs'],
                     v=int(time.time() * 1000), retro=LY.mentions_back(kw['name']), film=bool(kw.get('film')))   # (5.03) 'retro': campo per la pagina
            if kw.get('tipo'): r['tipo'] = kw['tipo']; r['tipo_det'] = kw.get('tipo_det', '')
            make_thumb(kw['path'], kw['name'])
            jp = os.path.join(core.DIR_REST, kw['name'] + '.json')      # copia restaurata gia' pronta (foto piccola)
            if kw.get('rest'): r['rest'] = kw['rest']                    # (3.60) restaurata gia' in pronte
            elif os.path.exists(jp):
                try:
                    with open(jp, encoding='utf-8') as fh: r['rest'] = json.load(fh).get('summary') or 'restored copy'
                except Exception: pass
            self.results.insert(0, r); self.push('result', result=r)
            self.push('counter', counter=folder_stats()[0], backs=backs_count())
        elif kind == 'backend_switch':
            sc = kw.get('scanner') or {}
            if not kw.get('temp'):                       # driver che funziona: resta scelto anche dopo
                old = self.state.get('scanner') or {}
                self.state['scanner'] = {'backend': sc.get('backend'), 'id': sc.get('id'), 'name': sc.get('name') or old.get('name', '')}
                save_state(self.state)
            self.sync_film()
            self.set_status(kw.get('text', ''), 'warn')
            self.push('device', device=self.device_json())
        elif kind == 'scanner_info':
            info = kw['info']
            if info.get('backend') != 'cartella':
                old = self.state.get('scanner_info') or {}
                if info.get('resolutions') is None and old.get('resolutions'): info['resolutions'] = old['resolutions']
                self.state['scanner_info'] = info
                sc = self.state.setdefault('scanner', {})
                if not sc.get('name'): sc['name'] = info.get('name', '')
                save_state(self.state); self.sync_film()
            self.push('device', device=self.device_json())
            if info.get('guessed'):
                self.set_status(f'The file has no resolution: estimated {int(info["dpi"])} dpi from its size. '
                                'Save files with their dpi (TIFF or PNG) for exact sizes.', 'warn')
        elif kind == 'film_limits':
            self.state['film_limits'] = kw['limits']; save_state(self.state)
            self.push('settings', settings=self.settings())
        elif kind == 'front_sig':
            self.state.setdefault('last_front', []).append(kw['entry']); save_state(self.state)
        elif kind == 'fronts_matched':
            for f in self.state.get('last_front', []):
                if f['name'] in kw['names']: f['abbinato'] = True
            save_state(self.state)
        elif kind == 'cancelled':
            for b in self.boxes:
                if b.get('state') == 'doing': b['state'] = 'todo'
            self.push('boxes', boxes=self.boxes_json())
            self.set_status('Stopped. Finished photos are saved.', 'warn')
        elif kind == 'ding':
            ding(kw['ok']); self.push('ding', ok=kw['ok'])
        elif kind == 'error':
            self.set_status('Error: ' + kw['text'], 'err'); ding(False); self.push('ding', ok=False)
            t = kw['text'].lower()
            if any(k in t for k in ('non vede lo scanner', 'nessuno scanner', 'non trovato', 'non risponde', 'not found', 'not responding', 'cannot see', 'no scanner')):
                self.push('need_scanner', text=kw['text'])      # si apre la scelta dello scanner con le alternative
        elif kind == 'doc':
            self.push('doc', pages=kw.get('pages') or 0)
        elif kind == 'feeder_done':
            # (3.78) pagine dall'alimentatore: cartella e PDF pronti
            self.set_status(f"Document feeder: {kw.get('pages')} pages · PDF in {LY.display_path('export')} ({os.path.basename(kw.get('pdf') or '')})", 'ok')   # (5.03)
        elif kind == 'idle':
            self.push('device', device=self.device_json())
            self.push('speed', tab=core.film_speed())
            if self.pending_scan:
                # anteprima automatica finita: si passa subito alla scansione senza "spegnere" il pannello
                self.pending_scan = False; self.busy = False
                self.cmd_scan()
                if self.busy: return
            self.set_busy(False)

    pending_scan = False

    def on_preview(self, kw):
        img = kw['img']
        ok, buf = cv2.imencode('.jpg', img, [cv2.IMWRITE_JPEG_QUALITY, 88])
        with self.lock:
            self.preview = buf.tobytes(); self.preview_ver = int(time.time() * 1000); self.preview_size = [img.shape[1], img.shape[0]]
        raw = kw.get('raw')
        with self.lock:
            self.preview_raw = cv2.imencode('.jpg', raw, [cv2.IMWRITE_JPEG_QUALITY, 88])[1].tobytes() if raw is not None else None
        if kw.get('film') and kw.get('restyle'):
            self.push('preview', ver=self.preview_ver, size=self.preview_size, boxes=self.boxes_json(), contrast=True,
                      reviewed=self.reviewed, film=self.film_live, has_raw=self.preview_raw is not None, geo=self.film_geo,
                      fkind=self.film_kind, reanalyzed=True, restyle=True)
            return
        if kw.get('film'):
            with self.lock:
                self.boxes = [{'rect': b['rect'], 'on': b.get('on', True), 'state': 'todo' if b.get('on', True) else 'off',
                               'fi': b.get('fi'), 'pv': b.get('pv')} for b in kw['boxes']]
                self.source = None; self.film_live = bool(kw.get('live'))
                self.film_geo = kw.get('geo') or []; self.film_pv = kw.get('pv'); self.film_kind = kw.get('fkind')
            n = sum(1 for b in self.boxes if b['on'])
            npart = len(self.boxes) - n
            if not kw.get('live'):                          # file dalla cartella: si converte gia' tutto
                self.reviewed = False
            elif not n:
                self.reviewed = True
                self.set_status('No frames found. Drag on the preview to draw frames by hand, '
                                'or turn LIGHT/CONTRAST or press NEG to see the film holder better.', 'warn')
            elif kw.get('reanalyzed'):
                self.reviewed = True
                self.set_status(f'{n} frames · {kw.get("fmt") or "film"}. If one is off, drag it: it snaps to the strip line and frame spacing.')
            elif kw.get('auto') and not self.state['controlla']:
                self.reviewed = False; self.pending_scan = True
                self.set_status(f'{n} frames found ({kw.get("fmt") or "film"}). Starting: one pass at '
                                f'{self.state.get("dpi_film", 3200)} dpi for each frame.')
            else:
                self.reviewed = True
                self.set_status((f'SAME ROLL {kw["locked"]}: film base and colours locked · ' if kw.get('locked') else '')
                                + f'{n} frames found ({kw.get("fmt") or "film"})'
                                + (f' + {npart} cut off by the holder (excluded, click to include)' if npart else '')
                                + '. Drag a box to move it (Shift: all), arrows to fine-tune, then SCAN.')
            self.push('preview', ver=self.preview_ver, size=self.preview_size, boxes=self.boxes_json(), contrast=True,
                      reviewed=self.reviewed, film=self.film_live, has_raw=self.preview_raw is not None, geo=self.film_geo,
                      fkind=self.film_kind, reanalyzed=bool(kw.get('reanalyzed')))
            return
        self.film_live = False
        with self.lock:
            self.preview_img = img
            self.boxes = [{'rect': b['rect'], 'on': True, 'state': 'todo', 'whole': bool(b.get('whole'))} for b in kw['boxes']]
            self.bg = kw.get('bg'); self.contrast = kw['dark']
            self.source = (kw['source'], kw['src_dpi']) if kw.get('source') else None
        fondo = 'dark backing found: cut along the real shape' if self.contrast else 'white lid: cut along the real shape'
        area = img.shape[0] * img.shape[1]
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img.ndim == 3 else img
        dark = float((gray < 35).mean())
        bg_dark = self.bg is not None and float(self.bg[0]) < 110
        if kw.get('whole'):                                  # (4.24) foto trascinata gia' ritagliata: e' lei la foto
            self.reviewed = False; self.pending_scan = True
            self.set_status(f'{os.path.basename(str(kw.get("source") or ""))}: already a photo (no glass around it) · '
                            'no cutting, everything else as for a scan. Starting.')
        elif dark > 0.12 and not bg_dark:
            self.reviewed = True; ding(False); self.push('ding', ok=False)
            self.set_status(f'Odd preview: {int(dark * 100)}% of the glass is black. Was the lid open, or did something move? '
                            'Close the lid and preview again.', 'warn')
        elif not self.boxes:
            self.reviewed = True; ding(False); self.push('ding', ok=False); self.push('pick_hint', auto=bool(kw.get('auto')))
            self.set_status('I could not tell the photos apart from the lid. Just click on each photo in the preview: '
                            'SCN finds its edges and scans it like the others.', 'warn')
        elif any(b['rect'][1][0] * b['rect'][1][1] > 0.92 * area for b in self.boxes):   # (3.49) prima 0.6: una stampa grande e' normale
            self.reviewed = True; ding(False); self.push('ding', ok=False)
            self.set_status('One box is almost as big as the glass: the background was not recognised. '
                            'Make sure photos don’t touch the edges and the lid is closed.', 'warn')
        else:
            side_note = self.guess_side(img)
            what = 'backs' if self.state['lato'] == 'retro' else 'photos'
            if kw.get('auto') and (not self.state['controlla'] or kw.get('drop')):      # (4.24) i trascinati partono da soli
                self.reviewed = False
                self.set_status(f'Found {len(self.boxes)} {what} · {fondo}.{side_note} Starting.')
                self.pending_scan = True                     # parte appena il worker e' libero
            else:
                self.reviewed = True
                self.set_status(f'Found {len(self.boxes)} {what} · {fondo}.{side_note} Check the boxes and press SCAN.')
        self.push('preview', ver=self.preview_ver, size=self.preview_size, boxes=self.boxes_json(), contrast=self.contrast,
                  reviewed=self.reviewed)


def ding(ok=True):
    try:
        import winsound
        winsound.PlaySound('SystemAsterisk' if ok else 'SystemHand', winsound.SND_ALIAS | winsound.SND_ASYNC)
    except Exception:
        pass


def make_thumb(path, name):
    try:
        im = Image.open(path).convert('RGBA')
        im.thumbnail((420, 420))
        bg = Image.new('RGBA', im.size, (0, 0, 0, 0)); bg.alpha_composite(im)
        bg.save(os.path.join(DIR_MINI, name + '.png'))
    except Exception:
        log_line(traceback.format_exc())


# ------------------------------------------------------------------ (3.72) rifai scontorno · PDF
# (4.52) CODA DEL LABORATORIO: ogni "apply" si salva davvero, anche se SCN e' occupato in quel momento; alla chiusura
# di SCN si aspetta che i salvataggi in coda finiscano (la foto nuova va in pronte al posto della vecchia)
LAB_Q = []
LAB_STATE = {}
LAB_LOCK = threading.Lock()
LAB_RUN = [False]
LAB_DIRTY = {'name': None, 'asking': False, 'winclose': False}


def _lab_push(nm, st, msg=''):
    LAB_STATE[nm] = st
    try: HUB.push('lab_apply', name=nm, stato=st, msg=msg)
    except Exception: pass


def lab_apply_enqueue(nm, tipo):
    with LAB_LOCK:
        LAB_Q[:] = [x for x in LAB_Q if x[0] != nm] + [(nm, tipo)]    # la regolazione piu' nuova vince
        _lab_push(nm, 'in coda' if LAB_RUN[0] else 'in corso')
        if not LAB_RUN[0]:
            LAB_RUN[0] = True
            threading.Thread(target=_lab_worker, daemon=True).start()
    return LAB_STATE[nm]


def lab_pending():
    return bool(LAB_Q) or LAB_RUN[0]


def _lab_worker():
    try:
        while True:
            with LAB_LOCK:
                if not LAB_Q: LAB_RUN[0] = False; return
            with LAB_LOCK:                              # (4.83) non si aspetta la fine della scansione
                if not LAB_Q: LAB_RUN[0] = False; return
                nm, tp = LAB_Q.pop(0)
            _lab_push(nm, 'in corso')
            log_line(f'laboratorio: salvo {nm} (tipo {tp})')
            r = {}
            try: r = lab_save(nm, tp) or {}
            except Exception:
                log_line('laboratorio: ' + traceback.format_exc()[-600:]); r = {'ok': 0, 'error': 'see log.txt'}
            finally:
                try: core.cutlab_close(nm)
                except Exception: pass
            if r.get('error') == 'busy' and not r.get('ok'):          # SCN si e' occupato proprio adesso: si riprova
                with LAB_LOCK:
                    if not any(x[0] == nm for x in LAB_Q): LAB_Q.insert(0, (nm, tp))
                _lab_push(nm, 'in coda'); time.sleep(1); continue
            if r.get('ok'): _lab_push(nm, 'salvata')
            else: _lab_push(nm, 'errore', str(r.get('error') or r.get('last') or 'not saved'))
    except Exception:
        log_line('laboratorio coda: ' + traceback.format_exc()[-600:]); LAB_RUN[0] = False


ESP_VIA = 'edits made by hand removed: they were made on the old cut'       # (5.32)


def lab_save(nm, tipo):
    """(4.83) SALVA DAL LABORATORIO anche mentre SCN scansiona: prima l'apply aspettava la fine della scansione (e il
    laboratorio non si apriva nemmeno). Il taglio rifatto usa il motore in questo processo sotto lo stesso lucchetto
    della scansione (le due cose non si pestano i piedi: la foto e' gia' in pronte, la scansione scrive foto nuove)."""
    h = HUB
    try: r = core.recut_apply(nm, tipo)
    except Exception:
        log_line(traceback.format_exc()); return {'ok': 0, 'error': 'see log.txt'}
    if not r.get('ok'): return {'ok': 0, 'error': r.get('error')}
    make_thumb(r['path'], nm)
    v = int(time.time() * 1000)
    card = next((x for x in h.results if x['name'] == nm), None)
    if card is not None:
        card.update(note=r['note'], warn=bool(r.get('warn')), v=v, secs=r['secs'], tipo=r.get('tipo'), tipo_det=r.get('tipo_det', ''),
                    forzato=bool(r.get('forzato')))
        if r.get('rest') or r.get('esp_via'): card['rest'] = r.get('rest')      # (5.32) una foto che aveva solo ritocchi esperto torna semplice
    if r.get('esp_via'): h.push('results_reset', results=h.results[:60]); h.set_status(f'{nm}: {ESP_VIA}', 'warn')
    h.push('result_update', name=nm, v=v); h.push('result_note', name=nm, note=r['note'])
    h.push('result_tipo', name=nm, tipo=r.get('tipo'), tipo_det=r.get('tipo_det', ''), forzato=bool(r.get('forzato')))
    threading.Thread(target=core.rebuild_catalog, daemon=True).start()
    return {'ok': 1}


def recut_job(names, backs=True, tipo=None):
    """rifa' lo scontorno delle scansioni date (e dei loro retro), una alla volta; ogni foto rifatta torna nel vassoio"""
    h = HUB; todo = []
    for n in names:
        for m in ((n, LY.back_name(n)) if backs and not LY.is_back(n) else (n,)):                # (5.03)
            if m in todo or not os.path.exists(os.path.join(DIR_PRONTE, m + '.png')): continue
            if m != n and not os.path.exists(os.path.join(core.DIR_GREZZE, LY.raw_name(m))): continue
            todo.append(m)
    if not todo:
        h.set_status(f'Recut: none of these names is in {LY.display_path("cut")}.', 'warn'); return {'ok': 0, 'error': f'not in {LY.DIRS["cut"]}'}   # (5.03)
    if h.busy: return {'ok': 0, 'error': 'busy'}
    h.tool, h.tool_stop = 'Recut', False
    h.set_busy(True)
    ok, bad, last, via = 0, 0, '', 0
    try:
        for i, n in enumerate(todo, 1):
            if h.tool_stop: break
            h.set_status(f'Recut {i}/{len(todo)} · {n} · cutting it again from its raw scan…')
            try: r = core.recut_apply(n, tipo)
            except Exception:
                log_line(traceback.format_exc()); r = {'ok': False, 'error': 'see log.txt'}
            if not r.get('ok'):
                bad += 1; last = f"{n}: {r.get('error')}"; continue
            ok += 1
            make_thumb(r['path'], n)
            v = int(time.time() * 1000)
            card = next((x for x in h.results if x['name'] == n), None)
            if card is None:
                card = dict(name=n, note='', warn=False, k=0, secs=r['secs'], v=v, retro=LY.mentions_back(n), film=False)   # (5.03)
                h.results.insert(0, card)
            card.update(note=r['note'], warn=bool(r.get('warn')), v=v, secs=r['secs'], tipo=r.get('tipo'), tipo_det=r.get('tipo_det', ''),
                        forzato=bool(r.get('forzato')))
            if r.get('rest') or r.get('esp_via'): card['rest'] = r.get('rest')
            via += bool(r.get('esp_via'))
            h.push('results_reset', results=h.results[:60])
    finally:
        stopped = h.tool_stop; h.tool = None; h.tool_stop = False
        h.set_busy(False)
    msg = f'Recut: {ok} redone' + (f' · {bad} untouched ({last})' if bad else '') + (' · stopped' if stopped else '')
    if ok: msg += ' · old files kept in ' + LY.display_path('before_recut')   # (5.03)
    if via: msg += f' · {ESP_VIA}'                                              # (5.32)
    h.set_status(msg, 'warn' if bad else 'ok')
    if ok: threading.Thread(target=core.rebuild_catalog, daemon=True).start()
    return {'ok': ok, 'bad': bad, 'error': last}


def pdf_job(names, backs=True):
    """un PDF in A4 con le scansioni date, nell'ordine dato; ogni fronte seguito dal suo retro"""
    h = HUB; files = []
    def add(f):
        if os.path.exists(f) and f not in files: files.append(f)
    for n in names:
        fp = film_paths(n) if _re.fullmatch(r'R\d{4}_\d{2,3}', n) else None
        if fp:
            add(fp[1]); continue
        add(os.path.join(DIR_PRONTE, n + '.png'))
        if backs and not LY.is_back(n):                                                       # (5.03)
            for suf in LY.back_suffixes(): add(os.path.join(DIR_PRONTE, n + suf + '.png'))
    if not files:
        return h.set_status(f'PDF: none of these names is in {LY.display_path("cut")}.', 'warn')   # (5.03)
    if h.busy: return
    h.tool, h.tool_stop = 'PDF', False
    h.set_busy(True)
    out = None
    try:
        class _Stop(Exception): pass
        def prog(i, n_):
            if h.tool_stop: raise _Stop()
            h.set_status(f'PDF · page {i}/{n_}…')
        try:
            out, n, skipped = core.export_pdf(files, prog)
        except _Stop:
            return h.set_status('PDF stopped: no file written.', 'warn')
        except Exception:
            log_line(traceback.format_exc())
            return h.set_status('PDF not written: see log.txt', 'err')
    finally:
        h.tool = None; h.tool_stop = False
        h.set_busy(False)
    h.set_status(f'PDF ready: {n} A4 pages · {LY.display_path("export")}{os.sep}{os.path.basename(out)}'   # (5.03)
                 + (f' · {len(skipped)} files skipped' if skipped else ''), 'warn' if skipped else 'ok')
    try:
        core.open_path(out)
    except Exception: pass


# ------------------------------------------------------------------ retro incerti: scelta manuale del fronte
_cand_cache = {}
_assign_lock = threading.Lock()

def log_rows(limit=3000):
    """registro.csv (+ righe in attesa) -> le scansioni, dalla piu' recente: data, nome, lato, dpi, misura, tempo, nota,
    e se il file c'e' ancora (le foto spostate in _vecchi restano nel registro ma non si aprono)"""
    rows = []
    for f in (core.REGISTRO, getattr(core, 'REGISTRO_ATTESA', '')):
        if not f or not os.path.exists(f): continue
        try:
            with open(f, newline='', encoding='utf-8-sig', errors='replace') as fh:
                rows += [r for r in csv.reader(fh, delimiter=';') if len(r) >= 4 and r[0][:2] == '20']
        except OSError:
            pass
    def num(x):
        try: return float(x)
        except (TypeError, ValueError): return 0.0
    out = []; seen = set()
    for r in reversed(rows[-limit:]):
        r = r + [''] * (12 - len(r))
        nm = r[1].strip(); side = r[2].strip().lower()
        film = side.startswith('pellicola')
        if film: fp = film_paths(nm); ok = bool(fp and (os.path.exists(fp[0]) or os.path.exists(fp[1])))
        else: ok = os.path.exists(os.path.join(DIR_PRONTE, nm + '.png'))
        w, hh = num(r[6]), num(r[7])
        out.append({'t': r[0][:19], 'n': nm, 'side': 'film' if film else ('back' if side == 'retro' else 'front'),
                    'kind': side.replace('pellicola ', '') if film else '', 'dpi': int(num(r[3])),
                    'mm': [round(w * 25.4), round(hh * 25.4)] if w and hh else None, 'ang': num(r[8]), 'secs': int(num(r[10])),
                    'note': core.old_it_en(' '.join(r[11].split()))[:240], 'ok': ok, 'again': nm in seen})   # (5.01) note dei registri vecchi in inglese
        seen.add(nm)
    return {'rows': out, 'total': len(rows), 'file': core.REGISTRO}


def film_paths(name):
    """R0001_03 -> (tif, jpg) nella cartella unica della pellicola (o nella vecchia cartella del rullino, se e' ancora li')."""
    m = _re.fullmatch(r'(R\d{4})_\d{2,3}', name or '')
    if not m: return None
    for d in (core.DIR_PELLICOLA, os.path.join(core.DIR_PELLICOLA, m.group(1))):
        if os.path.exists(os.path.join(d, name + '.jpg')) or os.path.exists(os.path.join(d, name + '.tif')):
            return os.path.join(d, name + '.tif'), os.path.join(d, name + '.jpg')
    return os.path.join(core.DIR_PELLICOLA, name + '.tif'), os.path.join(core.DIR_PELLICOLA, name + '.jpg')


def archive_cards(n=10):
    """(4.68) le schede delle foto gia' pronte in archivio (SCANSIONI\\pronte), le piu' recenti prima"""
    seen = {r['name'] for r in HUB.results}
    try:
        fs = [(e.stat().st_mtime, e.name[:-4]) for e in os.scandir(DIR_PRONTE)
              if e.is_file() and e.name.lower().endswith('.png') and not e.name.startswith('_')
              and not LY.is_to_check(e.name) and not LY.is_orphan_back(e.name)]   # (5.03)   # (4.76) i retro da abbinare stanno nel loro blocco
    except OSError:
        fs = []
    fs.sort(reverse=True)
    tipi = core.tipi_load(); out = []
    for mt, nm in fs:
        if nm in seen: continue
        r = dict(name=nm, note='', warn=False, k=0, secs=0, v=int(mt * 1000), retro=LY.mentions_back(nm),   # (5.03)
                 film=bool(_re.match(r'R\d{4}_\d', nm)), archivio=True)
        tp = tipi.get(nm) or {}
        if tp.get('tipo'): r['tipo'] = tp['tipo']; r['tipo_det'] = core.old_it_en(tp.get('dettaglio', '')); r['forzato'] = bool(tp.get('chiesto'))   # (5.01) _tipi.json vecchi
        if os.path.exists(os.path.join(core.DIR_ORIG, nm + '.json')) or os.path.exists(os.path.join(core.DIR_REST, nm + '.json')): r['rest'] = 'restored copy'
        if len(out) < 12:                              # (4.76) la lettura gia' fatta, sotto la scheda come nella sessione
            try: r['note'] = core.card_note(nm)
            except Exception: pass
        out.append(r)
        if n and len(out) >= n: break
    ph, bk = folder_stats()[0], backs_count()
    return {'items': out, 'total': len(fs), 'photos': ph, 'backs': bk}   # (4.82) stessi numeri dell'intestazione


def ensure_thumb(name):
    if not os.path.exists(os.path.join(DIR_MINI, name + '.png')):
        fp = film_paths(name)
        f = fp[1] if fp else os.path.join(DIR_PRONTE, name + '.png')
        if os.path.exists(f): make_thumb(f, name)

def front_mask(name):
    return core.front_mask(name)

def back_sig(name):
    im = Image.open(os.path.join(DIR_PRONTE, name + '.png')); dpi = int(round(float(im.info.get('dpi', (400, 400))[0])))
    rgba = np.array(im.convert('RGBA')); bgr = cv2.cvtColor(np.ascontiguousarray(rgba[..., :3]), cv2.COLOR_RGB2BGR)
    return engine.shape_signature(bgr, np.ascontiguousarray(rgba[..., 3]), dpi)

def recent_fronts(n=24):
    names = [f['name'] for f in HUB.state.get('last_front', [])]
    try:
        with open(core.REGISTRO, encoding='utf-8') as fh:
            rows = list(csv.reader(fh, delimiter=';'))
        for r in reversed(rows):
            if len(names) >= n: break
            if len(r) > 2 and r[2] == 'fronte' and r[1] not in names: names.append(r[1])
    except Exception:
        pass
    return [x for x in names if os.path.exists(os.path.join(DIR_PRONTE, x + '.png'))]

def just_scanned(n=16, gap_h=2.0):
    """i fronti dell'ultima sessione di scansione (dal piu' recente): quelli dell'ultimo giro + quelli scansionati
    entro ~2 ore dall'ultimo fronte del registro"""
    names = [f['name'] for f in HUB.state.get('last_front', [])]
    try:
        with open(core.REGISTRO, encoding='utf-8', errors='replace') as fh:
            rows = [r for r in csv.reader(fh, delimiter=';') if len(r) > 2 and r[2] == 'fronte' and r[1].startswith('CS_')
                    and '..' not in r[1]]
        last = None
        for r in reversed(rows):
            try: t = datetime.datetime.fromisoformat(r[0])
            except Exception: continue
            if last is None: last = t
            if (last - t).total_seconds() > gap_h * 3600 or len(names) >= n: break
            if r[1] not in names: names.append(r[1])
    except Exception:
        pass
    return [x for x in names if os.path.exists(os.path.join(DIR_PRONTE, x + '.png'))][:n]

def candidates(back):
    fresh = just_scanned()
    key = (back, tuple(fresh))
    if key in _cand_cache: return _cand_cache[key]
    bs = back_sig(back); bh, bw = bs['mask'].shape; P = engine.SIG_PX_MM; out = []
    pool = list(fresh) + [x for x in recent_fronts() if x not in fresh]
    # più tutte le foto della cartella con misure compatibili (le più simili per formato)
    extra = []
    for fn in core.folder_fronts():
        if fn in pool: continue
        m = front_mask(fn)
        if m is None: continue
        fh, fw = m.shape
        dd = min(abs(fw - bw) + abs(fh - bh), abs(fw - bh) + abs(fh - bw)) / P
        if dd <= 6: extra.append((dd, fn))
    pool += [fn for _, fn in sorted(extra)[:30]]
    for fn in pool:
        m = front_mask(fn)
        if m is None: continue
        fh, fw = m.shape
        ok_size = (abs(fw - bw) / P <= 3 and abs(fh - bh) / P <= 3) or (abs(fw - bh) / P <= 3 and abs(fh - bw) / P <= 3)
        mm, k = engine.compare_back({'mask': m}, bs) if ok_size else (1e9, 0)
        out.append(dict(front=fn, mm=None if mm >= 1e8 else round(float(mm), 3), k=int(k),
                        has_back=os.path.exists(os.path.join(DIR_PRONTE, LY.back_name(fn) + '.png')),   # (5.03)
                        size='%.1f × %.1f mm' % (fw / P, fh / P)))
        ensure_thumb(fn)
    # prima i fronti appena scansionati (dal piu' recente), poi gli altri dal piu' simile; il piu' simile in assoluto
    # ha comunque il bollino
    rank = {fn: i for i, fn in enumerate(fresh)}
    for c in out: c['fresh'] = c['front'] in rank
    good = [c['mm'] for c in out if c['mm'] is not None]
    best = min(good) if good else None
    for c in out: c['best'] = best is not None and c['mm'] == best
    out.sort(key=lambda c: (0, rank[c['front']]) if c['fresh'] else (1, c['mm'] is None, c['mm'] or 0))
    _cand_cache[key] = out
    _cand_cache[back] = out
    return out

def _move_set(a, b):
    """rinomina png, contorni, scansione grezza e miniatura da a a b"""
    for d, suf in ((DIR_PRONTE, '.png'), (DIR_PRONTE, LY.get('outline')), (DIR_PRONTE, '.svg'), (core.DIR_GREZZE, LY.get('raw') + '.png'), (DIR_MINI, '.png')):   # (5.03)
        src = os.path.join(d, a + suf)
        if os.path.exists(src): os.replace(src, os.path.join(d, b + suf))
    core.rename_orig(a, b)

def back_to_front(back):
    """(4.84) "THIS IS NOT A BACK": SCN l'ha preso per un retro ma e' una foto (o un documento) a se'. Diventa una foto con
    il suo numero CS nuovo: file, scansione grezza, originale e miniatura cambiano nome, il registro lo scrive, la scheda
    non e' piu' "da abbinare". Il numero si prende dopo quelli gia' riservati da una scansione in corso."""
    with _assign_lock, core.FILE_LOCK:
        n = max(folder_stats()[1], int(HUB.state.get('counter') or 0)) + 1
        new = f'CS_{n:04d}'
        while os.path.exists(os.path.join(DIR_PRONTE, new + '.png')):
            n += 1; new = f'CS_{n:04d}'
        HUB.state['counter'] = n; save_state(HUB.state)
        _move_set(back, new)
        try: os.remove(os.path.join(DIR_MINI, new + '.png'))
        except OSError: pass
        make_thumb(os.path.join(DIR_PRONTE, new + '.png'), new)
        core.registro_append([datetime.datetime.now().isoformat(timespec='seconds'), new, 'fronte', '', '', '', '', '', '', 0, '',
                              f'not a back: photo on its own (prima: {back})'])
        v = int(time.time() * 1000)
        for r in HUB.results:
            if r['name'] == back: r.update(name=new, note='not a back: photo on its own', warn=False, v=v, retro=False, vecchio=False)
        _cand_cache.clear()
        HUB.push('results_reset', results=HUB.results[:60]); HUB.push('counter', counter=folder_stats()[0], backs=backs_count())
    # il restauro era fatto come per un retro (carta e inchiostro): si rifa' come per una foto, dall'originale
    def _redo():
        try:
            if os.path.exists(os.path.join(core.DIR_ORIG, new + '.json')):
                core.rest_apply(new, core.rest_params(new)); make_thumb(os.path.join(DIR_PRONTE, new + '.png'), new)
                HUB.push('result_update', name=new, v=int(time.time() * 1000))
        except Exception:
            log_line('non e\' un retro, restauro: ' + traceback.format_exc()[-400:])
        core.rebuild_catalog()
    threading.Thread(target=_redo, daemon=True).start()
    log_line(f'{back} non e\' un retro: ora {new}')
    return new


def assign_back(back, front, k):
    """collega il retro al fronte scelto: lo gira, lo rinomina FRONTE_retro, aggiorna registro e vassoio.
    Se quel fronte aveva già un retro, i due si scambiano il nome (utile quando due retro sono invertiti)."""
    with _assign_lock, core.FILE_LOCK:
        new = LY.back_name(front) if front else LY.orphan_back_name(datetime.datetime.now().strftime('%H%M%S'))   # (5.03)
        if new == back:                                   # confermato così com'è
            for r in HUB.results:
                if r['name'] == back: r.update(note='confirmed by hand', warn=False)
            HUB.push('results_reset', results=HUB.results[:60]); return new
        displaced = None
        if os.path.exists(os.path.join(DIR_PRONTE, new + '.png')):
            displaced = back + '__scambio'; _move_set(new, displaced)
        src = os.path.join(DIR_PRONTE, back + '.png'); im = Image.open(src); dpi = im.info.get('dpi', (400, 400))
        im.load(); keep = _keep_text(im)
        if k: im = im.transpose({1: Image.ROTATE_270, 2: Image.ROTATE_180, 3: Image.ROTATE_90}[k])
        dst = os.path.join(DIR_PRONTE, new + '.png'); im.save(dst, dpi=dpi, pnginfo=keep)
        os.remove(src)
        had_svg = False
        for suf in (LY.get('outline'), '.svg'):   # (5.03)
            p = os.path.join(DIR_PRONTE, back + suf)
            if os.path.exists(p): os.remove(p); had_svg = True
        try:
            a = np.array(im.convert('RGBA'))[..., 3]
            if (core.QUALITY.get('svg') or had_svg) and (a < 255).any(): engine.mask_to_svg(a, float(dpi[0]), dst[:-4] + LY.get('outline'))   # (5.03)
        except Exception:
            log_line(traceback.format_exc())
        g = os.path.join(core.DIR_GREZZE, LY.raw_name(back))                             # (5.03)
        if os.path.exists(g): os.replace(g, os.path.join(core.DIR_GREZZE, LY.raw_name(new)))
        core.rename_orig(back, new)                       # (3.63) l'originale prima del restauro segue il retro
        if k: core.rotate_extras(new, {1: 3, 2: 2, 3: 1}[k])
        mini = os.path.join(DIR_MINI, back + '.png')
        if os.path.exists(mini): os.remove(mini)
        make_thumb(dst, new)
        if displaced: _move_set(displaced, back)          # il vecchio retro prende il nome "da verificare"
        mm = next((c['mm'] for c in _cand_cache.get(back, []) if c['front'] == front), None)
        note = (f'matched by hand to {front}' + (f' · edge difference {mm:.2f} mm' if mm is not None else '')) if front else 'no front: set aside'
        core.registro_append([datetime.datetime.now().isoformat(timespec='seconds'), new, 'retro', '', '', '', '', '', '', k * 90, '', note + f' · previous name: {back}'])   # (5.01) nota in inglese, pezzo a se' (si traduce)
        if front:
            for f in HUB.state.get('last_front', []):
                if f['name'] == front: f['abbinato'] = True
            save_state(HUB.state)
        v = int(time.time() * 1000)
        for r in HUB.results:
            if r['name'] == back: r.update(name=new, note=note, warn=not front, v=v, retro=True)
        if displaced:
            for r in HUB.results:
                if r['name'] == new and r['note'] != note:
                    r.update(name=back, note='swapped: to check', warn=True, v=v); break
            if not any(r['name'] == back for r in HUB.results):
                HUB.results.insert(0, dict(name=back, note='swapped: to check', warn=True, k=0, secs=0, v=v, retro=True))
        _cand_cache.clear()
        HUB.push('results_reset', results=HUB.results[:60]); HUB.push('counter', counter=folder_stats()[0], backs=backs_count())
        return new


HUB = Hub()


def _on_extra(name, summ):
    """(3.58) la copia restaurata e' pronta: la scheda nel vassoio mostra il tasto del confronto prima/dopo"""
    for r in HUB.results:
        if r.get('name') == name: r['rest'] = summ or 'restored copy'
    HUB.push('restored', name=name, rest=summ or 'restored copy')
core.ON_EXTRA = _on_extra


def rest_thumb(name):
    """(3.59) miniatura della copia restaurata per la scheda nel vassoio (rifatta se la copia e' piu' nuova: rotazioni)"""
    src = os.path.join(core.DIR_REST, name + '.png')
    if not os.path.exists(src):                   # (3.60) la foto restaurata e' quella in pronte: miniatura di sempre
        ensure_thumb(name); f = os.path.join(DIR_MINI, name + '.png')
        return f if os.path.exists(f) else None
    d = LY.path(core.OUT, 'thumbs_restored'); os.makedirs(d, exist_ok=True)   # (5.03)
    dst = os.path.join(d, name + '.png')
    if not os.path.exists(dst) or os.path.getmtime(dst) < os.path.getmtime(src):
        try:
            im = Image.open(src).convert('RGBA'); im.thumbnail((420, 420))
            bg = Image.new('RGBA', im.size, (0, 0, 0, 0)); bg.alpha_composite(im); bg.save(dst)
        except Exception:
            log_line(traceback.format_exc()); return None
    return dst


def view_jpeg(name, src, w):
    """foto intera rimpicciolita su fondo scuro, per il confronto: src 'orig' (pronte) o 'rest' (restaurate)"""
    # (3.60) originale in 'originali' e restaurata in 'pronte'; le foto della 3.58-3.59: originale in pronte, copia in restaurate
    fp = film_paths(name)
    if fp: f = fp[1] if src == 'rest' else core.rest_files(name)[1][:-4] + '.jpg'     # (5.32) pellicola: il JPG di adesso e quello com'era
    else: f = os.path.join(core.DIR_REST if src == 'rest' else core.DIR_ORIG, name + '.png')
    if not os.path.exists(f): f = fp[1] if fp else os.path.join(DIR_PRONTE, name + '.png')
    if not os.path.exists(f): return None
    # (5.0) il confronto riaperto (o la stessa foto chiesta di nuovo) non rifa' tutto: si tiene l'ultima manciata di JPEG,
    # riconosciuti da file, data di modifica, peso e misura (un file cambiato ha un'altra chiave e si rifa')
    try:
        st = os.stat(f); key = (f, st.st_mtime_ns, st.st_size, w)
    except OSError: key = None
    with _VIEW_LOCK:
        if key is not None and key in _VIEW_CACHE:
            _VIEW_CACHE.move_to_end(key); return _VIEW_CACHE[key]
    import io
    im = Image.open(f).convert('RGBA'); im.thumbnail((w, w), Image.LANCZOS)
    bg = Image.new('RGBA', im.size, (34, 34, 34, 255)); bg.alpha_composite(im)
    b = io.BytesIO(); bg.convert('RGB').save(b, 'JPEG', quality=90); data = b.getvalue()
    if key is not None:
        with _VIEW_LOCK:
            _VIEW_CACHE[key] = data
            while len(_VIEW_CACHE) > 12: _VIEW_CACHE.popitem(last=False)
    return data


_VIEW_CACHE = __import__('collections').OrderedDict()     # (5.0) vedi view_jpeg
_VIEW_LOCK = threading.Lock()


def pump():
    while True:
        kind, kw = HUB.worker.ui.get()
        try:
            HUB.on_worker(kind, kw)
        except Exception:
            log_line(traceback.format_exc())


def on_health(state, name):
    HUB.health, HUB.scanner_name = state, name
    HUB.push('health', state=state, scanner=name)


# ------------------------------------------------------------------ HTTP
def _no_home(t):
    """(5.0) privacy del report: la cartella dell'utente diventa ~ (il nome dell'account non parte). (5.31) vale per
    TUTTI i file del report (log compresi, prima partivano cosi' com'erano) e copre anche i percorsi scritti in JSON
    (barre doppie), con le barre al contrario, il nome dell'account da solo e il nome del computer. Il log su disco non
    si tocca: si pulisce solo la copia che va nel report."""
    try:
        fl = re.I if os.name == 'nt' else 0
        home = os.path.expanduser('~').rstrip('\\/')
        if len(home) >= 4:                               # '/' o 'C:' : niente da togliere
            for h in sorted({home, home.replace('\\', '/'), home.replace('/', '\\'), home.replace('\\', '\\\\'),
                             home.replace('/', '\\\\')}, key=len, reverse=True):
                t = re.sub(re.escape(h) + r'(?![\w.-])', '~', t, flags=fl)
        names = set()
        try:
            import getpass; names.add(getpass.getuser())
        except Exception: pass
        names.add(os.path.basename(home)); names.add(os.environ.get('USERNAME') or ''); names.add(os.environ.get('USER') or '')
        def drop(n, tag, f):
            if len(n) >= 5:                              # nome lungo: dovunque compaia come parola
                return re.sub(r'(?<![\w-])' + re.escape(n) + r'(?![\w-])', tag, t_[0], flags=f)
            # nome corto ('max', 'ale'): solo dentro un percorso o un indirizzo, per non rovinare parole del log
            return re.sub(r'(?<=[\\/@])' + re.escape(n) + r'(?=[\\/:]|\b)', tag, t_[0], flags=f)
        t_ = [t]
        for n in sorted({n for n in names if n and len(n) >= 3}, key=len, reverse=True):
            t_[0] = drop(n, '<user>', fl)
        import platform
        pc = platform.node() or os.environ.get('COMPUTERNAME') or ''
        if len(pc) >= 3: t_[0] = drop(pc, '<pc>', re.I)
        t = t_[0]
    except Exception: pass
    return t


def _scrub_file(b):
    """(5.31) un file di testo del report, con _no_home applicato"""
    return _no_home(b.decode('utf-8', 'replace')).encode('utf-8')


def make_report(dest=None, commento=None):
    """(4.17) BETA: un file solo da mandare quando qualcosa non va. Dentro: log, sistema, scanner, impostazioni,
    diagnosi se c'e'. Niente foto e niente testi letti dalle foto. (4.31) dest: cartella; commento: il testo di chi
    manda il report (va nello zip come commento.txt)."""
    import zipfile, platform
    out = os.path.join(dest or os.path.dirname(core.OUT), f'SCN_report_{datetime.datetime.now():%Y%m%d_%H%M%S}.zip')   # (4.24) accanto a SCANSIONI
    info = [f'SCN {VERSION}  codice {CODE}', f'creato {datetime.datetime.now():%Y-%m-%d %H:%M:%S}',
            f'sistema {platform.platform()}  {macchina.descrivi()}  core {os.cpu_count()}',
            f'python {sys.version.split()[0]}  {sys.executable}', f'cartella {HERE}']
    for mod in ('numpy', 'cv2', 'PIL', 'onnxruntime', 'webview', 'rapidocr'):
        try: info.append(f'  {mod} {getattr(__import__(mod), "__version__", "ok")}')
        except Exception as e: info.append(f'  {mod} --  {type(e).__name__}')
    try:
        st = HUB.state if HUB else {}
        info.append(f'scanner {json.dumps(st.get("scanner"), ensure_ascii=False)}  modo {st.get("supporto")}/{st.get("tipo")}')
        info.append(f'occupato {HUB.busy}  pronto {HUB.ready}  stato: {getattr(HUB, "status", "")}')
    except Exception as e: info.append(f'stato non leggibile: {e}')
    try:
        import deep; ds = deep.status(); info.append(f'lettura {ds.get("level")}  installati {ds.get("installed")}')
    except Exception: pass
    try:
        du = __import__('shutil').disk_usage(HERE); info.append(f'spazio libero {du.free // 2**30} GB su {du.total // 2**30} GB')
    except Exception: pass
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as z:
        z.writestr('sistema.txt', _no_home('\n'.join(info) + '\n'))    # (5.0) la cartella dell'utente diventa ~ (niente nome dell'account)
        if commento: z.writestr('commento.txt', commento)
        for f, cap in ((core.LOG, 3 * 2**20), (os.path.join(HERE, 'log_vecchio.txt'), 2**20)):
            try:
                with open(f, 'rb') as fh:
                    fh.seek(max(0, os.path.getsize(f) - cap)); z.writestr(os.path.basename(f), _scrub_file(fh.read()))   # (5.31)
            except OSError: pass
        for f in (core.STATE, os.path.join(HERE, 'diagnosi.txt'), os.path.join(HERE, 'twain_sonda.json'),
                  os.path.join(HERE, 'velocita_scanner.json'),
                  os.path.join(HERE, 'avvio.log'), os.path.join(HERE, 'install.log')):   # (4.61) Mac: avvio e installazione
            try:
                if os.path.isfile(f) and os.path.getsize(f) < 4 * 2**20:
                    with open(f, 'rb') as fh: z.writestr(os.path.basename(f), _scrub_file(fh.read()))      # (5.31) anche questi
            except OSError: pass
    return out


# ------------------------------------------------------------------ (4.31) REPORT DENTRO L'APP
# Il report va a un piccolo "postino" (Google Apps Script sull'account del team di SCN (the SCN team), 5.0) che spedisce la mail con lo zip in
# allegato: nell'app non c'e' nessun indirizzo e nessuna password, solo l'indirizzo del postino e una chiave.
REPORT_URL = ''                                   # https://script.google.com/macros/s/.../exec (vuoto = solo coda locale)
REPORT_KEY = ''                                   # (5.31) la chiave non sta piu' nel codice pubblico: e' in report.json (solo nei pacchetti)
REPORT_DIR = os.path.join(HERE, '.report_coda')   # i report non ancora spediti (senza internet): ripartono all'avvio
RUN_MARK = os.path.join(HERE, '.in_corso')        # c'e' mentre SCN e' aperto: se all'avvio c'e' gia', l'ultima volta si e' chiuso male
CRASH_PREV = False
_REP_LOCK = threading.Lock()


def _report_cfg():
    try:
        with open(os.path.join(HERE, 'report.json'), encoding='utf-8') as fh: return json.load(fh) or {}
    except Exception: return {}


def _report_url():
    u = _report_cfg().get('url')
    return u if isinstance(u, str) and u.startswith('https://') else REPORT_URL


def _report_key():
    k = _report_cfg().get('key')
    return k if isinstance(k, str) and k else REPORT_KEY


def _report_post(meta, zpath):
    """spedisce un report (meta + zip) al postino -> (ok, errore)"""
    import base64, urllib.request
    url = _report_url()
    if not url: return False, 'postino non configurato'
    with open(zpath, 'rb') as fh: raw = fh.read()
    body = dict(meta, key=_report_key(), name=os.path.basename(zpath), zip=base64.b64encode(raw).decode('ascii'))
    req = urllib.request.Request(url, data=json.dumps(body).encode('utf-8'), headers={'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=60) as r: ans = r.read().decode('utf-8', 'replace')
        try: j = json.loads(ans)
        except Exception: return False, 'risposta strana dal postino: ' + ans[:120]
        return bool(j.get('ok')), j.get('error') or ''
    except Exception as e:
        return False, '%s: %s' % (type(e).__name__, e)


def send_report(commento, contatto='', crash=False):
    """il tasto REPORT: zip (log, sistema, commento) -> mail al team di SCN (the SCN team). Senza internet resta in coda e riparte da solo. (5.0) Senza destinazione configurata: zip salvato accanto all'archivio."""
    import platform
    commento = (commento or '').strip()[:8000]; contatto = (contatto or '').strip()[:200]
    head = (f'SCN {VERSION} · {platform.platform()} · {datetime.datetime.now():%Y-%m-%d %H:%M}'
            + (' · DOPO UNA CHIUSURA IMPROVVISA' if crash else '') + (f'\ncontatto: {contatto}' if contatto else ''))
    if not _report_url():
        # (5.0) nessuna destinazione configurata (niente report.json, REPORT_URL vuoto): niente coda e niente promesse.
        # Lo stesso zip del tasto /api/report, accanto all'archivio, e si apre la cartella: chi l'ha avuto lo manda a chi
        # gli ha dato SCN. Vale anche per il report dopo una chiusura improvvisa.
        with _REP_LOCK:
            f = make_report(None, head + '\n\n' + (commento or '(nessun commento)') + '\n')
        log_line('report salvato come file (nessuna destinazione configurata): ' + os.path.basename(f))
        try: core.open_path(os.path.dirname(f))
        except Exception: pass
        return {'ok': True, 'sent': False, 'saved': True, 'file': os.path.basename(f), 'path': f, 'folder': os.path.dirname(f)}
    os.makedirs(REPORT_DIR, exist_ok=True)
    with _REP_LOCK:
        f = make_report(REPORT_DIR, head + '\n\n' + (commento or '(nessun commento)') + '\n')
        meta = {'version': VERSION, 'os': platform.platform(), 'machine': macchina.descrivi(), 'comment': commento,
                'contact': contatto, 'crash': bool(crash), 'when': datetime.datetime.now().isoformat(timespec='seconds')}
        with open(f[:-4] + '.json', 'w', encoding='utf-8') as fh: json.dump(meta, fh, ensure_ascii=False)
        ok, err = _report_post(meta, f)
        if ok:
            for x in (f, f[:-4] + '.json'):
                try: os.remove(x)
                except OSError: pass
            log_line('report spedito' + (' (dopo una chiusura improvvisa)' if crash else ''))
            return {'ok': True, 'sent': True}
        log_line('report in coda (riparte da solo): ' + err)
        return {'ok': True, 'sent': False, 'queued': True, 'error': err, 'file': os.path.basename(f)}


# ------------------------------------------------------------------ (5.29) AVVISO DI AGGIORNAMENTO
# All'avvio una sola domanda a GitHub: qual e' l'ultima Release pubblica di SCN. Non si manda niente (nessun dato, nessuna
# statistica): e' la stessa richiesta che fa un browser aprendo la pagina. Se c'e' una versione piu' nuova, la pagina mostra
# un avviso con DOWNLOAD (lo zip giusto per questo sistema, nel browser) e LATER. Si spegne nella finestra SCANNER (updates).
UPDATE = {}
# (5.32) INSTALLAZIONE DA SOLA (aggiorna.py), solo se accesa in SETTINGS > updates. AGG: a che punto e', per la finestra.
# Di serie SCN avvisa soltanto: un clic su UPDATE la scarica, la controlla e la installa; accesa "install by itself" lo fa da solo
# quando SCN si chiude. _AGG_REL: la Release trovata, _AGG_CHIESTA: l'ha chiesta chi usa SCN col tasto.
AGG = {'fase': '', 'perc': None, 'testo': ''}
_AGG_REL, _AGG_CHIESTA, _AGG_PUO = [None], [False], [0.0, None]


def _vtuple(v):
    try: return tuple(int(x) for x in re.findall(r'\d+', str(v))[:3])
    except Exception: return (0,)


def check_update():
    """chiede a GitHub l'ultima Release; se e' piu' nuova di questa, la ricorda e avvisa la pagina"""
    import aggiorna
    if not HUB.state.get('aggiorna', True): return
    try: j = aggiorna.ultima()
    except Exception as e:
        log_line('aggiornamenti: nessuna risposta (%s)' % type(e).__name__); return
    tag = str(j.get('tag_name') or '')
    if not re.fullmatch(r'[vV]?\d+(\.\d+){1,2}', tag) or j.get('draft') or j.get('prerelease') or _vtuple(tag) <= _vtuple(VERSION): return
    p = aggiorna.posto(); asset = aggiorna.scegli(j, p['tipo'] if p else None)
    url = str((asset or {}).get('browser_download_url') or ''); page = str(j.get('html_url') or '')
    if not page.startswith('https://github.com/criticalhitclub/SCN/'): page = 'https://github.com/criticalhitclub/SCN/releases/latest'
    if not url.startswith('https://github.com/criticalhitclub/SCN/'): url = page
    v = re.sub(r'^[vV]', '', tag)
    si = bool(asset and p and aggiorna.impronta(asset) and not aggiorna.puo(p))       # si puo' fare con un clic? se no resta DOWNLOAD
    _AGG_REL[0] = (j, asset) if si else None
    UPDATE.clear(); UPDATE.update(version=v, url=url, page=page)
    log_line('aggiornamenti: c\'e\' SCN ' + v)
    HUB.push('update', **UPDATE)
    if si and HUB.state.get('aggiorna_auto'):
        if HUB.state.get('agg_salta') == v: log_line('aggiornamenti: questa versione non si e\' installata, da sola non si riprova')
        else: prepara_update(j, asset)


def agg_json():
    if _AGG_PUO[1] is None or time.time() - _AGG_PUO[0] > 600:      # la prova di scrittura nella cartella di SCN: non a ogni messaggio
        try:
            import aggiorna
            p = aggiorna.posto(); _AGG_PUO[:] = [time.time(), {'puo': bool(p), 'perche': aggiorna.puo(p)}]
        except Exception as e: _AGG_PUO[:] = [time.time(), {'puo': False, 'perche': str(e)[:200]}]
    return dict(AGG, **_AGG_PUO[1], trovata=bool(_AGG_REL[0]), chiesta=_AGG_CHIESTA[0])


def agg_dico(fase, testo='', perc=None):
    AGG.update(fase=fase, testo=testo, perc=perc); HUB.push('agg', agg=agg_json())


_AGG_LOCK = threading.Lock()


def prepara_update(rel, asset, chiesta=False):
    """(5.32) scarica e controlla la versione nuova in sottofondo; si installa alla chiusura di SCN (o col tasto)"""
    import aggiorna
    if not _AGG_LOCK.acquire(blocking=False): return
    try:
        v = UPDATE['version']; p = aggiorna.posto()
        if not p or aggiorna.puo(p): return                      # il motivo sta scritto nella finestra SCANNER
        male = aggiorna._json(os.path.join(p['lavoro'], 'esito.json'))
        if not chiesta and male.get('versione') == v and not male.get('ok'):     # gia' provata e non andata: resta l'avviso col download
            log_line(f'aggiornamento: SCN {v} non si era installato ({male.get("errore")}), non riprovo da solo'); return
        ult = [-1]

        def avanti(fatto, tot):
            pc = int(fatto * 100 / tot) if tot else 0
            if pc != ult[0]: ult[0] = pc; agg_dico('scarico', '', pc)
        agg_dico('scarico', '', 0)
        aggiorna.prepara(rel, asset, v, VERSION, p, log_line, avanti)
        agg_dico('pronto')
    except Exception as e:
        log_line(f'aggiornamento: {type(e).__name__} {e}'); agg_dico('errore', str(e))
    finally:
        _AGG_LOCK.release()


def installa_update(riapri):
    """SCN si sta chiudendo: se la versione nuova e' pronta, la installa un processo a parte. Non ferma mai la chiusura."""
    try:
        import aggiorna
        if not (HUB.state.get('aggiorna_auto') or riapri or _AGG_CHIESTA[0]) or not aggiorna.pronto(): return False
        pids = [os.getpid()] + ([os.getppid()] if '--hosted' in sys.argv else []) + list(core.CUTPOOL.pids)
        return aggiorna.lancia(riapri, pids, log_line)
    except Exception:
        log_line('aggiornamento: ' + traceback.format_exc()[-600:]); return False


def esito_update():
    """all'avvio: com'e' andato l'aggiornamento fatto mentre SCN era chiuso"""
    try:
        import aggiorna
        r = aggiorna.esito()
        if r.get('ok'):
            log_line(f'aggiornamento: da SCN {r.get("da")} a {r.get("versione")}'); HUB.set_status(f'SCN was updated to {r.get("versione")}.', 'ok')
        elif r and not r.get('vecchio'):
            log_line(f'aggiornamento non riuscito: {r.get("errore")}')
            HUB.state['agg_salta'] = r.get('versione'); save_state(HUB.state)         # (5.32) permesso negato o versione guasta: non si riscarica a ogni avvio
            HUB.set_status(f'SCN {r.get("versione")} could not be installed ({r.get("errore")}): this version keeps working. You can update by hand.', 'warn')
        if aggiorna.pronto(): agg_dico('pronto')                 # scaricata la volta scorsa e non ancora installata
    except Exception:
        log_line('aggiornamento: ' + traceback.format_exc()[-600:])


# ------------------------------------------------------------------ (5.32) SCANNER CONDIVISO (condivisione.py)
def _cond_info():
    """lo scanner di questo computer, come lo vedono le postazioni"""
    c = core.CFG; be = c.get('backend', 'wia'); i = HUB.state.get('scanner_info') or {}
    ok = be not in ('cartella', 'remoto') and HUB.health != 'scollegato'
    return {'ok': ok, 'name': c.get('name') or HUB.scanner_name or be.upper(), 'scn': VERSION, 'bed': i.get('bed'),
            'fogli': be in FEEDER_BE, 'resolutions': i.get('resolutions')}


def _cond_libero():
    # due sguardi: fra "anteprima pronta" e la vera fine del lavoro SCN sembra libero per un attimo
    ok = lambda: HUB.ready and not HUB.busy and not HUB.worker.busy and not _QUITTING[0] and HUB.worker.jobs.empty()
    if not ok(): return False
    time.sleep(0.3); return ok()


def _cond_esegui(p):
    import condivisione
    if core.CFG.get('backend') in ('cartella', 'remoto', None): raise condivisione.Errore('non_trovato', 'no scanner is selected on the computer that shares it')
    if p.ric['tipo'] == 'fogli' and core.CFG.get('backend') not in FEEDER_BE: raise condivisione.Errore('no_feeder', 'the shared scanner has no document feeder that SCN can use')
    fine, esito = threading.Event(), []
    with HUB.lock:
        if HUB.busy: raise condivisione.Errore('occupato', 'the scanner was just taken')
        HUB.busy = True
    HUB.set_busy(True)
    HUB.worker.jobs.put(('remoto', {'p': p, 'fatto': lambda e: (esito.append(e), fine.set())}))
    fine.wait()
    if esito[0]: raise condivisione.Errore(*esito[0])


def _cond_crea():
    import condivisione
    return condivisione.Server(_cond_info, _cond_libero, _cond_esegui, log_line, lambda: HUB.push('condiviso', cond=COND.pubblico()))


COND = _cond_crea()


def cond_json():
    """per la finestra SCANNER, che lo richiede aprendosi: spenta e senza scanner abbinati non si prova niente (None)"""
    try:
        import condivisione
        c = condivisione.leggi()
        return COND.pubblico() if c['attivo'] or c['server'] else None
    except Exception:
        log_line('condivisione: ' + traceback.format_exc()[-300:]); return None


FEEDER_BE = ('wia', 'twain64', 'wsd', 'ipp', 'escl', 'esclusb', 'ica')      # driver con l'alimentatore dei fogli


def flush_reports():
    """all'avvio: i report rimasti in coda (senza internet) ripartono"""
    try: names = sorted(n for n in os.listdir(REPORT_DIR) if n.endswith('.zip'))
    except OSError: return
    for n in names:
        z = os.path.join(REPORT_DIR, n)
        try:
            with open(z[:-4] + '.json', encoding='utf-8') as fh: meta = json.load(fh)
        except Exception: meta = {'version': VERSION, 'comment': '(report rimasto in coda)'}
        meta['queued'] = True
        ok, err = _report_post(meta, z)
        if not ok: return                                      # ancora niente internet: ci si riprova al prossimo avvio
        for x in (z, z[:-4] + '.json'):
            try: os.remove(x)
            except OSError: pass
        log_line('report in coda spedito: ' + n)


def run_mark_start():
    """se il segno c'e' gia', l'ultima volta SCN non si e' chiuso dalla sua finestra (crash, blocco, spento a forza)"""
    global CRASH_PREV
    CRASH_PREV = os.path.exists(RUN_MARK)
    try:
        with open(RUN_MARK, 'w') as fh: fh.write(str(os.getpid()))
    except OSError: pass


_QUITTING = [False]
_RIAPRI = [False]                                    # (5.32) RESTART AND UPDATE: alla fine SCN si riapre


def quit_now(why='finestra chiusa'):
    """(4.33) LA X CHIUDE SCN DAVVERO. Prima: con la finestra chiusa SCN restava acceso finche' la scansione in corso non
    finiva (con uno scanner in errore: per sempre, e la finestra si riattaccava alla copia vecchia). Adesso: si ferma il
    lavoro, si chiede al ponte dello scanner di chiudere la passata come vuole TWAIN, si aspetta poco, e si spegne tutto."""
    if _QUITTING[0]: return
    _QUITTING[0] = True
    log_line(f'{why}: spengo SCN')
    try:
        w = HUB.worker; w.cancel.set(); w.hard.set(); w.kill_current()
    except Exception: pass
    try: COND.ferma()                                  # (5.32) scanner condiviso: porte chiuse, niente immagini lasciate sul disco
    except Exception: pass
    try: core.bridge_stop(2)
    except Exception: pass
    t0 = time.time()
    while time.time() - t0 < 12:                       # una passata TWAIN si chiude in pochi secondi
        try:
            if not HUB.busy and not core.ACTIVE_BRIDGES: break
        except Exception: break
        time.sleep(0.5)
    if core.extras_pending():                          # (4.86) le copie girate in coda finiscono prima di chiudere
        t1 = time.time()
        while core.extras_pending() and time.time() - t1 < 60: time.sleep(0.2)
    if lab_pending():                                  # (4.52) un salvataggio del laboratorio in coda o in corso finisce prima
        log_line('chiusura: aspetto il salvataggio del laboratorio')
        t1 = time.time()
        while lab_pending() and time.time() - t1 < 120: time.sleep(0.3)
    if os.name == 'nt':
        import subprocess
        for pid in list(getattr(core, 'ACTIVE_BRIDGES', ())):     # ponte che non ha risposto: scanner gia' fermo
            log_line(f'chiusura: il ponte {pid} non ha chiuso la passata, lo fermo')
            subprocess.run(['taskkill', '/F', '/T', '/PID', str(pid)], capture_output=True, creationflags=core.NOWIN)
    try: core.free_scanner(kill_orphans=False)
    except Exception: pass
    try: deep.stop()
    except Exception: pass
    try:
        for pid in list(core.CUTPOOL.pids):
            if os.name == 'nt':
                import subprocess
                subprocess.run(['taskkill', '/F', '/T', '/PID', str(pid)], capture_output=True, creationflags=core.NOWIN)
            else:
                os.kill(pid, 9)
    except Exception: pass
    run_mark_end()
    installa_update(_RIAPRI[0])                        # (5.32) la versione nuova, se e' pronta: con SCN chiuso
    os._exit(0)


def crash_prev_once():
    global CRASH_PREV
    cp = CRASH_PREV; CRASH_PREV = False
    return cp


def run_mark_end():
    try: os.remove(RUN_MARK)
    except OSError: pass


def list_themes():
    """(3.80) i temi dell'interfaccia: i file temi/*.css; il titolo e' la prima riga di commento. 'classico' per primo."""
    d = os.path.join(HERE, 'temi'); out = []
    try:
        for f in sorted(os.listdir(d)):
            if not re.fullmatch(r'[a-z0-9_-]{1,40}\.css', f): continue
            try:
                m = re.match(r'\s*/\*\s*(.*?)\s*(\*/|$)', open(os.path.join(d, f), encoding='utf-8').readline())
            except Exception: m = None
            out.append({'nome': f[:-4], 'titolo': (m.group(1) if m and m.group(1) else f[:-4]).upper()[:24]})
    except OSError: pass
    out.sort(key=lambda t: (t['nome'] != 'classico', t['nome']))
    return out


_REFUSED = [0]                                       # (5.0) richieste rifiutate da _foreign (per non riempire il log)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def parse_request(self):
        """(5.0) UN SOLO CONTROLLO per ogni richiesta (tutti i metodi): risponde solo a chi parla con QUESTO server.
        Host deve essere 127.0.0.1 / localhost / [::1] con la nostra porta (niente DNS rebinding); un Origin, se c'e',
        deve essere il nostro; senza Origin, le richieste che cambiano qualcosa le accetta solo se il browser non dice
        che arrivano da un altro sito (Sec-Fetch-Site). La finestra dell'app, la scheda del browser, gli script e
        l'altra copia di SCN (urllib, senza Origin) passano; una pagina web qualsiasi no.
        Eccezione: GET /api/ping si puo' leggere da ovunque (Origin 'null' della schermata di caricamento, che e' un file
        o HTML in memoria): solo lettura, dice solo che SCN c'e' e la sua versione."""
        if not super().parse_request(): return False
        why = self._foreign()
        if why is None: return True
        _REFUSED[0] += 1
        if _REFUSED[0] <= 30:                          # una pagina estranea che insiste non riempie il log
            try: log_line(f'richiesta rifiutata ({why}): {self.command} {self.path[:120]}' + (' (le prossime non si scrivono)' if _REFUSED[0] == 30 else ''))
            except Exception: pass
        self.close_connection = True
        self._send(403, {'error': 'forbidden'})
        return False

    def _foreign(self):
        """(5.0) None = richiesta nostra; altrimenti il motivo del rifiuto"""
        port = self.server.server_address[1]
        own = {f'127.0.0.1:{port}', f'localhost:{port}', f'[::1]:{port}'}
        host = (self.headers.get('Host') or '').strip().lower()
        if host not in own: return 'host ' + host[:60]
        p = urlparse(self.path).path
        ping = self.command == 'GET' and p == '/api/ping'
        org = self.headers.get('Origin')
        if org is not None:
            if ping: return None
            if org.strip().lower() not in {'http://' + h for h in own}: return 'origin ' + org[:60]
            return None
        site = (self.headers.get('Sec-Fetch-Site') or '').strip().lower()
        if self.command in ('GET', 'HEAD'):
            # letture: una pagina estranea non puo' leggerne la risposta; si fermano solo le chiamate /api/ (alcune
            # fanno lavorare SCN) chieste da un altro sito. La navigazione verso / (schermata di caricamento) passa.
            if site in ('cross-site', 'same-site') and p.startswith('/api/') and not ping: return 'sec-fetch-site ' + site
            return None
        if site not in ('', 'same-origin', 'none'): return 'sec-fetch-site ' + site
        return None

    def _send(self, code, body, ctype='application/json', cache=False, cors=False):
        if isinstance(body, (dict, list)): body = json.dumps(body, default=float).encode()
        elif isinstance(body, str): body = body.encode()
        self.send_response(code)
        if cors: self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Content-Type', ctype); self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'max-age=3600' if cache else 'no-store')
        try:
            self.end_headers(); self.wfile.write(body)
        except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
            pass          # (4.25) la finestra ha smesso di aspettare la risposta (chiusa, o la domanda e' superata): niente da dire

    def do_GET(self):
        u = urlparse(self.path); p = u.path
        if p.startswith('/api/'):
            try:
                nq_ = parse_qs(u.query).get('name')
                if nq_: core.extras_wait(nq_[0])
            except Exception: pass
        else:
            # (4.95) anche le immagini chiamate per nome nel percorso (/view/CS_0720, /rthumb/...): il confronto prima/dopo
            # mostrava l'originale ancora nel verso vecchio se arrivava mentre la sua copia girata era in coda
            try:
                sg_ = p.split('/')
                if len(sg_) >= 3 and sg_[2]: core.extras_wait(os.path.basename(unquote(sg_[2])))
            except Exception: pass
        try:
            if p in ('/', '/index.html'):
                import lingua
                pagina = open(os.path.join(HERE, 'ui.html'), 'rb').read()      # (5.32) con la lingua scelta con la bandierina, se SCN la sa
                return self._send(200, pagina.replace(b'<html lang="en">', f'<html lang="en" data-lingua="{lingua.scelta()}">'.encode(), 1), 'text/html; charset=utf-8')
            if p == '/events':
                return self.events()
            if p == '/api/temi':
                return self._send(200, {'temi': list_themes()})
            if p.startswith('/temi/') and p.endswith('.css'):
                # (3.80) l'aspetto sta in file a parte: temi/<nome>.css, pochi valori da cambiare (vedi temi/classico.css)
                name = p[6:-4]
                f = os.path.join(HERE, 'temi', name + '.css')
                if not re.fullmatch(r'[a-z0-9_-]{1,40}', name) or not os.path.isfile(f): return self._send(404, b'', 'text/css')
                return self._send(200, open(f, 'rb').read(), 'text/css; charset=utf-8')
            if p.startswith('/lingue/') and p.endswith('.json'):
                # (4.96) dizionari delle lingue dell'interfaccia: lingue/<codice>.json (chiave = la frase inglese)
                name = p[8:-5]
                f = os.path.join(HERE, 'lingue', name + '.json')
                if not re.fullmatch(r'[a-z]{2}', name) or not os.path.isfile(f): return self._send(404, b'', 'application/json')
                return self._send(200, open(f, 'rb').read(), 'application/json; charset=utf-8')
            if p == '/api/outdir':
                sc = core.out_scelta()
                nx, npf = LY.choose(sc, chosen=True) if sc else (core.OUT_STANDARD, core.PROF_STANDARD)   # (5.03) e con quali nomi
                return self._send(200, {'now': core.OUT, 'chosen': sc or '', 'next': nx, 'profile': core.PROFILO, 'next_profile': npf,
                                        'standard': core.OUT_STANDARD, 'failed': bool(core.OUT_SCELTA_AVVIO) and core.OUT == core.OUT_STANDARD})
            if p == '/api/state':
                return self._send(200, HUB.snapshot())
            if p == '/api/archivio':
                # (4.68) le foto pronte dell'archivio per la colonna OUTPUT: le ultime n (0 = tutte), piu' recenti prima,
                # senza quelle gia' nella sessione
                try: n_ = int(parse_qs(urlparse(self.path).query).get('n', ['10'])[0])
                except Exception: n_ = 10
                return self._send(200, archive_cards(n_))
            if p == '/api/ping':
                HUB.last_ping = time.time(); HUB.pinged = True
                return self._send(200, {'app': 'SCN', 'version': VERSION, 'code': CODE, 'busy': HUB.busy, 'ready': HUB.ready,
                                        'layout': LY.public_info()}, cors=True)                                    # (5.03)
            if p == '/preview.jpg':
                if HUB.preview is None: return self._send(404, b'', 'image/jpeg')
                return self._send(200, HUB.preview, 'image/jpeg', cache=False)
            if p == '/preview_raw.jpg':
                if HUB.preview_raw is None: return self._send(404, b'', 'image/jpeg')
                return self._send(200, HUB.preview_raw, 'image/jpeg', cache=False)
            if p == '/api/devices':
                try:
                    res = list_devices(twain='twain' in u.query)
                except Exception:                        # la finestra deve SEMPRE poter mostrare la sezione driver
                    log_line('elenco scanner: ' + traceback.format_exc()[-600:])
                    res = {'devices': [{'backend': 'cartella', 'id': None, 'name': 'FOLDER · any scanner and any program'}],
                           'twain_installed': False, 'current': HUB.state.get('scanner'), 'error': True}
                return self._send(200, res)
            if p == '/api/cartella':                         # (5.32) FOLDER: menu e impostazioni
                import copie
                return self._send(200, copie.info())
            if p == '/api/modelli':                          # (5.32) finestra SETTINGS
                import modelli
                return self._send(200, modelli.elenco())
            if p == '/api/deep':
                return self._send(200, dict(deep.status(), backfill=core.BACKFILL))
            if p == '/api/sane':
                return self._send(200, sane_info(fresh='fresh' in u.query))
            if p == '/api/candidates':
                name = os.path.basename(parse_qs(u.query).get('name', [''])[0])
                if not os.path.exists(os.path.join(DIR_PRONTE, name + '.png')): return self._send(404, {'error': 'file not found'})
                return self._send(200, {'back': name, 'candidates': candidates(name)})
            if p.startswith('/view/'):
                q = parse_qs(u.query); name = os.path.basename(unquote(p[6:]))
                w = max(400, min(3000, int(_num(q.get('w', ['1600'])[0], 1600))))
                data = view_jpeg(name, q.get('src', ['orig'])[0], w)
                if data is None: return self._send(404, b'', 'image/jpeg')
                return self._send(200, data, 'image/jpeg', cache=False)
            if p == '/api/rest':
                name = os.path.basename(parse_qs(u.query).get('name', [''])[0])
                # (5.03) orig_dir / rest_dir restano i token di sempre (la pagina li confronta: ui.html 'originali'); i nomi
                # veri del profilo, da mostrare, in orig_path / rest_path
                jp = os.path.join(core.DIR_ORIG, name + '.json'); where = ('originali', 'pronte'); keys = ('unrestored', 'cut')
                if not os.path.exists(jp): jp = os.path.join(core.DIR_REST, name + '.json'); where = ('pronte', 'restaurate'); keys = ('cut', 'restored_old')
                if os.path.exists(jp):
                    with open(jp, encoding='utf-8') as fh: d = json.load(fh)
                elif os.path.exists(core.rest_files(name)[1]):       # (5.32) anche le foto senza restauro e la pellicola
                    d = {'info': {}, 'punti': [], 'summary': 'not restored yet', 'senza': True}; where = ('originali', 'pronte'); keys = ('unrestored', 'cut')
                else: return self._send(404, {'error': 'no restored copy'})
                if film_paths(name): d['film'] = True; keys = ('unrestored', 'cut_film')
                d['orig_dir'], d['rest_dir'] = where
                d['orig_path'], d['rest_path'] = (LY.display_path(k) for k in keys)
                return self._send(200, d)
            if p == '/api/prova_scontorno':
                # (3.64) rifa' lo scontorno di una scansione dalla sua grezza e lo salva in SCANSIONI\\prove_scontorno:
                # serve a provare il motore nuovo sulle foto gia' fatte. L'archivio non si tocca.
                q = parse_qs(u.query); name = os.path.basename(q.get('name', [''])[0])
                if HUB.busy: return self._send(200, {'ok': False, 'error': 'the scanner is busy: try again in a moment'})
                return self._send(200, dict(core.recut_test(name, _num(q.get('dpi', ['0'])[0], 0) or None), version=VERSION))
            if p.startswith('/rthumb/'):
                f = rest_thumb(os.path.basename(unquote(p[8:])))
                if f is None: return self._send(404, b'', 'image/png')
                return self._send(200, open(f, 'rb').read(), 'image/png', cache=False)
            if p.startswith('/volto/') and p.endswith('.jpg'):
                # (4.1) il ritaglio di una faccia trovata (SCANSIONI\\_volti\\facce)
                import volti
                fid = os.path.basename(unquote(p[7:-4]))
                f = volti.face_file(fid) if re.fullmatch(r'[0-9a-f]{12}', fid) else None
                if not f: return self._send(404, b'', 'image/jpeg')
                return self._send(200, open(f, 'rb').read(), 'image/jpeg', cache=True)
            if p.startswith('/thumb/'):
                ensure_thumb(os.path.basename(unquote(p[7:])))
                f = os.path.join(DIR_MINI, os.path.basename(unquote(p[7:])) + '.png')
                if not os.path.exists(f): return self._send(404, b'', 'image/png')
                return self._send(200, open(f, 'rb').read(), 'image/png', cache=True)
            return self._send(404, {'error': 'not found'})
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_POST(self):
        p = urlparse(self.path).path
        if p == '/api/drop':
            # (4.24) un file trascinato nella colonna OUTPUT: arriva cosi' com'e' (corpo binario, nome nella query)
            try:
                n = int(self.headers.get('Content-Length') or 0)
                if n <= 0 or n > 3 * 1024 ** 3: return self._send(200, {'ok': False, 'error': 'empty or too big'})
                nm_ = unquote(parse_qs(urlparse(self.path).query).get('name', ['file'])[0])
                buf = bytearray()
                while len(buf) < n:
                    chunk = self.rfile.read(min(8 << 20, n - len(buf)))
                    if not chunk: break
                    buf.extend(chunk)
                files = core.save_drop(nm_, bytes(buf))
                DROPS.extend(files)
                log_line(f'trascinato {nm_}: {len(files)} da lavorare')
                return self._send(200, {'ok': True, 'files': len(files)})
            except Exception as e:
                log_line('trascinato: ' + traceback.format_exc()[-400:])
                return self._send(200, {'ok': False, 'error': str(e)[:200]})
        try:                                            # (4.17) una richiesta storta non chiude piu' la connessione senza risposta
            n = int(self.headers.get('Content-Length') or 0)
            data = json.loads(self.rfile.read(n) or b'{}') if n else {}
            if not isinstance(data, dict): data = {}
        except (ValueError, UnicodeDecodeError):
            return self._send(400, {'error': 'bad request'})
        h = HUB
        if p != '/api/rotate':                          # (4.86) le copie girate in coda di queste foto prima di toccarle
            try:
                nn_ = [data.get(k_) for k_ in ('name', 'back', 'front') if isinstance(data.get(k_), str)]
                if isinstance(data.get('names'), list): nn_ += [x for x in data['names'] if isinstance(x, str)]
                if nn_: core.extras_wait(*nn_)
            except Exception: pass
        try:
            if p == '/api/auto': h.cmd_auto()
            elif p == '/api/preview': h.cmd_preview(auto=False)
            elif p == '/api/scan': h.cmd_scan()
            elif p == '/api/rescan': h.cmd_rescan()
            elif p == '/api/stop': h.cmd_stop()
            elif p == '/api/lingua':                         # (5.32) la bandierina in alto
                import lingua; lingua.scegli(data.get('lingua'))
            elif p == '/api/settings':
                if 'aggiorna_auto' in data:                       # (5.32) la versione nuova si installa da sola
                    h.state['aggiorna_auto'] = data['aggiorna_auto'] in (True, 'on'); h.state.pop('agg_salta', None)
                    if h.state['aggiorna_auto'] and AGG['fase'] in ('', 'errore'): threading.Thread(target=check_update, daemon=True).start()
                if 'aggiorna' in data: h.state['aggiorna'] = data['aggiorna'] in (True, 'on')     # (5.29) controllo delle versioni nuove
                before = (h.state.get('tipo'), h.state.get('formato_35'), h.state.get('formato_120')); prof0 = h.state.get('profilo')
                sup0 = h.state.get('supporto')
                for k in ('dpi', 'uscita', 'lato', 'volti', 'controlla', 'supporto', 'tipo', 'dpi_film', 'luce', 'contrasto', 'spazio', 'formato') + tuple(FILM_OPTS):
                    if k in data: h.state[k] = data[k]
                import film as _film
                h.state['profilo'] = 'generica'                  # preset pellicola tolti: conversione misurata sul rullino
                if 'profilo' in data and _film.PROFILES[h.state['profilo']].get('tipo'):
                    h.state['tipo'] = _film.PROFILES[h.state['profilo']]['tipo']      # il profilo dice anche che pellicola e'
                h.state['bit16'] = bool(h.state.get('bit16', True)); h.state['blocco'] = bool(h.state.get('blocco'))
                h.state['ir'] = bool(h.state.get('ir'))
                h.state['passate'] = 2 if _num(h.state.get('passate'), 1) >= 2 else 1           # 1 o 2 (il 4 e' stato tolto)
                if h.state.get('formato_35') not in FMT35 and not _film.custom_mm(h.state.get('formato_35')): h.state['formato_35'] = 'auto'
                if h.state.get('formato_120') not in FMT120 and not _film.custom_mm(h.state.get('formato_120')): h.state['formato_120'] = 'auto'   # (5.24) anche 'custom:NN'
                h.state['temp'] = round(max(-1.0, min(1.0, _num(h.state.get('temp'), 0))), 2)
                h.state['tinta'] = round(max(-1.0, min(1.0, _num(h.state.get('tinta'), 0))), 2)
                h.state['nitid'] = round(max(0.0, min(2.0, _num(h.state.get('nitid'), 0))), 2)
                h.state['bordo'] = _num(h.state.get('bordo'), 0) if _num(h.state.get('bordo'), 0) in (0.0, 1.0, 3.0) else 0.0
                h.state['specchia'] = bool(h.state.get('specchia')); h.state['autoimg'] = bool(h.state.get('autoimg'))
                h.state['lineare'] = bool(h.state.get('lineare'))       # (4.62) anche il negativo lineare a 16 bit
                h.state['ruota'] = 0                                   # rotazione in blocco tolta
                h.state['dpi'] = max(50, min(h.print_max(), int(_num(h.state.get('dpi'), 300))))
                if h.state.get('formato') not in core.EXPORT_FORMATS or (h.state.get('formato') == 'jxl' and not JXL_OK): h.state['formato'] = 'png'
                if h.state.get('formato') != core.EXPORT.get('formato'):
                    core.EXPORT['formato'] = h.state['formato']
                    threading.Thread(target=core.rebuild_catalog, daemon=True).start()      # copie nel formato scelto
                h.state['dpi_film'] = max(300, min(h.film_max(), int(_num(h.state.get('dpi_film'), 3200))))
                h.state['luce'] = round(max(-2.0, min(2.0, _num(h.state.get('luce'), 0.0))), 2)
                h.state['contrasto'] = round(max(0.5, min(2.0, _num(h.state.get('contrasto'), 1.0))), 2)
                if h.state.get('supporto') not in ('auto', 'stampe', 'pellicola'): h.state['supporto'] = 'auto'
                if h.state.get('lato') not in ('fronte', 'retro'): h.state['lato'] = 'fronte'
                if h.state.get('uscita') not in ('colore', 'bn'): h.state['uscita'] = 'colore'
                h.state['volti'] = True; h.state['controlla'] = False   # SCAN ALL fa tutto, PREVIEW ONLY serve a controllare
                if h.state.get('tipo') not in ('auto', 'colore', 'bn', 'diapo'): h.state['tipo'] = 'auto'
                if h.state.get('spazio') not in ('srgb', 'adobe'): h.state['spazio'] = 'srgb'
                for k_, q_ in (('pr48', 'bit16'), ('polvere', 'polvere'), ('restauro', 'restauro'), ('svg', 'svg')):
                    if k_ in data:
                        h.state[k_] = data[k_] in (True, 'true', 'on', 1); core.QUALITY[q_] = h.state[k_]
                if 'formato' in data and h.state.get('formato') not in ('png', 'tiff'):
                    h.set_status('JPEG / JPEG XL: CUT is off. Each photo is saved as the box on the glass, nothing cut out '
                                 '(a JPEG has no transparency). Choose PNG or TIFF to cut.', 'warn')
                if 'taglio' in data and h.state.get('formato') not in ('png', 'tiff'):
                    data.pop('taglio')                       # (4.54) con JPEG lo scontorno non si accende
                if 'taglio' in data:
                    tg = data['taglio'] if data['taglio'] in ('on', 'instant', 'off', 'pezzi') else 'on'
                    era = core.QUALITY.get('taglio'); h.state['taglio'] = tg; core.QUALITY['taglio'] = tg
                    if (era == 'instant') != (tg == 'instant'): h.cmd_instant()                # (5.32)
                    h.set_status({'on': 'Cut ON: SCN straightens each photo and cuts it along its real edge.',
                                  'instant': 'INSTANT: SCN looks for Polaroid, Instax and peel-apart photos and keeps the whole white frame. '
                                             'Other photos on the glass are cut as usual.',
                                  'off': 'Cut OFF: each photo is saved as the box you see on the glass, nothing cut away, nothing straightened.',
                                  'pezzi': 'TORN PIECES: every piece of paper in the box is cut along its torn edge and kept where it lies, '
                                           'all in one file with a transparent background. Lay the pieces close together, not touching if you can. '
                                           'Back to ON when you are done (SCN goes back to ON at the next start).'}[tg], 'ok')
                if 'prpass' in data:
                    try: pv = int(data['prpass'])
                    except Exception: pv = 1
                    h.state['prpass'] = pv if pv in (1, 2, 4) else 1; core.QUALITY['passate'] = h.state['prpass']
                if any(k_ in data for k_ in ('pr48', 'prpass', 'polvere', 'restauro')):
                    q = core.QUALITY
                    h.set_status(' · '.join(x for x in (
                        (f'16-BIT GREY: TIFF master in {LY.display_path("master16")}' if q['bit16'] else '8-bit grey') if h.state['uscita'] == 'bn' else
                        f'48-BIT COLOUR: TIFF master in {LY.display_path("master16")}' if q['bit16'] else '24-bit colour',   # (5.03)
                        f'{q["passate"]} passes per photo' if q['passate'] > 1 else '',
                        'dust removal' if q['polvere'] else '', 'faded colours restored' if q['restauro'] else '') if x)
                        + (f'. Cleaned photos go in {LY.display_path("cut")}, the untouched originals in {LY.display_path("unrestored")}.' if (q['polvere'] or q['restauro']) else '.'))   # (5.03)
                if 'svg' in data:                                  # (5.03) contorno vettoriale accanto alla foto: a scelta
                    h.set_status('OUTLINE SVG ON: next to each cut photo SCN also saves its outline as a vector file.' if h.state['svg'] else
                                 'OUTLINE SVG OFF: no outline file is saved. The ones already saved stay where they are.')
                if 'film_lega' in data: h.state['film_lega'] = data['film_lega'] in (True, 'on', 'true', 1)   # (5.32) i comandi della pellicola seguono i ritocchi applicati nel pannello (di TheTartalex)
                if 'ai_auto' in data:
                    on = data['ai_auto'] in (True, 'on', 'true', 1)
                    h.state['ai_auto'] = on; core.AI_AUTO['on'] = on
                    h.set_status('Automatic reading ON: new scans are read in the background by the chosen reader, '
                                 'when the scanner is free.' if on else
                                 'Automatic reading OFF: scans go at full speed. Press READ on a photo to do just that one.')
                if 'deep' in data:
                    lv = deep.ALIASES.get(data['deep'], data['deep'])
                    lv = lv if lv in deep.LEVELS else 'off'
                    if lv != h.state.get('deep', 'off'):
                        h.state['deep'] = lv; core._DEEP_FAIL.clear(); deep.enable(lv, log_line)   # nuovo modello: si riprova tutto
                        if lv != 'off':
                            nm = {'ita': 'ITA-OCR (1.2 GB)', 'auto': 'ITA-OCR (1.2 GB; olmOCR 6 GB only when a back is in another language)',
                                  'olm': 'olmOCR 2 (6 GB)', 'max': 'the AI model Qwen3.5 9B (6.5 GB)',
                                  'deu': 'German HW (1.5 GB)', 'pad': 'PaddleOCR-VL (2 GB)'}.get(lv, 'the model')
                            # (4.12) gia' sul disco: niente "installing" (prima lo diceva sempre, anche a modello installato)
                            try:
                                have = deep._model_cached(deep.MODELS[lv][0]); deep._INST[0] = 0.0
                            except Exception:
                                have = False
                            if have:
                                h.set_status(f'{deep.MODELS[lv][1] if lv != "auto" else "By language"} chosen: already installed. '
                                             'It loads only while it reads, then frees the graphics card.', 'ok')
                            else:
                                h.set_status(f'Installing {nm}: the progress is in READING and next to the SCANNER button. '
                                             'The app keeps working; backs are read in the background.', 'warn')
                        else:
                            h.set_status('Reading OFF: only the quick OCR of stamps and printed text runs on the backs.', 'ok')
                h.sync_film()
                if h.state['supporto'] == 'stampe': h.film_live = False
                elif before != (h.state.get('tipo'), h.state.get('formato_35'), h.state.get('formato_120')) and not (
                        before[1:] == (h.state.get('formato_35'), h.state.get('formato_120'))
                        and h.state.get('tipo') == getattr(h, 'film_kind', None)):
                    h.cmd_film_reanalyze()                   # formato o tipo cambiati: rifaccio i riquadri sull'anteprima
                elif prof0 != h.state.get('profilo') or before[0] != h.state.get('tipo'):
                    h.cmd_film_reanalyze('film_restyle')     # solo il profilo: cambia l'anteprima, i riquadri restano
                if sup0 != 'pellicola' and h.state['supporto'] == 'pellicola':
                    h.set_status('FILM: remove the white sheet from the lid, insert the film holder and press PREVIEW ONLY '
                                 '(or SCAN ALL to do everything automatically).')
                elif sup0 == 'pellicola' and h.state['supporto'] != 'pellicola':    # (4.99) il messaggio FILM non resta tornando alle stampe
                    h.set_status('Ready.')
                save_state(h.state); h.push('settings', settings=h.settings())
            elif p == '/api/film_redetect':
                h.cmd_film_reanalyze()
            elif p == '/api/pick':
                return self._send(200, h.cmd_pick(data.get('x', 0), data.get('y', 0)))
            elif p == '/api/boxes':
                if h.busy: return self._send(409, {'error': 'busy'})
                nb = []
                def _same(o, b):        # (4.57) stesso riquadro di prima (non spostato): tiene il suo stato (gia' fatto)
                    (ox, oy), (ow, oh), oa = o['rect']
                    return (bool(o.get('on')) == bool(b['on']) and abs(ox - b['cx']) < 0.6 and abs(oy - b['cy']) < 0.6
                            and abs(ow - b['w']) < 0.6 and abs(oh - b['h']) < 0.6 and abs(oa - b['a']) < 0.2)
                for b in data.get('boxes', []):
                    st_ = 'todo' if b['on'] else 'off'
                    for o in h.boxes:
                        if _same(o, b) and o.get('state') in ('done', 'todo', 'off'): st_ = o['state']; break
                    nb.append({'rect': ((b['cx'], b['cy']), (b['w'], b['h']), b['a']), 'on': bool(b['on']), 'state': st_,
                               'fi': b.get('fi') if isinstance(b.get('fi'), int) else None, 'pv': b.get('pv')})
                h.boxes = nb; h.reviewed = True; h.push('boxes', boxes=h.boxes_json())
            elif p == '/api/log':
                # (4.9) il registro come pagina dentro SCN (prima si apriva registro.csv in Excel)
                return self._send(200, log_rows())
            elif p == '/api/bugreport':
                # (4.31) il tasto REPORT: commento + log -> mail al team di SCN, the SCN team (5.0) (in sottofondo: la finestra non aspetta)
                r = send_report(data.get('comment'), data.get('contact'), bool(data.get('crash')))
                return self._send(200, r)
            elif p == '/api/outdir':
                # (4.96) la cartella dell'archivio: scegli (finestra del sistema), scrivi un percorso, o torna standard
                act = data.get('action')
                if act == 'pick':
                    got = core.pick_folder_native(core.out_scelta() or os.path.dirname(core.OUT))
                    if got is None: return self._send(200, {'ok': False, 'nodialog': True})
                    if not got: return self._send(200, {'ok': False, 'cancel': True})
                    ok, msg, nxt = core.set_out_folder(got)
                elif act == 'set':
                    ok, msg, nxt = core.set_out_folder(data.get('path') or '')
                elif act == 'reset':
                    ok, msg, nxt = core.set_out_folder('')
                else:
                    return self._send(400, {'error': 'bad action'})
                h.set_status(msg, 'ok' if ok else 'warn')
                return self._send(200, {'ok': ok, 'msg': msg, 'next': nxt, 'now': core.OUT})
            elif p == '/api/cartella':
                # (5.32) FOLDER: apri, cartelle recenti, nomi / sottocartelle / formati / automazioni
                import copie
                act = data.get('action'); msg = ''
                if not isinstance(data.get('cfg') or {}, dict): return self._send(400, {'error': 'bad settings'})
                try:
                    if act == 'salva': copie.salva(data.get('cfg') or {}); copie.sveglia()
                    elif act == 'anteprima':
                        c = copie.controlla({k: v for k, v in (data.get('cfg') or {}).items() if k not in ('dest', 'sicurezza')})
                        return self._send(200, {'ok': True, 'esempi': copie.anteprima(c)})
                    elif act == 'fai': threading.Thread(target=copie.giro, args=(True,), daemon=True).start()
                    elif act == 'apri':
                        t = data.get('path') or copie.da_aprire()
                        if t not in copie.recenti(): return self._send(400, {'error': 'bad folder'})
                        if os.path.isdir(t): core.open_path(t)
                        else: msg = 'Folder not found: maybe its disk is not connected.'
                    elif act == 'usa': copie.salva({'dest': data.get('path') or '', 'attivo': True}); copie.sveglia()
                    elif act == 'pick':
                        k = data.get('cosa') if data.get('cosa') in ('dest', 'sicurezza') else 'dest'; c = copie.leggi()
                        got = core.pick_folder_native(c[k] or copie.dest(c), 'SCN: choose the folder')
                        if got is None: return self._send(200, {'ok': False, 'nodialog': True})
                        if not got: return self._send(200, {'ok': False, 'cancel': True})
                        copie.salva({k: got}); copie.sveglia()
                    else: return self._send(400, {'error': 'bad action'})
                except ValueError as e: return self._send(200, dict(copie.info(), ok=False, msg=str(e)))
                return self._send(200, dict(copie.info(), ok=not msg, msg=msg))
            elif p == '/api/modelli':
                # (5.32) i modelli AI: scarica / controlla / ferma / elimina, e la cartella
                import modelli
                act = data.get('action'); ok, msg = True, ''
                if act == 'scarica': ok, msg = modelli.scarica(str(data.get('id')))
                elif act == 'elimina': ok, msg = modelli.elimina(str(data.get('id')))
                elif act == 'ferma': modelli.ferma()
                elif act == 'reset': ok, msg = modelli.scegli('')
                elif act == 'set': ok, msg = modelli.scegli(data.get('path') or '')
                elif act == 'pick':
                    got = core.pick_folder_native(modelli.scelta() or modelli.cartella(), 'SCN: choose the folder for the AI models')
                    if got is None: return self._send(200, {'ok': False, 'nodialog': True})
                    if not got: return self._send(200, {'ok': False, 'cancel': True})
                    ok, msg = modelli.scegli(got)
                else: return self._send(400, {'error': 'bad action'})
                return self._send(200, dict(modelli.elenco(), ok=ok, msg=msg))
            elif p == '/api/quit':
                # (4.33) la X della finestra: risponde subito e si spegne in sottofondo
                threading.Thread(target=quit_now, args=('finestra chiusa con la X',), daemon=True).start()
                return self._send(200, {'ok': True})
            elif p == '/api/bugreport_state':
                cp = crash_prev_once()                               # si chiede una volta sola
                try: q = len([n for n in os.listdir(REPORT_DIR) if n.endswith('.zip')])
                except OSError: q = 0
                return self._send(200, {'crash_prev': cp, 'queued': q, 'online': bool(_report_url())})
            elif p == '/api/report':
                f = make_report(); log_line('report creato: ' + os.path.basename(f))
                try: core.open_path(HERE)
                except Exception: pass
                return self._send(200, {'ok': True, 'file': os.path.basename(f)})
            elif p == '/api/rest_tile':                             # (5.32) zoom del pannello R: un pezzo della foto ai pixel veri
                nm = os.path.basename(data.get('name', ''))
                try: return self._send(200, core.rest_tile(nm, data.get('params') if isinstance(data.get('params'), dict) else {}, data))
                except Exception as e:
                    log_line(f'pannello R {nm}, zoom: ' + traceback.format_exc()[-400:]); return self._send(200, {'ok': False, 'error': str(e)[:200]})
            elif p in ('/api/rest_try', '/api/rest_apply'):
                # (4.69) pannello R: prova e salva il restauro scelto a mano (forza della polvere, puntini da lasciare o
                # da togliere, quanto restauro dei colori)
                nm = os.path.basename(data.get('name', '')); fp = film_paths(nm)
                try:
                    if p == '/api/rest_try':
                        w_ = max(600, min(3000, int(_num(data.get('w', 1600), 1600))))
                        if fp and not os.path.exists(core.rest_files(nm)[1][:-4] + '.tif'): h.worker._bg_wait()   # (5.32) il TIFF di un fotogramma si scrive dopo il JPG
                        return self._send(200, core.rest_try(nm, data.get('params') or {}, w_, data.get('esp') if isinstance(data.get('esp'), dict) else None))
                    if HUB.busy: return self._send(200, {'ok': False, 'error': 'scanner at work: try again in a moment'})
                    if fp: h.worker._bg_wait()                # (5.32) come per la rotazione: prima finiscono le scritture in coda
                    r_ = core.rest_apply(nm, data.get('params') or {})
                    import copie; copie.sveglia()
                    make_thumb(r_['path'], nm)
                    v_ = int(time.time() * 1000); card = next((x for x in HUB.results if x['name'] == nm), None)
                    if card is not None:
                        card.update(v=v_, rest=r_['summary']); HUB.push('results_reset', results=HUB.results[:60])
                    return self._send(200, dict(r_, v=v_))
                except Exception as e:
                    log_line(f'pannello R {nm}: ' + traceback.format_exc()[-400:])
                    return self._send(200, {'ok': False, 'error': str(e)})
            elif p == '/api/esperto_rete':                        # (5.32) il rumore con la rete SCUNet, su una foto, quando lo chiede chi usa SCN
                import esperto
                nm = os.path.basename(str(data.get('name') or '')); az = data.get('azione')
                if not re.fullmatch(r'[\w\-]{1,80}', nm): return self._send(400, {'error': 'bad name'})
                if az == 'ferma': esperto.rete_ferma(); return self._send(200, {'ok': True, 'stato': esperto.STATO})
                src = core.rest_files(nm)[1]
                if az == 'via' and os.path.exists(src):
                    if HUB.busy: return self._send(200, {'ok': False, 'error': 'scanner at work: try again in a moment'})
                    ok, m = esperto.rete_avvia(nm, lambda: (core.extras_wait(nm), core._rest_load(nm)['g'])[1], core.rest_rete(nm))
                    return self._send(200, {'ok': ok, 'error': m, 'stato': esperto.STATO})
                n = 0
                try:
                    with Image.open(src) as im: n = im.width * im.height
                except Exception: pass
                return self._send(200, {'ok': True, 'modello': bool(esperto.modello()), 'fatta': os.path.exists(core.rest_rete(nm)), 'stato': esperto.STATO, 'mpx': round(n / 1e6, 1)})
            elif p == '/api/update_get':                          # (5.32) UPDATE: scarica e controlla la versione nuova; poi la pagina chiama update_now
                import aggiorna
                if not agg_json()['puo'] or agg_json()['perche']: return self._send(200, {'ok': False, 'error': agg_json()['perche'] or 'not possible here'})
                if AGG['fase'] == 'pronto' and aggiorna.pronto(): _AGG_CHIESTA[0] = True; return self._send(200, {'ok': True, 'pronto': True})
                if not _AGG_REL[0]: return self._send(200, {'ok': False, 'error': 'no new version found'})
                _AGG_CHIESTA[0] = True; h.state.pop('agg_salta', None)
                threading.Thread(target=prepara_update, args=(*_AGG_REL[0], True), daemon=True).start()
                return self._send(200, {'ok': True})
            elif p == '/api/update_now':                          # (5.32) si chiude, si aggiorna e si riapre
                import aggiorna
                if h.busy: return self._send(200, {'ok': False, 'error': 'busy'})
                if not aggiorna.pronto(): return self._send(200, {'ok': False, 'error': 'not ready'})
                _RIAPRI[0] = True; self._send(200, {'ok': True})
                threading.Thread(target=quit_now, args=('aggiornamento',), daemon=True).start(); return
            elif p == '/api/condivisione':                        # (5.32) scanner condiviso: accendi, codice, abbina, togli
                import condivisione
                a_ = data.get('azione')
                try:
                    if a_ == 'attiva':
                        on = bool(data.get('on')); condivisione.modifica(lambda c: c.update(attivo=on))
                        COND.avvia() if on else COND.ferma()
                    elif a_ == 'codice':
                        if not COND.srv: return self._send(200, {'ok': False, 'error': COND.errore or 'turn on sharing first'})
                        COND.crea_codice()
                    elif a_ == 'togli': COND.togli(str(data.get('id')))
                    elif a_ == 'lanusb':                   # (5.32) lo scanner e' condiviso anche con LAN USB: di serie no
                        import vicini
                        if not hasattr(vicini, 'accendi'): return self._send(400, {'error': 'bad action'})
                        vicini.accendi(data.get('on') is True)
                    elif a_ == 'cerca':
                        io_ = condivisione.server_id()
                        return self._send(200, {'ok': True, 'trovati': [v for v in condivisione.cerca() if v['id'] != io_]})
                    elif a_ == 'abbina':
                        sid = condivisione.abbina(data.get('indirizzo'), data.get('codice'))
                        try: condivisione.Remoto(sid, ricorda=True).stato()       # il nome dello scanner, per l'elenco
                        except Exception as e: log_line(f'condivisione: {e}')
                        return self._send(200, {'ok': True, 'cond': COND.pubblico(), 'scanner': {'backend': 'remoto', 'id': sid, 'name': condivisione.nome_remoto(sid)}})
                    elif a_ == 'dimentica':
                        if h.busy: return self._send(200, {'ok': False, 'error': 'busy'})
                        condivisione.dimentica(str(data.get('id')))
                    elif a_ != 'stato': return self._send(400, {'error': 'bad action'})
                except condivisione.Rifiutato:
                    return self._send(200, {'ok': False, 'error': 'the other computer did not accept the code: it is wrong, already used or expired. Make a new one there.'})
                except (OSError, ValueError, RuntimeError) as e:
                    return self._send(200, {'ok': False, 'error': ('no SCN that shares a scanner answers there: check that sharing is on, and the firewall of that computer. ' if isinstance(e, OSError) else '') + str(e)})
                return self._send(200, {'ok': True, 'cond': COND.pubblico()})
            elif p == '/api/update':                              # (5.29) DOWNLOAD dall'avviso: lo zip nel browser
                u_ = UPDATE.get('page' if data.get('what') == 'page' else 'url', '')
                if u_.startswith('https://'): webbrowser.open(u_)
                return self._send(200, {'ok': bool(UPDATE)})
            elif p == '/api/open':
                what = data.get('what')
                nm = os.path.basename(data.get('name', '')); fp = film_paths(nm)
                import copie
                target = {'cartella': copie.da_aprire() if what == 'cartella' else '', 'registro': core.REGISTRO, 'arrivo': core.DIR_ARRIVO}.get(what) or \
                    (fp[1] if fp else os.path.join(DIR_PRONTE, nm + '.png'))
                rp = os.path.join(core.DIR_REST, nm + '.png')          # (3.59) c'e' la copia restaurata: si apre quella
                if not what and not fp and os.path.exists(rp): target = rp
                if os.path.exists(target): core.open_path(target)
            elif p == '/api/nome':                                       # (5.32) il nome scritto a mano sulla scheda
                nm = LY.front_of(os.path.basename(str(data.get('name') or '')))
                if not core.NOMINABILE.fullmatch(nm) or not (film_paths(nm) or os.path.exists(os.path.join(DIR_PRONTE, nm + '.png'))):
                    return self._send(404, {'error': 'no such photo'})
                d = core.nomi_set({nm: str(data.get('nome') or '')[:300]}); h.push('nomi', nomi=d)
                h.set_status(f'{nm} is now called “{d[nm]}”. The copy with this name is in {LY.display_path("named")}.' if d.get(nm) else f'{nm}: name removed.', 'ok')
                threading.Thread(target=core.rebuild_catalog, daemon=True).start()
                return self._send(200, {'ok': True, 'nome': d.get(nm, '')})
            elif p == '/api/rotate':
                name = os.path.basename(data['name']); k = int(data.get('k') or 0)
                if k not in (1, 2, 3): return self._send(400, {'error': 'invalid rotation'})
                try:   # ogni tua correzione e' un esempio in piu' per insegnare il verso giusto (per i prossimi aggiornamenti)
                    with open(os.path.join(core.HERE, 'modelli', 'verso_correzioni.jsonl'), 'a', encoding='utf-8') as fh:
                        fh.write(json.dumps({'t': time.time(), 'name': name, 'k': k}) + '\n')
                except Exception: pass
                fp = film_paths(name)
                if fp:                                       # pellicola: TIFF 16 bit e JPG insieme
                    h.worker._bg_wait()                       # (5.31) i TIFF si scrivono dietro le quinte dopo il JPG: prima finiscono
                    with core.FILE_LOCK:
                        core.film_extras(name, k)             # (5.32) prima il suo originale, se era stato ritoccato nel pannello R
                        core.film_rotate(fp[0], fp[1], k)     # (5.31) profilo colore e dpi restano, JPG rifatto dal TIFF, scrittura sicura
                    f = fp[1]
                else:
                    f = os.path.join(DIR_PRONTE, name + '.png')
                    t_rot = time.time(); im = None
                    with core.FILE_LOCK:                      # mai mentre la lettura del retro sta riscrivendo lo stesso file
                        try: im = core.png_rotate_fast(f, k)      # (4.86) 0,5 s invece di 3-4 s
                        except Exception:
                            im = None; core.log_line('rotazione veloce non riuscita, strada di sempre: ' + traceback.format_exc()[-300:])
                        if im is None:
                            with Image.open(f) as im0:
                                im0.load(); dpi = im0.info.get('dpi', (300, 300)); keep = _keep_text(im0); icc = im0.info.get('icc_profile')
                                im = im0.transpose({1: Image.ROTATE_90, 3: Image.ROTATE_270, 2: Image.ROTATE_180}[k])
                            tmp = f[:-4] + '.tmp.png'
                            im.save(tmp, dpi=dpi, pnginfo=keep, **({'icc_profile': icc} if icc else {})); os.replace(tmp, f)
                    core.rotate_extras_later(name, k)         # (4.86) master 16 bit e copie: dopo, in coda
                if fp: make_thumb(f, name)
                else:
                    try:                                       # (4.86) la miniatura che c'e' gira e basta (non si rilegge la foto)
                        mp_ = os.path.join(DIR_MINI, name + '.png')
                        if os.path.exists(mp_):
                            with Image.open(mp_) as t_:
                                t_.load(); t2 = t_.transpose({1: Image.ROTATE_90, 3: Image.ROTATE_270, 2: Image.ROTATE_180}[k])
                            t2.save(mp_)
                        else:
                            th = im.convert('RGBA'); th.thumbnail((420, 420)); th.save(mp_)
                    except Exception:
                        make_thumb(f, name)
                    core.log_line(f'girata {name} ({k * 90} gradi) in {time.time() - t_rot:.2f} s · copie in coda')
                if not fp and not LY.is_back(name):   # (5.03)
                    # la forma usata per abbinare i retri deve seguire il fronte girato (prima restava quella vecchia
                    # e il retro veniva abbinato/girato rispetto al verso sbagliato)
                    try:
                        mp = os.path.join(core.DIR_FORME, name + '.png')
                        if os.path.exists(mp):
                            m = __import__('upath').imread(mp, cv2.IMREAD_GRAYSCALE)
                            rk = {1: cv2.ROTATE_90_COUNTERCLOCKWISE, 3: cv2.ROTATE_90_CLOCKWISE, 2: cv2.ROTATE_180}[k]
                            __import__('upath').imwrite(mp, cv2.rotate(m, rk))
                        for e in h.state.get('last_front', []):
                            if e.get('name') == name:
                                if e.get('k') is not None: e['k'] = (int(e['k']) - k) % 4
                                if k % 2: e['w_mm'], e['h_mm'] = e.get('h_mm'), e.get('w_mm')
                        save_state(h.state)
                    except Exception:
                        core.log_line('forma del fronte non girata: ' + traceback.format_exc()[-300:])
                if not LY.is_back(name):   # (5.03)
                    def _learn(path=f):
                        try:
                            a = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_UNCHANGED)
                            if a is None: return
                            al = a[..., 3] if a.ndim == 3 and a.shape[2] == 4 else None
                            core.engine.learn_orientation(a[..., :3] if a.ndim == 3 else a, al, core.log_line)
                        except Exception:
                            core.log_line('verso, esempio non salvato: ' + traceback.format_exc()[-300:])
                    threading.Thread(target=_learn, daemon=True).start()
                for r in h.results:
                    if r['name'] == name: r['v'] = int(time.time() * 1000)
                h.push('result_update', name=name, v=int(time.time() * 1000))
            elif p == '/api/assign':
                back = os.path.basename(data['back']); front = os.path.basename(data['front']) if data.get('front') else None
                if not os.path.exists(os.path.join(DIR_PRONTE, back + '.png')):
                    h.push('results_reset', results=h.results[:60])
                    return self._send(404, {'error': 'this back was already moved or renamed'})
                new = assign_back(back, front, int(data.get('k', 0)))
                threading.Thread(target=core.rebuild_catalog, daemon=True).start()
                h.set_status(f'Back filed: {new}.png' if front else f'Back set aside as {new}.png')
                return self._send(200, {'ok': True, 'name': new})
            elif p == '/api/notback':
                back = os.path.basename(str(data.get('back') or ''))
                if not back or not os.path.exists(os.path.join(DIR_PRONTE, back + '.png')):
                    return self._send(404, {'error': 'this back was already moved or renamed'})
                new = back_to_front(back)
                h.set_status(f'{back} is not a back: it is now {new}.png, a photo on its own')
                return self._send(200, {'ok': True, 'name': new})
            elif p == '/api/scanner':
                if h.busy: return self._send(409, {'error': 'busy'})
                be = data.get('backend', 'wia')
                if be not in ('wia', 'twain', 'twain64', 'cartella', 'escl', 'sane', 'wsd', 'ipp', 'esclusb', 'ica', 'remoto'): return self._send(400, {'error': 'invalid scanner type'})
                sc = {'backend': be, 'id': data.get('id') or None, 'name': data.get('name') or ''}
                if be == 'remoto':                            # (5.32) solo uno scanner gia' abbinato
                    import condivisione
                    if sc['id'] not in condivisione.leggi()['server']: return self._send(400, {'error': 'Pair that scanner first: SCANNER, shared scanner.'})
                if be == 'escl':                              # indirizzo scritto a mano: controllo che risponda
                    import escl
                    try:
                        base = escl.normalize(sc['id'])
                        try:
                            caps = escl.capabilities(base, timeout=8)
                        except Exception:
                            # (4.63) non risponde li': stesse porte e strade delle multifunzione (Kyocera 9095/9096, 8080...)
                            b2 = escl.find_on_host(escl.host_of(base))
                            if not b2: raise
                            base = b2; caps = escl.capabilities(base, timeout=8)
                        sc['id'] = base; sc['name'] = sc['name'] or caps['make_model'] + ' · network'
                    except Exception as e:
                        return self._send(400, {'error': f'no AirScan / eSCL scanner answers at {sc["id"]} ({e}). On office printers it is '
                                                         f'often switched off: turn on AirPrint / eSCL in the printer web settings.'})
                h.state['scanner'] = sc; h.state['setup_done'] = True; core.CFG.clear(); core.CFG.update(sc); h.sync_film()
                if be != 'cartella': h.state.pop('scanner_info', None)
                save_state(h.state)
                h.preview = None; h.boxes = []; h.source = None
                h.push('device', device=h.device_json()); h.push('boxes', boxes=[])
                if core_health: threading.Thread(target=lambda: core_health.check(force=True), daemon=True).start()
                msg = {'wia': f'Scanner: {sc["name"] or "WIA"}. Press SCAN ALL: glass size and resolutions are read from the scanner.',
                       'twain': f'TWAIN scanner: {sc["name"]}. Press SCAN ALL.',
                       'twain64': f'TWAIN 64-bit scanner: {sc["name"]}. Press SCAN ALL.',
                       'wsd': f'Network scanner (WSD): {sc["name"]}. Press SCAN ALL.',
                       'ipp': f'Network scanner (IPP Scan): {sc["name"]}. Press SCAN ALL.',
                       'esclusb': f'USB scanner (eSCL): {sc["name"]}. Press SCAN ALL.',
                       'ica': f'Scanner: {sc["name"]}. Press SCAN ALL.',
                       'remoto': f'Shared scanner: {sc["name"]}. Put the photos on that scanner and press SCAN ALL.',
                       'escl': f'Network scanner (AirScan / eSCL, no driver): {sc["name"]}. Press SCAN ALL.',
                       'sane': f'Universal driver (SANE): {sc["name"]}. Press SCAN ALL (prints) or choose FILM for the film unit.',
                       'cartella': f'Folder mode: scan the whole glass with ANY program and save it in {LY.display_path("inbox")}. '   # (5.03)
                                   'It is cropped automatically as soon as it arrives.'}[be]
                h.set_status(msg)
                if be == 'cartella':
                    try: core.open_path(core.DIR_ARRIVO)
                    except Exception: pass
            elif p == '/api/sane_prepare':
                # scanner USB senza driver (o col driver del produttore): gli si assegna WinUSB di Windows a mano,
                # in Gestione dispositivi. Niente certificati ne' driver di terze parti: si annulla da li'.
                import sane
                nm = data.get('model') or data.get('name') or 'the scanner'
                if os.name != 'nt':                     # (4.17) su Mac e Linux SANE usa lo scanner cosi' com'e'
                    return self._send(200, {'ok': False, 'steps': 'On this system nothing to prepare: SANE drives the scanner as it is. '
                                            'If it is not listed, check it is on and connected, then press CHECK.'})
                if not sane.available():
                    threading.Thread(target=lambda: sane.ensure(log_line), daemon=True).start()
                sane.open_device_manager()
                warn = (' NOTE: it currently uses the maker\'s driver: after this, the maker\'s program will not see it until you undo.'
                        if data.get('state') == 'driver_originale' else '')
                h.set_status('Universal driver for ' + nm + ': ' + sane.WINUSB_STEPS.format(name=data.get('name') or nm) + warn, 'warn')
                return self._send(200, {'ok': True, 'steps': sane.WINUSB_STEPS.format(name=data.get('name') or nm) + warn})
            elif p == '/api/setup_done':
                h.state['setup_done'] = True; save_state(h.state)
            elif p == '/api/calibrate':
                if h.busy: return self._send(409, {'error': 'busy'})
                ref = data.get('ref') or ''
                if len(ref) < 50: return self._send(400, {'error': 'reference file missing'})
                h.cmd_calibrate(ref, os.path.basename(data.get('name') or ''))
            elif p == '/api/calibration_reset':
                colour.remove_calibration(data.get('medium') or 'stampe')
                h.push('device', device=h.device_json()); h.set_status('Calibration removed: back to the scanner\'s own colours.')
            elif p == '/api/twain':
                def inst():
                    h.set_status('Installing TWAIN support (internet needed, once only)…', 'warn')
                    import scanners
                    ok = scanners.ensure_twain()
                    h.set_status('TWAIN support ready: open the SCANNER list again.' if ok else
                                 'Could not install TWAIN support (check your connection).', 'ok' if ok else 'warn')
                    h.push('twain_ready', ok=ok)
                threading.Thread(target=inst, daemon=True).start()
            elif p == '/api/always':
                if h.busy: return self._send(409, {'error': 'busy'})
                threading.Thread(target=always_on, daemon=True).start()
            elif p == '/api/usb':
                ok = core.usb_no_suspend()
                h.set_status('USB sleep disabled: Windows will no longer power down the scanner port.' if ok else
                             'Could not change the USB power settings.', 'ok' if ok else 'warn')
            elif p == '/api/reanalyse':
                # tasto AI su una scheda: il modello locale rifa' l'analisi di QUELLA foto (un altro tentativo)
                name = os.path.basename(str(data.get('name') or ''))
                if not deep.ready():
                    h.set_status('The reader is off or still installing: choose ITA-OCR (or 9B) in SCANNER to read a photo again.', 'warn')
                    return self._send(200, {'ok': False})
                if name in _REAN_RUN: return self._send(200, {'ok': True, 'running': True})
                threading.Thread(target=reanalyse_one, args=(name,), daemon=True).start()
            elif p == '/api/reread':
                # rilettura dell'archivio col modello di adesso: parte (e si ferma) solo quando lo chiede l'utente
                on = bool(data.get('on'))
                core.BACKFILL['rileggi'] = on; h.state['rileggi'] = on; save_state(h.state)
                log_line('rilettura dell\'archivio: ' + (f"chiesta ({core.BACKFILL['vecchie']} foto lette da un modello o da domande piu' vecchie)" if on else 'fermata'))
                h.push('deep', deep=deep.status(), backfill=dict(core.BACKFILL))
                if on and deep.ready() and not core.BACKFILL['running']:
                    threading.Thread(target=lambda: core.ocr_backfill(lambda: HUB.busy, on_front=front_done), daemon=True).start()
                h.set_status(('Re-reading the archive with the current model, in the background. Press STOP in ARCHIVE to pause it.' if on else
                              'Archive re-reading stopped. New scans are still analysed.'), 'ok')
            elif p == '/api/cutlab':
                # (4.24) LABORATORIO DI SCONTORNO: open / preview non toccano niente; apply salva le regolazioni della foto
                # e la rifa' come RECUT (il file di prima va in scontorno_prima)
                act = data.get('action'); nm_ = os.path.basename(str(data.get('name') or ''))
                try:
                    if act == 'open': return self._send(200, core.cutlab_open(nm_))
                    if act == 'preview':
                        return self._send(200, core.cutlab_preview(nm_, data.get('tune'), data.get('mode') if data.get('mode') in ('fast', 'draft') else 'full',
                                                                   int(data.get('seq') or 0), data.get('result', True) is not False))
                    if act == 'side':       # (4.88) strumento LATO: le rette candidate
                        return self._send(200, core.cutlab_side(nm_, data.get('tune'), str(data.get('side') or '')))
                    if act == 'level':      # (4.96) strumento LIVELLA: di quanto girare perche' la linea sia dritta
                        return self._send(200, core.cutlab_level(nm_, data.get('tune'), data.get('a') or [0, 0], data.get('b') or [0, 0]))
                    if act == 'tile':
                        return self._send(200, core.cutlab_tile(nm_, data.get('x', 0), data.get('y', 0), data.get('w', 1), data.get('h', 1), data.get('max', 1600)))
                    if act == 'close':
                        core.cutlab_close(nm_ or None, data.get('sid')); LAB_DIRTY.update(name=None, asking=False)
                        if data.get('win'): LAB_DIRTY['winclose'] = True
                        return self._send(200, {'ok': True})
                    if act == 'dirty':      # (4.52) la finestra sa se nel laboratorio ci sono modifiche non salvate
                        LAB_DIRTY.update(name=(nm_ or None) if data.get('dirty') else None, asking=bool(data.get('asking')))
                        if data.get('win'): LAB_DIRTY['winclose'] = True
                        return self._send(200, {'ok': True})
                    if act == 'dirty?':
                        return self._send(200, {'ok': True, 'dirty': bool(LAB_DIRTY.get('name')), 'asking': bool(LAB_DIRTY.get('asking')),
                                                'winclose': bool(LAB_DIRTY.get('winclose'))})
                    if act == 'apply':
                        # (4.52) SALVA SEMPRE: se SCN e' occupato (scansione, altro recut) la modifica va in coda e si fa appena
                        # si libera, invece di andare persa; la finestra riceve 'lab_apply' (in coda / in corso / salvata / errore)
                        tune_ = data.get('tune') if isinstance(data.get('tune'), dict) else None
                        core.tagli_set(nm_, tune_)
                        tp_ = (tune_ or {}).get('tipo'); tp_ = tp_ if tp_ in core.engine.TIPI_FORZABILI else 'auto'
                        st_ = lab_apply_enqueue(nm_, tp_)
                        LAB_DIRTY.update(name=None, asking=False)
                        if data.get('win'): LAB_DIRTY['winclose'] = True
                        return self._send(200, {'ok': True, 'stato': st_})
                    if act == 'status':
                        return self._send(200, {'ok': True, 'stati': dict(LAB_STATE)})
                except Exception as e:
                    log_line('laboratorio: ' + traceback.format_exc()[-600:])
                    return self._send(200, {'ok': False, 'error': str(e)[:200]})
                return self._send(200, {'ok': False, 'error': 'unknown action'})
            elif p == '/api/recut':
                names = [os.path.basename(str(x)) for x in (data.get('names') or [])] or core.expand_names(data.get('range', ''))
                if h.busy: return self._send(200, {'ok': False, 'error': 'busy'})
                if not names:
                    h.set_status('Recut: write which scans (for example CS_0001-CS_0010) or use the ✂ on a card.', 'warn')
                    return self._send(200, {'ok': False, 'error': 'no names'})
                tp_ = data.get('tipo'); tp_ = tp_ if tp_ in ('auto',) + tuple(core.engine.TIPI_FORZABILI) else None
                threading.Thread(target=recut_job, args=(names, bool(data.get('backs', True)), tp_), daemon=True).start()
            elif p == '/api/feeder':
                # (3.78) documenti dall'alimentatore (ADF), anche fronte/retro · (3.82) anche dal vetro, pagine pulite, PDF cercabile
                if h.busy: return self._send(200, {'ok': False, 'error': 'busy'})
                src_ = 'glass' if data.get('source') == 'glass' else 'feeder'
                be_ = (h.state.get('scanner') or {}).get('backend', 'wia')
                if src_ == 'feeder' and be_ not in FEEDER_BE + ('remoto',):   # (5.31) anche eSCL di rete
                    h.set_status("The document feeder works with the WIA or the 64-bit TWAIN driver: choose one in SCANNER, or scan the pages FROM THE GLASS.", 'warn')
                    return self._send(200, {'ok': False, 'error': 'not wia'})
                if src_ == 'glass' and be_ == 'cartella':
                    h.set_status("Documents from the glass need a scanner: with FOLDER, scan the pages with your program and export them with PDF.", 'warn')
                    return self._send(200, {'ok': False, 'error': 'folder'})
                dpi_ = int(data.get('dpi') or 300); dpi_ = dpi_ if dpi_ in (150, 200, 300, 400, 600) else 300
                mode_ = data.get('mode') if data.get('mode') in ('color', 'gray', 'bw') else ('color' if data.get('color', True) else 'gray')
                o_ = data.get('opts') if isinstance(data.get('opts'), dict) else {}
                opts_ = {k_: bool(o_[k_]) for k_ in core.DOC_OPTS if k_ in o_}
                h.set_busy(True)
                h.worker.jobs.put(('feeder', dict(dpi=dpi_, color=mode_ == 'color', duplex=bool(data.get('duplex')), max_pages=int(data.get('max') or 0),
                                                  source=src_, mode=mode_, opts=opts_)))
            elif p == '/api/doc':
                # (3.82) il documento aperto: quante pagine, fai il PDF, togli l'ultima, ricomincia
                act = data.get('action')
                if act in ('pdf', 'undo', 'new') and h.busy: return self._send(200, {'ok': False, 'error': 'busy'})
                if act == 'pdf':
                    if not core.DOC['pages']: return self._send(200, {'ok': False, 'error': 'empty', 'pages': 0})
                    h.set_busy(True); h.worker.jobs.put(('doc_pdf', dict(text=bool(data.get('text', True)))))
                elif act == 'undo': core.doc_undo()
                elif act == 'new': core.doc_new()
                return self._send(200, {'ok': True, 'pages': len(core.DOC['pages'])})
            elif p == '/api/volti':
                # (4.1) PEOPLE: le stesse facce nelle foto dell'archivio. Tutto sul PC; i nomi li da' chi usa SCN.
                import volti
                act = data.get('action') or 'state'
                if act == 'scan':
                    if not volti.STATE['running']:
                        threading.Thread(target=lambda: volti.scan(push=lambda **k: h.push('volti', **k), logf=log_line), daemon=True).start()
                    return self._send(200, dict(volti.public(), ok=True, running=True))
                if act == 'stop':
                    volti.STATE['stop'] = True; return self._send(200, dict(volti.public(), ok=True))
                if act in ('name', 'merge', 'split', 'noface', 'move', 'diversi'):
                    if volti.STATE['running']: return self._send(200, {'ok': False, 'error': 'busy'})
                    volti.act(act, data)
                return self._send(200, dict(volti.state(), ok=True))
            elif p == '/api/pdf':
                names = [os.path.basename(str(x)) for x in (data.get('names') or [])] or core.expand_names(data.get('range', ''))
                if h.busy: return self._send(200, {'ok': False, 'error': 'busy'})
                if not names:
                    h.set_status('PDF: write which scans (for example CS_0001-CS_0010) or scan something first.', 'warn')
                    return self._send(200, {'ok': False, 'error': 'no names'})
                threading.Thread(target=pdf_job, args=(names, bool(data.get('backs', True))), daemon=True).start()
            elif p == '/api/check':
                h.set_status('Checking the scanner…')
                threading.Thread(target=lambda: (core_health.check(force=True), h.set_status(
                    {'pronto': 'Scanner ready.', 'scollegato': 'Scanner not visible: turn it on and check the USB cable.',
                     'servizio': 'Windows scanner service stopped: it will be restarted at the next scan.'}.get(core_health.state, 'Unknown state.'),
                    'ok' if core_health.state == 'pronto' else 'warn')), daemon=True).start()
            else:
                return self._send(404, {'error': 'unknown command'})
            return self._send(200, {'ok': True})
        except KeyError as e:                           # (4.17) manca un dato nella richiesta: 400, non un errore del programma
            return self._send(400, {'error': 'missing ' + str(e)})
        except Exception as e:
            log_line(traceback.format_exc())
            return self._send(500, {'error': str(e)})

    def events(self):
        q = queue.Queue()
        with HUB.lock: HUB.clients.append(q)
        HUB.pinged = True; HUB.last_ping = time.time()
        try:
            self.send_response(200)
            self.send_header('Content-Type', 'text/event-stream'); self.send_header('Cache-Control', 'no-store')
            self.send_header('Connection', 'keep-alive'); self.end_headers()
            self.wfile.write(f'data: {json.dumps(HUB.snapshot(), default=float)}\n\n'.encode()); self.wfile.flush()
            while True:
                try:
                    msg = q.get(timeout=10)
                    self.wfile.write(f'data: {msg}\n\n'.encode())
                except queue.Empty:
                    self.wfile.write(b': ka\n\n')
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
            pass
        finally:
            with HUB.lock:
                if q in HUB.clients: HUB.clients.remove(q)


# ------------------------------------------------------------------ avvio
def open_window(port, force=False):
    """Apre la finestra dell'app. Se c'e' gia' la schermata di caricamento, e' lei a passare all'app da sola."""
    if '--hosted' in sys.argv: return                  # la finestra e' di window.py (WebView2): si aggancia da sola
    if SPLASH and not force: return
    url = f'http://127.0.0.1:{port}/'
    if not _edge_window(url):
        webbrowser.open(url)


def running_info(port):
    """Copia di SCN gia' aperta su questa porta: {'version', 'busy'} oppure None."""
    try:
        import urllib.request
        with urllib.request.urlopen(f'http://127.0.0.1:{port}/api/ping', timeout=1.5) as r:
            d = json.loads(r.read())
            return d if d.get('app') in ('SCN', 'CRIT SCAN') else None
    except Exception:
        return None


def already_running(port):
    """Versione della copia di SCN gia' aperta su questa porta, oppure None."""
    try:
        import urllib.request
        with urllib.request.urlopen(f'http://127.0.0.1:{port}/api/ping', timeout=1.5) as r:
            d = json.loads(r.read())
            return (d.get('version') or '?') if d.get('app') in ('SCN', 'CRIT SCAN') else None
    except Exception:
        return '?' if _port_busy(port) else None


def kill_port_owner(port):
    """Chiude il processo che tiene occupata la porta (una copia vecchia o appesa di SCN) e i suoi figli."""
    try:
        out = subprocess.run(['netstat', '-ano', '-p', 'tcp'], capture_output=True, text=True, creationflags=NOWIN, timeout=20).stdout
        pids = set()
        for ln in out.splitlines():
            p = ln.split()
            U = ln.upper()
            if len(p) >= 5 and p[1].endswith(f':{port}') and ('LISTEN' in U or 'ASCOLTO' in U) and p[-1].isdigit():
                pids.add(int(p[-1]))
        for pid in pids - {os.getpid()}:
            subprocess.run(['taskkill', '/F', '/T', '/PID', str(pid)], capture_output=True, creationflags=NOWIN, timeout=20)
            log_line(f'chiusa la copia appesa (PID {pid}, porta {port})')
    except Exception:
        log_line(traceback.format_exc())


def _port_busy(port):
    try:
        with socket.create_connection(('127.0.0.1', port), timeout=0.5): return True
    except OSError:
        return False


def _port_free(port):
    """(3.76) nessuno ascolta su questa porta? Si prova a PRENDERLA (senza connettersi): e' istantaneo. Bussare a una
    porta chiusa invece su Windows fa aspettare ~2 s, e prima si bussava a 10 porte una dopo l'altra: 20 s all'avvio."""
    s_ = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        if hasattr(socket, 'SO_EXCLUSIVEADDRUSE'): s_.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        s_.bind(('127.0.0.1', port)); return True
    except OSError:
        return False
    finally:
        s_.close()


def probe_ports():
    """le copie di SCN gia' aperte: {porta: (versione, info)}, solo per le porte occupate, tutte insieme"""
    busy = [p_ for p_ in range(PORT, PORT + 10) if not _port_free(p_)]
    if not busy: return {}
    import concurrent.futures as cf
    def one(p_):
        v_ = already_running(p_); return p_, (v_, running_info(p_) if v_ is not None else None)
    with cf.ThreadPoolExecutor(len(busy)) as ex:
        return dict(ex.map(one, busy))


_SANE_INFO = {'t': 0.0, 'data': None, 'busy': False}
_SANE_LOCK = threading.Lock()

def _sane_compute():
    import sane
    try: cands = sane.usb_candidates()
    except Exception: cands = []; log_line('sane candidati: ' + traceback.format_exc()[-300:])
    data = {'available': sane.available(), 'state': sane.STATE, 'candidates': cands,
            'version': sane.version(), 'drivers': sane.n_drivers()}
    _SANE_INFO.update(t=time.time(), data=data)
    return data


def sane_info(fresh=False):
    """Stato dei driver universali per la finestra SCANNER. Chiedere a Windows l'elenco USB (PowerShell) costa
    secondi: la finestra riceve SUBITO l'ultimo stato conosciuto e, se e' vecchio, lo si rinfresca in background.
    fresh=True (SEARCH AGAIN): aspetta lo stato vero di adesso."""
    d = _SANE_INFO['data']
    if d is not None and not fresh:
        if time.time() - _SANE_INFO['t'] > 30 and not _SANE_INFO['busy']:
            def bg():
                _SANE_INFO['busy'] = True
                try:
                    with _SANE_LOCK: _sane_compute()
                except Exception: log_line(traceback.format_exc()[-300:])
                finally: _SANE_INFO['busy'] = False
            threading.Thread(target=bg, daemon=True).start()
        import sane
        return dict(d, state=sane.STATE, available=sane.available())
    with _SANE_LOCK:
        if not fresh and _SANE_INFO['data'] is not None: return _SANE_INFO['data']
        return _sane_compute()


def list_devices(twain=False):
    """Elenco scanner (in un processo a parte: un driver lento o rotto non blocca l'app)."""
    py = sys.executable.replace('pythonw.exe', 'python.exe')
    devs = []; twain_note = ''
    try:
        r = subprocess.run([py, os.path.join(HERE, 'scan_proc.py'), '--list'] + (['--twain'] if twain else []),
                           capture_output=True, text=True, timeout=60, creationflags=NOWIN)
        devs = json.loads((r.stdout or '[]').strip().splitlines()[-1])
        if not isinstance(devs, list):                   # l'ultima riga non era l'elenco (un avviso del driver, 'null'...)
            log_line('elenco scanner: risposta inattesa: ' + repr((r.stdout or '')[-300:]) + ' ' + repr((r.stderr or '')[-300:]))
            devs = []
        devs = [d for d in devs if isinstance(d, dict) and d.get('backend')]
        import condivisione
        devs += condivisione.elenco()                    # (5.32) gli scanner condivisi gia' abbinati
        # (5.03) le note della ricerca (un errore del gestore TWAIN, per esempio) prima sparivano: ora nel registro e, se
        # si e' chiesto TWAIN e non ne e' uscito nessuno, anche nella finestra SCANNER
        notes = [ln[9:].strip() for ln in (r.stderr or '').splitlines() if ln.startswith('SCN-NOTE ')]
        for n_ in notes: log_line('elenco scanner, nota: ' + n_)
        if twain and notes and not any(d.get('backend') in ('twain', 'twain64') for d in devs):
            tw_ = [n_ for n_ in notes if n_.startswith('twain')]
            if any('twaindsm' in n_.lower() for n_ in tw_):
                twain_note = 'TWAIN: this computer has no 64-bit TWAIN manager (twaindsm.dll), so there are no TWAIN scanners to list. The other drivers are not affected.'
            elif tw_:
                twain_note = 'TWAIN search: ' + tw_[0].split(': ', 1)[-1][:200]
    except Exception:
        log_line('elenco scanner: ' + traceback.format_exc()[-600:])
        devs = []
    try:
        import importlib.util
        has_twain = importlib.util.find_spec('twain') is not None
    except Exception:
        has_twain = False
    devs.append({'backend': 'cartella', 'id': None, 'name': 'FOLDER · any scanner and any program'})
    return {'devices': devs, 'twain_installed': has_twain, 'current': HUB.state.get('scanner'), 'twain_note': twain_note}


DROPS = []                                           # (4.24) file trascinati in attesa, nell'ordine


def drops_runner():
    """(4.24) i file trascinati in OUTPUT, uno alla volta, appena SCN e' libero: come una scansione del vetro (o, se il file
    e' gia' una foto ritagliata, come una foto). Restano in arrivo\\trascinate finche' non sono fatti: anche dopo un riavvio."""
    try: DROPS.extend(f for f in core.pending_drops() if f not in DROPS)
    except Exception: pass
    cur = None; idle = 0
    while True:
        time.sleep(1.5)
        try:
            free = not HUB.busy and not HUB.worker.busy and not HUB.pending_scan
            if cur:
                if not os.path.exists(cur):                  # do_scan lo ha spostato in "fatte": fatto
                    if free: cur = None
                    continue
                idle = idle + 1 if free else 0
                if idle >= 6:
                    # anteprima fatta ma nessuna foto da tagliare (lo dice la riga di stato): lo metto da parte e vado avanti
                    try:
                        import shutil
                        shutil.move(cur, os.path.join(core.DIR_ARRIVO_FATTE, os.path.basename(cur)))
                    except Exception: pass
                    log_line(f'trascinato {os.path.basename(cur)}: nessuna foto da tagliare, messo in {LY.DIRS["inbox_done"]}')   # (5.03)
                    cur = None
                continue
            if not DROPS or not free: continue
            f = DROPS.pop(0)
            if not os.path.exists(f): continue
            cur, idle = f, 0
            HUB.reviewed = False
            HUB.cmd_preview(auto=True, path=f)
        except Exception:
            log_line(traceback.format_exc()); cur = None


def arrivals_watcher():
    """Modalita' cartella: appena un file nuovo e' completo (dimensione ferma), parte da solo."""
    seen = {}; handled = set()
    while True:
        time.sleep(2)
        try:
            if core.CFG.get('backend') != 'cartella' and core.FILM.get('supporto') != 'pellicola':
                seen.clear(); handled.clear(); continue
            files = core.pending_arrivals()
            handled &= set(files)                       # i file gia' spostati in "fatte" escono dalla lista
            for f in files:
                if f in handled: continue
                try: sz = os.path.getsize(f)
                except OSError: continue
                prev = seen.get(f); seen[f] = sz
                if prev == sz and sz > 0 and not HUB.busy and not HUB.worker.busy:
                    handled.add(f)
                    HUB.push('device', device=HUB.device_json())
                    HUB.reviewed = False
                    HUB.cmd_preview(auto=not HUB.state['controlla'], path=f)
                    break
        except Exception:
            log_line(traceback.format_exc())


def watchdog():
    """Quando chiudi la finestra il server si spegne da solo, ma PRIMA finisce la scansione in corso: chiudere a meta'
    lascerebbe lo scanner bloccato. Se riapri SCN nel frattempo ritrovi tutto dov'era.
    Una finestra aperta tiene sempre un canale /events collegato: anche ridotta a icona conta come viva."""
    told = False
    while True:
        time.sleep(5)
        if HUB.clients:
            HUB.last_ping = time.time(); HUB.pinged = True; told = False
        gone = time.time() - HUB.last_ping
        if not HUB.pinged or gone < 25: continue
        # (4.33) finestra sparita senza la X (chiusa a forza): niente piu' "finisco la scansione e poi mi spengo"
        quit_now('finestra sparita' + (' durante una scansione' if HUB.busy else ''))


core_health = None


def deep_monitor():
    """Lettura profonda: la riaccende all'avvio se era attiva, manda lo stato alle finestre quando cambia e,
    appena il modello e' pronto, fa trascrivere in background i retro che non lo sono ancora."""
    time.sleep(8)
    lv = deep.ALIASES.get(HUB.state.get('deep', 'off'), HUB.state.get('deep', 'off'))
    if lv not in deep.LEVELS: lv = 'off'
    if lv != HUB.state.get('deep'): HUB.state['deep'] = lv; save_state(HUB.state)
    core.BACKFILL['rileggi'] = bool(HUB.state.get('rileggi'))      # rilettura dell'archivio chiesta e non finita: riprende
    deep.BUSY = lambda: bool(HUB.busy)                             # durante una passata il modello resta in memoria
    if lv != 'off': deep.enable(lv, log_line)
    last = None; was_ready = False; last_fill = 0.0; was_dl = ''; giro = 0
    while True:
        time.sleep(2); giro += 1
        if giro % 5 == 0 and not HUB.busy: core.nomi_controlla()                # (5.32)
        st = deep.status()
        if bool(HUB.state.get('rileggi')) != core.BACKFILL['rileggi']:          # finita (o fermata): me lo ricordo
            HUB.state['rileggi'] = core.BACKFILL['rileggi']; save_state(HUB.state)
        key = (st['phase'], st['detail'], None if st['progress'] is None else round(st['progress'], 2), st['read'], core.BACKFILL['done'],
               core.BACKFILL['running'], core.BACKFILL['vecchie'], core.BACKFILL['rileggi'])
        if key != last:
            last = key; HUB.push('deep', deep=st, backfill=dict(core.BACKFILL))
        # appena pronto, e poi ogni 2 minuti a riposo: retro nuovi da trascrivere e fronti nuovi da descrivere
        # (i file gia' a posto sono in memoria: il giro a vuoto non riapre le foto)
        if st['ready'] and not core.BACKFILL['running'] and (not was_ready or (time.time() - last_fill > 20 and not HUB.busy)):
            last_fill = time.time()
            threading.Thread(target=lambda: core.ocr_backfill(lambda: HUB.busy, on_front=front_done), daemon=True).start()
        # (4.12) un download finito: la scritta "installing" al centro diventa "installed"
        if st['phase'] in ('download_bin', 'download_model'): was_dl = st.get('model') or 'the reader'
        elif st['ready'] and was_dl:
            HUB.set_status(f'{was_dl} installed: ready on this PC.', 'ok'); was_dl = ''
        elif st['phase'] == 'error': was_dl = ''
        was_ready = st['ready']


_REAN_N = {}            # foto -> quanti tentativi in piu' ha gia' chiesto l'utente (ognuno e' diverso dal precedente)
_REAN_RUN = set()

def _reader_name():
    lv = deep.STATE.get('level')
    return 'AI (Qwen3.5 9B)' if lv == 'max' else 'OCR by language' if lv == 'auto' else 'OCR ' + (deep.STATE.get('model') or '')


def reanalyse_one(name):
    _REAN_RUN.add(name)
    n = _REAN_N[name] = _REAN_N.get(name, 0) + 1
    HUB.push('reanalyse', name=name, on=True)
    HUB.set_status(f'{_reader_name()}: reading {name} again (try {n + 1})…')
    try:
        ok, side, text = core.reanalyse(name, n)
        if ok:
            log_line(f'analisi rifatta su richiesta: {name} (tentativo {n + 1}): {text[:160]}')
            note = None
            for r in HUB.results:
                if r.get('name') != name: continue
                if side == 'back':
                    base = _re.sub(r'(?: · )?back: .*$', '', r.get('note') or '', flags=_re.S)
                    r['note'] = (base + ' · ' if base else '') + ('back: ' + text if text else 'back: no writing found')
                else:
                    r['note'] = text or r.get('note') or ''
                note = r['note']
            if note is None:
                note = ('back: ' + text if text else 'back: no writing found') if side == 'back' else text
            HUB.push('result_note', name=name, note=note)
            HUB.set_status(f'{name}: read again. Not right yet? Press it once more: every try looks at it in a different way.', 'ok')
            threading.Thread(target=core.rebuild_catalog, daemon=True).start()
        else:
            HUB.set_status(f'{name}: could not analyse it again ({text}).', 'warn')
    except Exception:
        log_line('analisi rifatta: ' + traceback.format_exc()[-600:])
        HUB.set_status(f'{name}: could not analyse it again (see log.txt).', 'warn')
    finally:
        _REAN_RUN.discard(name)
        HUB.push('reanalyse', name=name, on=False)


def front_done(name, fd):
    """fronte appena descritto (luogo, data, scena): la scheda nell'app si aggiorna subito"""
    note = core.front_note(name, fd)
    if not note: return
    for r in HUB.results:
        if r.get('name') == name: r['note'] = note
    HUB.push('result_note', name=name, note=note)


def sane_startup():
    """Driver universali: li prepara una volta (se il pacchetto non li ha gia') e, se c'e' uno scanner collegato che
    Windows non sa usare ma SANE si', lo dice subito."""
    time.sleep(12)
    try:
        import sane
        if not sane.available():
            sane.ensure(log_line)
        if sane.extra_available():
            msg = sane.extra_check()                     # (3.77) i driver aggiuntivi partono davvero su questo PC?
            log_line(msg); sane.log(msg)
        cands = [c for c in (sane_info(fresh=True).get('candidates') or []) if c['state'] in ('senza_driver', 'pronto')]    # e la finestra SCANNER lo trova gia' pronto
        if not cands: return
        c = cands[0]
        log_line(f"driver universale: trovato {c['model']} ({c['vid']}:{c['pid']}, {c['state']}, driver SANE {c['backend']}, {c['support']})")
        if (HUB.state.get('scanner') or {}).get('backend') == 'sane': return
        HUB.push('sane_found', candidate=c)
        if c['state'] == 'senza_driver':
            HUB.set_status(f"Found {c['model']}: Windows has no driver for it, but SCN can drive it with its universal driver. "
                           "Open SCANNER and press USE UNIVERSAL DRIVER.", 'warn')
        else:
            HUB.set_status(f"{c['model']} is ready on the universal driver: open SCANNER and pick it (UNIVERSAL).", 'warn')
    except Exception:
        log_line('driver universali: ' + traceback.format_exc()[-400:])


def always_on(open_epson=True):
    if os.name != 'nt':                               # (4.17) servizio WIA e sospensione USB: cose solo di Windows
        return HUB.set_status('ALWAYS ON is only needed on Windows: on this system there is nothing to set.')
    HUB.set_status('Setting the scanner to "always on": Windows will ask ONCE, press Yes…', 'warn')
    ok = core.setup_always_on()
    if ok:
        HUB.state['sempre_attivo'] = True; save_state(HUB.state)
        HUB.set_status('Done: if the scanner service crashes Windows restarts it, and the scanner USB port never sleeps.')
    else:
        HUB.set_status('Setup cancelled: when Windows asks, press Yes (SCANNER → connection → ALWAYS ON).', 'warn')
    nm = ((HUB.state.get('scanner') or {}).get('name') or HUB.scanner_name or '').lower()
    exe = core.epson_settings_exe() if (open_epson and ('epson' in nm or not nm)) else None
    if exe:
        try:
            try:
                subprocess.Popen([exe])
            except OSError as e:                      # (4.17) il programma Epson chiede i permessi: WinError 740
                if getattr(e, 'winerror', 0) != 740: raise
                os.startfile(exe)                         # ShellExecute: Windows mostra la richiesta di permesso
            time.sleep(1.5)
            HUB.set_status('The scanner settings window is open: click "Energy Saving", set Power Off Timer = 0 '
                           '(never) and Sleep Timer to the maximum, then OK. Only once.', 'warn')
        except Exception:
            log_line(traceback.format_exc())
    return ok


def first_run_tuning():
    """Una volta sola: scanner sempre attivo (servizio, USB, timer del produttore)."""
    st = HUB.state
    if not st.get('setup_done'):
        time.sleep(1.5)
        HUB.push('first_run')                         # primo avvio: l'app cerca lo scanner e lo propone
    elif not st.get('sempre_attivo') and os.name == 'nt' and (st.get('scanner') or {}).get('backend') in ('wia', 'twain', None):
        time.sleep(2.5)
        HUB.set_status('Tip: in SCANNER → connection press ALWAYS ON once, so the scanner never goes to sleep.', 'warn')
    if st.get('usb_ok'): return
    try:
        if core.usb_no_suspend():
            st['usb_ok'] = True; save_state(st); log_line('sospensione selettiva USB disattivata')
    except Exception:
        log_line(traceback.format_exc())


if __name__ == '__main__':
    stale = False
    T_IMPORT = time.time() - T_START
    _probe = probe_ports()
    T_PROBE = time.time() - T_START - T_IMPORT
    for port in range(PORT, PORT + 10):
        ver, info = _probe.get(port, (None, None))
        if ver == VERSION and info and info.get('code') == CODE:
            open_window(port); sys.exit(0)        # stessa versione e stesso codice: riuso la copia aperta
        if ver == VERSION and info and not info.get('busy'):
            log_line(f'codice aggiornato ({info.get("code")} -> {CODE}): chiudo la copia aperta e riparto con il codice nuovo')
        if info and info.get('busy'):
            # una copia (anche di una versione vecchia) sta scansionando: NON la interrompo (lo scanner resterebbe
            # bloccato a meta'). Riapro la sua finestra; la versione nuova parte la prossima volta.
            log_line(f'SCN {info.get("version")} sta ancora scansionando: riapro la sua finestra')
            open_window(port, force=True); sys.exit(0)
        if ver is not None:
            stale = True                         # copia vecchia o appesa: va chiusa, non riusata
    if stale:
        log_line('trovata una copia vecchia o bloccata di SCN: la chiudo')
        for port in range(PORT, PORT + 10):
            kill_port_owner(port)
        try: core.free_scanner(kill_orphans=True)
        except Exception: log_line(traceback.format_exc())
        time.sleep(2)
    ok, _mutex = core.single_instance()
    if ok:                                       # (4.17) log.txt non cresce all'infinito: oltre 4 MB passa in log_vecchio.txt
        try:
            if os.path.getsize(core.LOG) > 4 * 2**20: os.replace(core.LOG, os.path.join(HERE, 'log_vecchio.txt'))
        except OSError: pass
    if not ok:                                   # un'altra copia sta partendo proprio ora
        time.sleep(3)
        for port, (ver, info) in sorted(probe_ports().items()):
            if ver: open_window(port); break
        sys.exit(0)
    srv = None
    for port in range(PORT, PORT + 10):
        try:
            srv = ThreadingHTTPServer(('127.0.0.1', port), Handler); break
        except OSError:
            continue
    if srv is None:
        log_line('nessuna porta libera tra 8765 e 8774'); sys.exit(1)
    srv.daemon_threads = True
    # il server risponde SUBITO (la schermata di caricamento passa all'app), la pulizia dello scanner va dopo
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    HUB.status, HUB.status_kind = 'Starting: freeing the scanner…', 'warn'
    log_line(f'SCN {VERSION}: server su in {time.time() - T_START:.1f} s (moduli {T_IMPORT:.1f} s · controllo copie aperte {T_PROBE:.1f} s, porte occupate: {len(_probe)})')
    try:
        core.free_scanner(kill_orphans=True)
    except Exception:
        pass
    try:
        core.CUTPOOL.start()          # (3.76) gli aiutanti dello scontorno si scaldano in sottofondo, dopo la pulizia
    except Exception:
        log_line('scontorno in parallelo non avviato: ' + traceback.format_exc()[-300:])
    state = HUB.state
    if state.pop('ripristina', False):
        save_state(state); HUB.worker.needs_reset = True
    try:
        pend = sorted((f[:-4] for f in os.listdir(DIR_PRONTE) if f.endswith('.png') and (LY.is_to_check(f) or LY.is_orphan_back(f))),   # (5.03)
                      key=lambda n: os.path.getmtime(os.path.join(DIR_PRONTE, n + '.png')), reverse=True)
        for n in pend[:30]:
            HUB.results.append(dict(name=n, note='to check: pick the right front', warn=True, k=0, secs=0,
                                    v=int(os.path.getmtime(os.path.join(DIR_PRONTE, n + '.png')) * 1000), retro=True,
                                    vecchio=True))     # (4.79) da una sessione di prima: va nel blocco in fondo, non tra le scansioni nuove
    except Exception:
        log_line(traceback.format_exc())
    HUB.worker.start()
    core_health = core.Health(on_health); core_health.worker = HUB.worker; HUB.worker.health = core_health; core_health.start()
    threading.Thread(target=pump, daemon=True).start()
    threading.Thread(target=watchdog, daemon=True).start()
    run_mark_start()
    import condivisione                                  # (5.32) lo scanner di qui per gli altri SCN, se e' acceso
    if condivisione.leggi()['attivo']: threading.Thread(target=COND.avvia, daemon=True).start()
    threading.Thread(target=lambda: (time.sleep(20), flush_reports()), daemon=True).start()   # (4.31) report rimasti in coda
    threading.Thread(target=lambda: (time.sleep(8), check_update()), daemon=True).start()     # (5.29) c'e' una versione nuova?
    import copie                                         # (5.32) FOLDER
    copie.OCCUPATO = lambda: HUB.busy; copie.AVVISA = lambda: HUB.push('copie', stato=dict(copie.STATO))
    threading.Thread(target=copie.ciclo, daemon=True).start()
    import modelli                                       # (5.32) i download dei modelli si vedono nella finestra SETTINGS
    modelli.log = log_line; modelli._AVVISA[0] = lambda: HUB.push('modelli', lavoro=modelli.stato())
    import esperto; esperto.log = log_line; esperto._AVVISA[0] = lambda s: HUB.push('esperto_rete', stato=s)
    threading.Thread(target=first_run_tuning, daemon=True).start()
    threading.Thread(target=lambda: (core.flatten_film_folders(), core.prune_previews()) if not HUB.busy else None, daemon=True).start()
    # lettura dei retro: il motore si installa da solo la prima volta (serve internet), poi legge anche i retro vecchi
    threading.Thread(target=lambda: (core.ocr.ensure(core.log_line), core.engine.ensure_orient_model(core.log_line),
                                     core.ocr_backfill(lambda: HUB.busy), core.rebuild_catalog()), daemon=True).start()
    threading.Thread(target=arrivals_watcher, daemon=True).start()
    threading.Thread(target=drops_runner, daemon=True).start()
    threading.Thread(target=deep_monitor, daemon=True).start()
    threading.Thread(target=sane_startup, daemon=True).start()
    HUB.ready = True
    if HUB.status.startswith('Starting'): HUB.set_status('Ready.', 'ok')
    esito_update()                                       # (5.32)
    log_line(f'SCN {VERSION} avviato sulla porta {port} in {time.time() - T_START:.1f} s')
    if '--no-window' not in sys.argv:
        open_window(port)
    while True: time.sleep(3600)
