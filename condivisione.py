"""SCN - SCANNER CONDIVISO: uno scanner attaccato a UN computer, usato da piu' SCN della stessa rete.

Lo scanner resta col suo driver sul computer dov'e' collegato (il "server"): e' lui che fa la passata, con lo stesso
codice delle passate sue, e manda all'altro SCN (la "postazione") l'immagine finita. Sulla postazione e' uno scanner come
gli altri (backend 'remoto'): anteprima, ricerca delle foto, scontorno, retri e archivio restano tutti li'.

Non e' USB/IP (il cavo USB "allungato" via rete): quello vuole un driver nel kernel su Windows, sul Mac non ha un client e
serve una postazione per volta. Cosi' invece va su Windows, Mac e Linux, senza driver, e le postazioni fanno la fila.

SICUREZZA (stessa idea di LanUSB: si abbina una volta, poi solo chi e' abbinato passa):
  - spento finche' non lo si accende in SCANNER > share this scanner; accetta solo indirizzi della rete locale;
  - il server crea un codice di 12 caratteri, valido 10 minuti e per una postazione sola. La postazione lo scrive una volta
    e riceve una chiave sua, casuale, di 256 bit: da li' in poi si presenta con quella. Ogni postazione si toglie da sola;
  - tutto passa in TLS 1.2 con chiave condivisa (ECDHE-PSK, ChaCha20-Poly1305): cifrato, e ognuno dei due sa che l'altro ha
    la chiave. Niente certificati e niente librerie in piu'. Il modulo ssl la offre da Python 3.13; il pacchetto Windows ha
    il 3.12: li' le stesse funzioni si chiamano direttamente nella OpenSSL che Python ha gia' caricato (_psk_ctypes);
  - la porta della pagina di SCN (8765) resta chiusa dentro il computer: qui c'e' un altro server, con sei richieste in tutto.

Il protocollo (porta TCP 8790, corpo JSON):
  POST   /abbina                 {nome}  -> {id, chiave, server, nome}       (solo col codice)
  GET    /stato                  -> lo scanner condiviso e se e' occupato
  POST   /passata                {tipo: vetro | fogli, dpi, x, y, w, h, colore, bit16, duplex, max} -> {id}
  GET    /passata/<id>           -> {stato: attesa | corso | pronta | errore, ...}
  GET    /passata/<id>/<n>       -> l'immagine n
  DELETE /passata/<id>           -> buttata via
La ricerca dei server: domanda UDP in broadcast sulla porta 8791 (dice solo nome e porta: le chiavi non c'entrano)."""
import os, re, ssl, sys, json, time, socket, shutil, socketserver, hashlib, secrets, threading, http.client, ctypes
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler

HERE = os.path.dirname(os.path.abspath(__file__))
CFG_F = os.environ.get('SCN_CONDIVISIONE') or os.path.join(HERE, 'condivisione.json')     # chiavi: mai nel report ne' nei pacchetti
TMP = CFG_F + '.tmp.d'
PORTA = int(os.environ.get('SCN_CONDIVISIONE_PORTA') or 8790)
PORTA_CERCA = PORTA + 1
CIFRE = 'ECDHE-PSK-CHACHA20-POLY1305'
DOMANDA = b'SCN-CERCA-1'
ALFABETO = '0123456789ABCDEFGHJKMNPQRSTVWXYZ'              # Crockford: senza I L O U, che si confondono
CODICE_S = 600                                             # secondi di vita del codice
ABBINA = 'abbina'
NO_PSK = 'This copy of SCN cannot share a scanner: use the ready-made package (zip or installer).'


class Rifiutato(RuntimeError):
    """il server non riconosce questa postazione (codice sbagliato o scaduto, o postazione tolta)"""


class NonRaggiungibile(ConnectionError):
    pass


# ---- chiave condivisa con Python 3.12: le stesse funzioni di OpenSSL che ssl usa dal 3.13
_CB_SERVER = ctypes.CFUNCTYPE(ctypes.c_uint, ctypes.c_void_p, ctypes.c_char_p, ctypes.POINTER(ctypes.c_ubyte), ctypes.c_uint)
_CB_CLIENT = ctypes.CFUNCTYPE(ctypes.c_uint, ctypes.c_void_p, ctypes.c_char_p, ctypes.POINTER(ctypes.c_char), ctypes.c_uint,
                              ctypes.POINTER(ctypes.c_ubyte), ctypes.c_uint)
_SSL = [None]


def _libssl():
    """la OpenSSL gia' caricata dal modulo ssl (mai un'altra), o None"""
    if _SSL[0] is None:
        _SSL[0] = False
        for n, nc in ((('libssl-3-x64.dll', 'libcrypto-3-x64.dll'), ('libssl-3.dll', 'libcrypto-3.dll')) if os.name == 'nt'
                      else (('libssl.so.3', 'libcrypto.so.3'),)):
            try:
                if os.name == 'nt':
                    gm = ctypes.WinDLL('kernel32').GetModuleHandleW; gm.argtypes = [ctypes.c_wchar_p]; gm.restype = ctypes.c_void_p
                    if not gm(n) or not gm(nc): continue
                    l, lc = ctypes.CDLL(n), ctypes.CDLL(nc)
                else: l, lc = (ctypes.CDLL(x, mode=os.RTLD_NOLOAD | os.RTLD_NOW) for x in (n, nc))
                lc.OpenSSL_version.argtypes = [ctypes.c_int]; lc.OpenSSL_version.restype = ctypes.c_char_p
                if lc.OpenSSL_version(0).decode() != ssl.OPENSSL_VERSION: continue       # ssl ne ha un'altra dentro di se'
                l.SSL_CTX_get_options.argtypes = [ctypes.c_void_p]; l.SSL_CTX_get_options.restype = ctypes.c_uint64
                l.SSL_CTX_set_psk_server_callback.argtypes = [ctypes.c_void_p, _CB_SERVER]; l.SSL_CTX_set_psk_server_callback.restype = None
                l.SSL_CTX_set_psk_client_callback.argtypes = [ctypes.c_void_p, _CB_CLIENT]; l.SSL_CTX_set_psk_client_callback.restype = None
                _SSL[0] = l; break
            except (OSError, AttributeError): continue
    return _SSL[0] or None


def _ctx_ptr(ctx):
    """l'SSL_CTX dentro un SSLContext: e' il primo campo dopo l'intestazione dell'oggetto. Solo su CPython 3.12, e solo se le
    opzioni lette da li' sono proprio quelle del contesto (se no non si tocca niente)"""
    if sys.implementation.name != 'cpython' or sys.version_info[:2] != (3, 12) or hasattr(sys, 'gettotalrefcount'): return None
    l = _libssl()
    if not l: return None
    p = ctypes.c_void_p.from_address(id(ctx) + object.__basicsize__).value
    if not p: return None
    for o in (ssl.OP_NO_TICKET, ssl.OP_CIPHER_SERVER_PREFERENCE):      # si cambia di qui e si guarda di la', due volte
        ctx.options ^= o
        if l.SSL_CTX_get_options(p) & 0xFFFFFFFF != int(ctx.options) & 0xFFFFFFFF: return None
    ctx.options |= ssl.OP_NO_TICKET
    return p


def _psk_ctypes(ctx, server=None, client=None):
    p = _ctx_ptr(ctx)
    if not p: raise RuntimeError(NO_PSK)
    if server:
        def cb(_s, ident, psk, massimo):
            try: k = server((ident or b'').decode('utf-8', 'replace'))
            except Exception: k = b''                      # mai un'eccezione dentro OpenSSL: 0 = sconosciuto
            if not k or len(k) > massimo: return 0
            ctypes.memmove(psk, k, len(k)); return len(k)
        f = _CB_SERVER(cb); _libssl().SSL_CTX_set_psk_server_callback(p, f)
    else:
        def cb(_s, _h, ident, mi, psk, massimo):
            try: i, k = client(None); i = i.encode() + b'\0'
            except Exception: return 0
            if len(i) > mi or len(k) > massimo: return 0
            ctypes.memmove(ident, i, len(i)); ctypes.memmove(psk, k, len(k)); return len(k)
        f = _CB_CLIENT(cb); _libssl().SSL_CTX_set_psk_client_callback(p, f)
    ctx._scn_cb = f                                        # deve vivere quanto il contesto


def metti_chiave(ctx, server=None, client=None):
    if getattr(ssl, 'HAS_PSK', False):
        if server: ctx.set_psk_server_callback(server, None)
        else: ctx.set_psk_client_callback(client)
    else: _psk_ctypes(ctx, server, client)


_DISP = [None]


def _prova_chiave(k):
    """una stretta di mano in memoria, senza rete: riesce solo con la chiave giusta (b'k' * 32)?"""
    a, b, s, c = ssl.MemoryBIO(), ssl.MemoryBIO(), _contesto(True), _contesto(False)
    metti_chiave(s, server=lambda i: b'k' * 32 if i == 'prova' else b''); metti_chiave(c, client=lambda _: ('prova', k))
    capi = {'s': s.wrap_bio(a, b, server_side=True), 'c': c.wrap_bio(b, a)}; fatti = set()
    try:
        for _ in range(6):
            for n, o in capi.items():
                try: o.do_handshake(); fatti.add(n)
                except ssl.SSLWantReadError: pass
    except ssl.SSLError: return False
    return len(fatti) == 2 and capi['c'].cipher()[0] == CIFRE


def disponibile():
    if getattr(ssl, 'HAS_PSK', False): return True
    if _DISP[0] is None:
        try: _DISP[0] = _prova_chiave(b'k' * 32) and not _prova_chiave(b'x' * 32)
        except Exception: _DISP[0] = False
    return _DISP[0]


def locale(ip):
    import escl
    return escl._local(ip)


def nome_pc():
    return re.sub(r'\.(local|lan|home)$', '', socket.gethostname() or 'SCN', flags=re.I)[:40] or 'SCN'


# ------------------------------------------------------------------ configurazione (chiavi) su disco
_LOCK = threading.RLock()


def leggi():
    try:
        with open(CFG_F, encoding='utf-8') as fh: c = json.load(fh)
        if not isinstance(c, dict): c = {}
    except (OSError, ValueError):
        c = {}
    c.setdefault('attivo', False); c.setdefault('postazioni', {}); c.setdefault('server', {})
    return c


def scrivi(c):
    """file con le chiavi: leggibile solo da chi usa SCN, scritto accanto e poi messo al suo posto"""
    tmp = CFG_F + '.nuovo'
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w', encoding='utf-8') as fh: json.dump(c, fh, indent=1)
    os.replace(tmp, CFG_F)


def modifica(f):
    with _LOCK:
        c = leggi(); r = f(c); scrivi(c); return r


def server_id():
    c = leggi()
    if c.get('id'): return c['id']
    return modifica(lambda c: c.setdefault('id', secrets.token_hex(8)))


# ------------------------------------------------------------------ codice e TLS
def nuovo_codice():
    s = ''.join(secrets.choice(ALFABETO) for _ in range(12))
    return f'{s[:4]}-{s[4:8]}-{s[8:]}'


def pulisci_codice(t):
    s = re.sub(r'[^0-9A-Z]', '', str(t or '').upper())
    return s.replace('O', '0').replace('I', '1').replace('L', '1')


def _chiave_codice(codice):
    return hashlib.scrypt(pulisci_codice(codice).encode(), salt=b'scn-abbina-v1', n=2 ** 14, r=8, p=1, dklen=32)


def _contesto(server):
    c = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER if server else ssl.PROTOCOL_TLS_CLIENT)
    if not server: c.check_hostname = False
    # senza certificati: chi risponde deve avere la chiave, o la connessione non si apre (l'unica cifra ammessa e' PSK)
    c.verify_mode = ssl.CERT_NONE
    c.minimum_version = c.maximum_version = ssl.TLSVersion.TLSv1_2
    c.set_ciphers(CIFRE)
    return c


# ================================================================== SERVER: il computer con lo scanner
class Passata:
    def __init__(self, chi, nome, ric):
        self.id = secrets.token_hex(8); self.chi = chi; self.nome = nome; self.ric = ric
        self.stato = 'attesa'; self.codice = ''; self.testo = ''; self.info = {}; self.file = []
        self.vista = self.t = time.time(); self.annullata = False
        self.dir = os.path.join(TMP, self.id)


def controlla(ric):
    """la richiesta di una postazione, ripulita: solo i campi conosciuti, solo numeri sensati"""
    if not isinstance(ric, dict): raise ValueError('bad request')
    tipo = ric.get('tipo')
    if tipo not in ('vetro', 'fogli'): raise ValueError('unknown kind of scan')

    def num(k, lo, hi, d=0.0):
        v = float(ric.get(k, d) or 0)
        if not (lo <= v <= hi): raise ValueError(f'{k} out of range')      # NaN e infinito finiscono qui
        return v
    out = {'tipo': tipo, 'dpi': int(num('dpi', 50, 12800)), 'colore': bool(ric.get('colore', True)),
           'bit16': bool(ric.get('bit16')), 'duplex': bool(ric.get('duplex')), 'max': int(num('max', 0, 1000))}
    for k in ('x', 'y', 'w', 'h'): out[k] = num(k, 0, 60)
    return out


class Server:
    """info(): lo scanner di questo computer, com'e' adesso · libero(): si puo' cominciare una passata ·
    esegui(passata): la fa e torna quando ha finito (riempie info e file, o solleva Errore)"""
    MAX_ATTESA = 4                                         # passate in fila per postazione
    MAX_CONN = 48

    def __init__(self, info, libero, esegui, log=print, cambiato=lambda: None):
        self.info, self.libero, self.esegui, self.log, self.cambiato = info, libero, esegui, log, cambiato
        self.srv = self.udp = None; self.codice = None; self.scade = 0.0; self._kc = None
        self._ind = (0.0, []); self.passate = {}; self.lock = threading.RLock(); self.errore = ''
        self._qui = threading.local(); self._posti = threading.BoundedSemaphore(self.MAX_CONN)

    # ---- acceso / spento
    def avvia(self):
        if self.srv: return True
        self.errore = ''
        if not disponibile(): self.errore = NO_PSK; return False
        shutil.rmtree(TMP, ignore_errors=True)
        ctx = _contesto(True); metti_chiave(ctx, server=self._psk)
        fuori = self

        class H(_Richiesta):
            io = fuori

        class S(ThreadingHTTPServer):
            daemon_threads = True; allow_reuse_address = os.name != 'nt'; request_queue_size = 32

            def server_bind(self):                         # senza la ricerca del nome nel DNS di HTTPServer: senza internet dura 10 secondi
                socketserver.TCPServer.server_bind(self); self.server_name, self.server_port = 'SCN', PORTA

            def verify_request(self, req, addr): return locale(addr[0])

            def process_request(self, req, addr):
                if not fuori._posti.acquire(blocking=False): self.shutdown_request(req); return
                try: super().process_request(req, addr)
                except BaseException: fuori._posti.release(); raise

            def process_request_thread(self, req, addr):
                try:                                       # la stretta di mano TLS qui, nel suo thread: chi non la finisce non blocca gli altri
                    fuori._qui.chi = None
                    try:
                        req.settimeout(20); req = ctx.wrap_socket(req, server_side=True, do_handshake_on_connect=False)
                        req.do_handshake(); req.settimeout(60)
                    except (OSError, ValueError):
                        try:                               # il rifiuto deve arrivare: chiudendo di colpo Windows lo butta, e la postazione
                            req.shutdown(socket.SHUT_WR); req.settimeout(1); req.recv(1)     # direbbe "non risponde" invece di "abbinala di nuovo"
                        except (OSError, ValueError): pass
                        try: req.close()
                        except OSError: pass
                        return
                    super().process_request_thread(req, addr)
                finally:
                    fuori._posti.release()

            def handle_error(self, req, addr): pass        # connessione caduta: la postazione riprova da se'
        try:
            self.srv = S(('0.0.0.0', PORTA), H)
        except OSError as e:
            self.errore = f'port {PORTA} is not available ({e.strerror or e})'; self.log('condivisione: ' + self.errore); return False
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        try:
            u = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            if os.name != 'nt': u.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            u.bind(('0.0.0.0', PORTA_CERCA)); self.udp = u
            threading.Thread(target=self._rispondi, args=(u,), daemon=True).start()
        except OSError as e:
            self.log(f'condivisione: ricerca automatica spenta ({e}); per indirizzo funziona')
        threading.Thread(target=self._giro, args=(self.srv,), daemon=True).start()
        self.log(f'condivisione: scanner condiviso sulla porta {PORTA}')
        return True

    def ferma(self):
        s, self.srv = self.srv, None; u, self.udp = self.udp, None
        self.codice = None; self._kc = None
        if u:
            try: u.close()
            except OSError: pass
        if s:
            s.shutdown(); s.server_close(); self.log('condivisione: spenta')
        with self.lock:
            for p in self.passate.values(): p.annullata = True

    # ---- chi entra
    def _psk(self, ident):
        """la chiave di chi si presenta; vuota = sconosciuto, la connessione non si apre"""
        ident = ident or ''
        if ident == ABBINA:
            if not self._kc or time.time() > self.scade: return b''
            self._qui.chi = ABBINA; return self._kc
        p = leggi()['postazioni'].get(ident)
        if not p: return b''
        self._qui.chi = ident
        return bytes.fromhex(p['chiave'])

    def crea_codice(self):
        c = nuovo_codice()
        self._kc, self.codice, self.scade = _chiave_codice(c), c, time.time() + CODICE_S
        return c

    def abbina(self, nome, ip):
        with self.lock:
            if not self._kc: raise Rifiutato('code already used')
            self._kc = self.codice = None                  # una postazione per codice
        nome = re.sub(r'[\x00-\x1f\x7f]', '', str(nome or '')).strip()[:40] or ip
        pid, chiave = secrets.token_hex(8), secrets.token_hex(32)
        modifica(lambda c: c['postazioni'].update({pid: {'nome': nome, 'chiave': chiave, 'da': time.strftime('%Y-%m-%d'), 'ip': ip}}))
        self.log(f'condivisione: abbinata la postazione {nome} ({ip})'); self.cambiato()
        return {'id': pid, 'chiave': chiave, 'server': server_id(), 'nome': nome_pc()}

    def togli(self, pid):
        n = modifica(lambda c: c['postazioni'].pop(pid, None))
        with self.lock:
            for p in self.passate.values():
                if p.chi == pid: p.annullata = True
        if n: self.log(f'condivisione: tolta la postazione {n["nome"]}')
        return bool(n)

    def pubblico(self):
        """per la finestra SCANNER: senza le chiavi"""
        c = leggi()
        if self.codice and time.time() > self.scade: self.codice = self._kc = None
        return {'disponibile': disponibile(), 'attivo': bool(c['attivo']), 'acceso': bool(self.srv), 'errore': self.errore or ('' if disponibile() else NO_PSK),
                'nome': nome_pc(), 'indirizzi': self._indirizzi(), 'porta': PORTA,
                'codice': self.codice, 'codice_s': max(0, int(self.scade - time.time())) if self.codice else 0,
                'postazioni': [{'id': k, 'nome': v.get('nome'), 'da': v.get('da'), 'ip': v.get('ip')} for k, v in c['postazioni'].items()],
                'server': [{'id': k, 'nome': v.get('nome'), 'indirizzo': v.get('indirizzo'), 'scanner': v.get('scanner')} for k, v in c['server'].items()]}

    def _indirizzi(self):
        """solo a scanner condiviso, e al massimo una volta al minuto (il nome del computer puo' passare da un DNS lento)"""
        if not self.srv: return []
        if time.time() - self._ind[0] > 60: self._ind = (time.time(), [i for i in indirizzi() if not i.startswith('127.')])
        return self._ind[1]

    # ---- la fila
    def accoda(self, chi, ric):
        nome = (leggi()['postazioni'].get(chi) or {}).get('nome') or chi
        with self.lock:
            if sum(p.chi == chi and p.stato in ('attesa', 'corso') for p in self.passate.values()) >= self.MAX_ATTESA:
                raise ValueError('too many scans waiting')
            p = Passata(chi, nome, ric); self.passate[p.id] = p
        return p

    def in_uso(self):
        with self.lock: return next((p.nome for p in self.passate.values() if p.stato == 'corso'), '')

    def davanti(self, p):
        """perche' si aspetta, detto alla postazione"""
        chi = self.in_uso()
        return f'in use by {chi}' if chi else f'in use at {nome_pc()}'

    def _giro(self, mio):
        """una passata per volta, in ordine d'arrivo, e mai durante il lavoro di chi sta a questo computer"""
        while self.srv is mio:
            time.sleep(0.2)
            ora = time.time()
            with self.lock:
                for p in list(self.passate.values()):
                    # postazione sparita (SCN chiuso, rete caduta): la sua attesa non tiene ferma la fila
                    if p.stato == 'attesa' and ora - p.vista > 20: p.annullata = True
                    if p.stato != 'corso' and (p.annullata or ora - p.vista > 300):
                        self.passate.pop(p.id, None); shutil.rmtree(p.dir, ignore_errors=True)
                p = next((q for q in self.passate.values() if q.stato == 'attesa'), None)
            if p is None: continue
            try:
                if not self.libero(): continue
                with self.lock:
                    if p.annullata or p.id not in self.passate: continue
                    p.stato = 'corso'
                os.makedirs(p.dir, exist_ok=True)
                self.log(f'condivisione: passata per {p.nome}: {p.ric}')
                self.esegui(p)
                p.stato = 'pronta'
            except Errore as e:
                p.codice, p.testo, p.stato = e.codice, str(e), 'errore'
            except Exception as e:
                p.codice, p.testo, p.stato = 'errore', str(e) or type(e).__name__, 'errore'
            if p.stato == 'errore': self.log(f'condivisione: passata per {p.nome} non riuscita: {p.codice} {p.testo}')
            p.vista = time.time()

    def _rispondi(self, u):
        while True:
            try: d, da = u.recvfrom(64)
            except ConnectionError: continue               # Windows: "porta chiusa" di una risposta di prima
            except OSError: return
            if not d.startswith(DOMANDA) or not locale(da[0]): continue
            r = json.dumps({'scn': 1, 'id': server_id(), 'nome': nome_pc(), 'porta': PORTA}).encode()
            try: u.sendto(r, da)
            except OSError: pass


class Errore(RuntimeError):
    """una passata non riuscita, col motivo che serve alla postazione: occupato, non_trovato, utente, fermata, errore"""
    def __init__(self, codice, testo): super().__init__(testo); self.codice = codice


class _Richiesta(BaseHTTPRequestHandler):
    io = None
    server_version = 'SCN'; sys_version = ''

    def log_message(self, *a): pass

    def _json(self, code, d):
        b = json.dumps(d, default=float).encode()
        self.send_response(code); self.send_header('Content-Type', 'application/json'); self.send_header('Content-Length', str(len(b)))
        self.end_headers(); self.wfile.write(b)

    def _corpo(self):
        n = int(self.headers.get('Content-Length') or 0)
        if not 0 <= n <= 65536: raise ValueError('bad length')
        return json.loads(self.rfile.read(n) or b'{}')

    def _mia(self, pid):
        """la passata, solo se e' di chi la chiede"""
        p = self.io.passate.get(pid)
        if p is None or p.chi != self.io._qui.chi: return None
        p.vista = time.time(); return p

    def _fai(self, metodo):
        io, chi, v = self.io, self.io._qui.chi, self.path.strip('/').split('/')
        try:
            if chi is None: return self._json(403, {'error': 'forbidden'})
            if chi == ABBINA:                              # col codice si puo' solo abbinarsi
                if metodo == 'POST' and v == ['abbina']:
                    return self._json(200, io.abbina(self._corpo().get('nome'), self.client_address[0]))
                return self._json(403, {'error': 'forbidden'})
            if metodo == 'GET' and v == ['stato']:
                return self._json(200, dict(io.info(), server=server_id(), nome=nome_pc(), libero=bool(io.libero()), in_uso=io.in_uso()))
            if metodo == 'POST' and v == ['passata']:
                return self._json(200, {'id': io.accoda(chi, controlla(self._corpo())).id})
            if v[0] == 'passata' and len(v) in (2, 3):
                p = self._mia(v[1])
                if p is None: return self._json(404, {'error': 'no such scan'})
                if metodo == 'DELETE' and len(v) == 2:
                    p.annullata = True; return self._json(200, {'ok': True})
                if metodo == 'GET' and len(v) == 2:
                    return self._json(200, {'stato': p.stato, 'codice': p.codice, 'info': p.info, 'file': len(p.file),
                                            'testo': p.testo or (io.davanti(p) if p.stato == 'attesa' else '')})
                if metodo == 'GET' and p.stato == 'pronta' and v[2].isdigit() and int(v[2]) < len(p.file):
                    with open(p.file[int(v[2])], 'rb') as fh:
                        self.send_response(200); self.send_header('Content-Type', 'application/octet-stream')
                        self.send_header('Content-Length', str(os.fstat(fh.fileno()).st_size)); self.end_headers()
                        while True:
                            b = fh.read(1 << 20)
                            if not b: break
                            self.wfile.write(b); p.vista = time.time()
                    return
            self._json(404, {'error': 'not found'})
        except (ValueError, TypeError, OverflowError, AttributeError) as e:
            self._json(400, {'error': str(e)[:200]})
        except Rifiutato as e:
            self._json(403, {'error': str(e)})

    def do_GET(self): self._fai('GET')
    def do_POST(self): self._fai('POST')
    def do_DELETE(self): self._fai('DELETE')


# ================================================================== POSTAZIONE: chi usa lo scanner di un altro
def indirizzi():
    """gli indirizzi IPv4 di questo computer nella rete"""
    out = []

    def nome():                                            # su Mac e Linux puo' chiedere a un DNS che non risponde: al massimo 1 secondo
        try: out.extend(socket.gethostbyname_ex(socket.gethostname())[2])
        except OSError: pass
    t = threading.Thread(target=nome, daemon=True); t.start(); t.join(1)
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(('10.255.255.255', 9)); out.insert(0, s.getsockname()[0])     # non manda niente: chiede solo da che parte si esce
    except OSError: pass
    finally: s.close()
    return [i for i in dict.fromkeys(list(out)) if locale(i)] or ['127.0.0.1']


def cerca(secondi=1.5):
    """gli SCN della rete che condividono lo scanner -> [{'id', 'nome', 'indirizzo', 'porta'}]"""
    import select
    socks, trovati = [], {}
    for ip in dict.fromkeys(indirizzi() + ['127.0.0.1']):
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            s.bind((ip, 0)); s.setblocking(False); socks.append(s)
        except OSError: continue
        for a in (['127.0.0.1'] if ip.startswith('127.') else ['255.255.255.255', ip.rsplit('.', 1)[0] + '.255']):
            try: s.sendto(DOMANDA, (a, PORTA_CERCA))
            except OSError: pass
    fine = time.time() + secondi
    while socks and time.time() < fine:
        for s in select.select(socks, [], [], max(0, fine - time.time()))[0]:
            try:
                d, da = s.recvfrom(2048); r = json.loads(d)
                if r.get('scn') == 1 and locale(da[0]):
                    v = {'id': str(r['id'])[:32], 'nome': str(r['nome'])[:40], 'indirizzo': da[0], 'porta': int(r['porta'])}
                    if v['id'] not in trovati or trovati[v['id']]['indirizzo'].startswith('127.'): trovati[v['id']] = v
            except (OSError, ValueError, KeyError, TypeError, AttributeError): pass
    for s in socks: s.close()
    return list(trovati.values())


def _chiedi(indirizzo, porta, ident, chiave, metodo, via, corpo=None, timeout=15, su=None):
    """una richiesta -> dict (o, con su=percorso, il file scritto li')"""
    if not disponibile(): raise RuntimeError(NO_PSK)
    ctx = _contesto(False); metti_chiave(ctx, client=lambda _: (ident, chiave))
    c = http.client.HTTPSConnection(indirizzo, porta, timeout=min(timeout, 5), context=ctx)      # 5 s per rispondere al primo contatto
    try:
        try:
            c.connect(); c.sock.settimeout(timeout)
        except ssl.SSLError as e:
            raise Rifiutato(str(e))
        except OSError as e:
            raise NonRaggiungibile(f'{indirizzo}:{porta} ({e})')
        try:
            c.request(metodo, via, None if corpo is None else json.dumps(corpo).encode(), {'Content-Type': 'application/json'})
            r = c.getresponse()
            if r.status == 200 and su:
                attesi = int(r.headers['Content-Length']); n = 0
                with open(su, 'wb') as fh:
                    while True:
                        b = r.read(1 << 20)
                        if not b: break
                        fh.write(b); n += len(b)
                if n != attesi: raise NonRaggiungibile(f'image interrupted: {n} of {attesi} bytes')
                return su
            d = json.loads(r.read() or b'{}')
        except (OSError, http.client.HTTPException, ValueError) as e:
            raise e if isinstance(e, NonRaggiungibile) else NonRaggiungibile(f'{indirizzo}:{porta} ({e or type(e).__name__})')
        if r.status == 403: raise Rifiutato(d.get('error') or 'forbidden')
        if r.status != 200: raise RuntimeError(d.get('error') or f'HTTP {r.status}')
        return d
    finally:
        c.close()


def abbina(indirizzo, codice):
    """il codice letto sull'altro computer, una volta sola -> id del server"""
    if len(pulisci_codice(codice)) != 12: raise ValueError('the code has 12 letters and numbers')
    t = re.sub(r'^\w+://', '', str(indirizzo or '').strip()).split('/')[0]
    host, _, porta = t.partition(':')
    if not host or not locale(host): raise ValueError('type the address of a computer in your own network')
    porta = int(porta) if porta.isdigit() else PORTA
    r = _chiedi(host, porta, ABBINA, _chiave_codice(codice), 'POST', '/abbina', {'nome': nome_pc()})
    modifica(lambda c: c['server'].update({r['server']: {'nome': r['nome'], 'id': r['id'], 'chiave': r['chiave'], 'indirizzo': host, 'porta': porta}}))
    return r['server']


def dimentica(sid):
    return bool(modifica(lambda c: c['server'].pop(sid, None)))


class Remoto:
    """il server abbinato, ritrovato in rete anche se ha cambiato indirizzo"""
    def __init__(self, sid, ricorda=False):
        self.sid = sid; self.ricorda = ricorda
        self.s = leggi()['server'].get(sid)
        if not self.s: raise Rifiutato('this shared scanner was removed')

    def chiedi(self, metodo, via, corpo=None, timeout=15, su=None, cercalo=True):
        s = self.s
        try:
            return _chiedi(s['indirizzo'], s['porta'], s['id'], bytes.fromhex(s['chiave']), metodo, via, corpo, timeout, su)
        except (NonRaggiungibile, Rifiutato):              # Rifiutato: a quell'indirizzo ora puo' esserci un altro SCN
            v = next((v for v in cerca() if v['id'] == self.sid), None) if cercalo else None
            if not v or (v['indirizzo'], v['porta']) == (s['indirizzo'], s['porta']): raise
            r = _chiedi(v['indirizzo'], v['porta'], s['id'], bytes.fromhex(s['chiave']), metodo, via, corpo, timeout, su)
            s.update(indirizzo=v['indirizzo'], porta=v['porta'])
            if self.ricorda: modifica(lambda c: c['server'].get(self.sid, {}).update(indirizzo=v['indirizzo'], porta=v['porta']))
            return r

    def stato(self, timeout=4, cercalo=True):
        r = self.chiedi('GET', '/stato', timeout=timeout, cercalo=cercalo)
        if self.ricorda and r.get('name') and r['name'] != self.s.get('scanner'):
            self.s['scanner'] = r['name']
            modifica(lambda c: c['server'].get(self.sid, {}).update(scanner=r['name']))
        return r


def nome_remoto(sid):
    s = leggi()['server'].get(sid) or {}
    return f'{s.get("scanner") or "scanner"} · on {s.get("nome") or "?"}'


def elenco():
    """gli scanner condivisi gia' abbinati, per la finestra SCANNER (anche spenti: si vedono lo stesso)"""
    return [{'backend': 'remoto', 'id': sid, 'name': nome_remoto(sid)} for sid in leggi()['server']]


class ScannerRemoto:
    """Stessa interfaccia degli altri scanner (scan, scan_feeder): gira in scan_proc.py, come tutti."""
    backend = 'remoto'
    ATTESA = 1800                                          # quanto si resta in fila prima di arrendersi

    def __init__(self, sid, log=print):
        self.id = sid; self.log = log; self.r = Remoto(sid, ricorda=True)

    def _passata(self, ric):
        """la passata, con gli errori detti a chi scansiona: qui riavviare servizi o cambiare driver non serve"""
        from scanners import ScannerNeedsUser
        n = self.r.s['nome']
        try: return self._segui(ric)
        except Rifiutato: raise ScannerNeedsUser('abbina', f'{n} does not accept this computer any more: pair it again in SCANNER, shared scanner.')
        except NonRaggiungibile as e:
            self.log(str(e))
            raise ScannerNeedsUser('spento', f'The shared scanner on {n} does not answer: check that the computer is on, SCN is open there and sharing is on.')

    def _segui(self, ric):
        from scanners import ScannerBusy, ScannerMissing, ScannerNeedsUser
        pid = self.r.chiedi('POST', '/passata', ric)['id']; t0 = time.time(); detto = ''; cade = 0
        while True:
            try:
                s = self.r.chiedi('GET', f'/passata/{pid}', timeout=10); cade = 0
            except NonRaggiungibile:                       # un attimo di Wi-Fi: la passata intanto va avanti
                cade += 1
                if cade > 8: raise
                time.sleep(2); continue
            if s['stato'] == 'pronta': return pid, s
            if s['stato'] == 'errore':
                t = s.get('testo') or ''
                if s.get('codice') == 'occupato': raise ScannerBusy(t)
                if s.get('codice') == 'non_trovato': raise ScannerMissing(t)
                raise ScannerNeedsUser(s.get('codice') or 'errore', t)
            dico = f'Shared scanner on {self.r.s["nome"]}: ' + (s['testo'] + ', waiting for your turn…' if s['stato'] == 'attesa' else 'scanning…')
            if dico != detto: detto = dico; self.log('SCN-STATO ' + dico)
            if s['stato'] == 'attesa' and time.time() - t0 > self.ATTESA: raise ScannerBusy(s['testo'])
            time.sleep(0.4 if time.time() - t0 < 20 else 1.0)

    def _prendi(self, pid, n, path):
        for giro in range(3):
            try: return self.r.chiedi('GET', f'/passata/{pid}/{n}', timeout=60, su=path)
            except NonRaggiungibile:
                if giro == 2: raise
                time.sleep(2)

    def _butta(self, pid):
        try: self.r.chiedi('DELETE', f'/passata/{pid}', timeout=5, cercalo=False)
        except Exception: pass                             # la toglie da solo dopo 5 minuti

    def scan(self, dpi, x_in, y_in, w_in, h_in, path, color=True):
        pid, s = self._passata({'tipo': 'vetro', 'dpi': dpi, 'x': max(0, x_in), 'y': max(0, y_in), 'w': max(0, w_in), 'h': max(0, h_in),
                                'colore': bool(color), 'bit16': os.environ.get('SCN_BITS16') == '1'})
        try: self._prendi(pid, 0, path)
        finally: self._butta(pid)
        return dict(s['info'], id=self.id, backend='remoto')

    def scan_feeder(self, dpi, out_prefix, color=True, duplex=False, max_pages=None):
        pid, s = self._passata({'tipo': 'fogli', 'dpi': dpi, 'colore': bool(color), 'duplex': bool(duplex), 'max': max_pages or 0})
        try: pages = [self._prendi(pid, n, f'{out_prefix}_{n + 1:03d}.png') for n in range(s['file'])]
        finally: self._butta(pid)
        return dict(s['info'], pages=pages, id=self.id, backend='remoto')
