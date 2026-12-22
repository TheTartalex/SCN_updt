"""SCN - aggiornamento automatico: la versione nuova si scarica, si controlla e si installa da sola.

Solo se chi usa SCN l'ha acceso (SETTINGS > updates > install by itself; all'inizio e' spento). Fa quello che si farebbe a
mano - scaricare lo zip, scompattarlo sopra la cartella di SCN - con in piu' i controlli e il ritorno indietro:
  1. con SCN aperto, in sottofondo: scarica lo zip di questo sistema in .aggiorna/, ne controlla l'impronta SHA-256 (quella
     che GitHub scrive accanto al file, o SHA256SUMS.txt nella Release: se non c'e' nessuna delle due NON si installa),
     lo scompatta e guarda che sia davvero SCN, intero e piu' nuovo;
  2. quando SCN si chiude (o col tasto RESTART AND UPDATE), e mai durante una scansione, parte questo stesso file fuori da SCN:
     aspetta che SCN sia chiuso, copia accanto i soli file cambiati e poi li scambia tutti insieme, in un attimo;
  3. prova che la versione nuova si carica. Qualunque errore: rimette i file di prima. Archivio e impostazioni non si toccano.
Una versione che non si e' installata non si riprova da sola: resta l'avviso, col download a mano come sempre.
L'impronta viene dallo stesso posto dello zip: ferma un file rovinato o cambiato per strada, non un account GitHub rubato.

(5.33) SCN installato in Programmi con l'installer: stessa cosa, ma si scarica SCN_<versione>_win64_setup.exe e la seconda parte
la fa lui, in silenzio, dopo il permesso di Windows. Se il permesso non arriva o qualcosa va storto resta la versione di prima.

Usa solo la libreria standard: la seconda parte gira con SCN chiuso, copiata in .aggiorna/."""
import os, re, sys, json, time, stat, shutil, hashlib, zipfile, tarfile, filecmp, tempfile, threading, subprocess, urllib.request, urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
NOWIN = 0x08000000 if os.name == 'nt' else 0
UA = 'SCN film & photo scanner'
HOSTS = ('github.com', 'api.github.com', 'objects.githubusercontent.com', 'release-assets.githubusercontent.com')
MARCA_MAC = b'__SCN_APP__\n'


class NonSiPuo(RuntimeError):
    """l'aggiornamento automatico qui non si puo' fare: il testo dice perche'"""


def vtuple(v):
    return tuple(int(x) for x in re.findall(r'\d+', str(v))[:3]) or (0,)


def versione_di(prog):
    try:
        with open(os.path.join(prog, 'server.py'), encoding='utf-8') as fh:
            for l in fh:
                if l.startswith('VERSION ='): return l.split("'")[1]
    except (OSError, IndexError): pass
    return ''


def posto(here=HERE, exe=None):
    """dov'e' installato questo SCN -> {'tipo': win64|linux|mac, 'radice': la cartella da sostituire, 'lavoro': .aggiorna}.
    None: non e' un pacchetto (il codice preso da GitHub, una copia fatta a mano): li' non si tocca niente."""
    fuori = os.path.dirname(here); exe = exe or sys.executable
    if sys.platform == 'darwin':
        m = re.match(r'(.*?/[^/]+\.app)/Contents/Resources/python-', exe)
        return {'tipo': 'mac', 'radice': m.group(1), 'lavoro': os.path.join(here, '.aggiorna')} if m else None
    if os.name == 'nt':                                    # (5.33) installato in Programmi: qui c'e' la copia di chi usa SCN
        import installato
        m = installato.leggi(here)
        if m.get('programmi'): return {'tipo': 'installato', 'radice': m['programmi'], 'lavoro': os.path.join(fuori, '.aggiorna')}
    if os.path.basename(here).lower() != 'programma': return None
    if os.path.isdir(os.path.join(fuori, '.git')): return None
    if os.name == 'nt':
        ok, tipo = os.path.exists(os.path.join(fuori, 'SCN.exe')), 'win64'
    else:
        ok, tipo = os.path.exists(os.path.join(fuori, 'SCN.sh')), 'linux'
    return {'tipo': tipo, 'radice': fuori, 'lavoro': os.path.join(fuori, '.aggiorna')} if ok else None


def puo(p=None):
    """'' se qui l'aggiornamento automatico si puo' fare, se no il motivo (per la finestra SCANNER)"""
    p = p or posto()
    if not p: return 'This copy of SCN was not installed from the packaged zip: it cannot update itself.'
    if p['tipo'] == 'mac':
        if '/AppTranslocation/' in p['radice']: return 'Move SCN to Applications first (Install SCN does it): from here macOS does not let it update itself.'
        d = os.path.dirname(p['radice'])
    elif p['tipo'] == 'installato': d = os.path.dirname(p['lavoro'])      # in Programmi scrive l'installer, col permesso di Windows
    else:
        d = p['radice']
    try:                                                   # si prova a scrivere davvero: os.access su Windows non basta
        f = tempfile.mkdtemp(prefix='.scn_prova_', dir=d); os.rmdir(f)
    except OSError:
        return 'SCN cannot write in its own folder: move it to a folder of yours, or update by hand.'
    return ''


def _json(path, d=None):
    if d is None:
        try:
            with open(path, encoding='utf-8') as fh: r = json.load(fh)
            return r if isinstance(r, dict) else {}
        except (OSError, ValueError): return {}
    with open(path + '.nuovo', 'w', encoding='utf-8') as fh: json.dump(d, fh, indent=1)
    os.replace(path + '.nuovo', path)


# ================================================================== 1. CON SCN APERTO: scaricare e controllare
def _url_ok(url, prova):
    u = urllib.parse.urlparse(url)
    return (u.scheme == 'https' and u.hostname in HOSTS) or (prova and u.hostname == '127.0.0.1')


def impronta(rel, asset, prova=False):
    """lo SHA-256 dello zip dichiarato dalla Release, o ''"""
    m = re.fullmatch(r'sha256:([0-9a-f]{64})', str(asset.get('digest') or '').lower())
    if m: return m.group(1)
    a = next((a for a in rel.get('assets') or [] if str(a.get('name')).upper() == 'SHA256SUMS.TXT'), None)
    if not a or not _url_ok(a.get('browser_download_url') or '', prova): return ''
    with urllib.request.urlopen(urllib.request.Request(a['browser_download_url'], headers={'User-Agent': UA}), timeout=30) as r:
        t = r.read(1 << 20).decode('utf-8', 'replace')
    for l in t.splitlines():
        v = l.split(None, 1)
        if len(v) == 2 and v[1].strip().lstrip('*') == asset['name'] and re.fullmatch(r'[0-9a-fA-F]{64}', v[0]): return v[0].lower()
    return ''


def _scompatta_zip(zp, dove):
    """tutto lo zip in dove, coi permessi di Unix; un nome che esce dalla cartella ferma tutto"""
    base = os.path.realpath(dove)
    with zipfile.ZipFile(zp) as z:
        for i in z.infolist():
            n = i.filename
            if n.startswith(('/', '\\')) or ':' in n or '\\' in n or '..' in n.split('/'): raise NonSiPuo(f'unsafe name in the zip: {n[:80]}')
            if stat.S_ISLNK(i.external_attr >> 16): raise NonSiPuo(f'unexpected link in the zip: {n[:80]}')
            d = os.path.join(base, *n.split('/'))
            if i.is_dir(): os.makedirs(d, exist_ok=True); continue
            os.makedirs(os.path.dirname(d), exist_ok=True)
            with z.open(i) as a, open(d, 'wb') as b: shutil.copyfileobj(a, b, 1 << 20)      # il CRC lo controlla zipfile
            m = (i.external_attr >> 16) & 0o777
            if m and os.name != 'nt': os.chmod(d, m)
            try: t = time.mktime(i.date_time + (0, 0, -1)); os.utime(d, (t, t))
            except (OverflowError, ValueError, OSError): pass


def _app_mac(zp, dove):
    """SCN.app dentro "Install SCN.command": uno script con in coda il tar.gz dell'app, dopo la riga __SCN_APP__"""
    with zipfile.ZipFile(zp) as z:
        n = next((n for n in z.namelist() if n.endswith('Install SCN.command') and not n.startswith('__MACOSX')), None)
        if not n: raise NonSiPuo('the zip does not contain Install SCN')
        with z.open(n) as fh:
            for _ in range(5000):
                l = fh.readline(1 << 20)
                if l == MARCA_MAC or not l: break
            if l != MARCA_MAC: raise NonSiPuo('Install SCN does not contain the app')
            with tarfile.open(fileobj=fh, mode='r|gz') as t: t.extractall(dove, filter='tar')   # 'tar': niente percorsi fuori da dove
    app = os.path.join(dove, 'SCN.app')
    if not os.path.isfile(os.path.join(app, 'Contents', 'Info.plist')): raise NonSiPuo('the app in the zip is incomplete')
    return app


def prepara(rel, asset, versione, attuale, p=None, log=print, progresso=None, prova=False):
    """scarica e controlla la versione nuova; torna quando e' pronta da installare. Errore -> eccezione, niente resta a meta'"""
    import verifica
    p = p or posto(); perche = puo(p)
    if perche: raise NonSiPuo(perche)
    lav = p['lavoro']; pronto = _json(os.path.join(lav, 'pronto.json'))
    if pronto.get('versione') == versione and os.path.exists(pronto.get('nuovo') or ''): return pronto
    url = asset.get('browser_download_url') or ''
    if not _url_ok(url, prova): raise NonSiPuo('the download address is not on GitHub')
    sha = impronta(rel, asset, prova)
    if not sha: raise NonSiPuo('this release has no SHA-256 to check the zip with: download it by hand')
    shutil.rmtree(lav, ignore_errors=True); os.makedirs(lav)
    mb = int(asset.get('size') or 0)
    libero = shutil.disk_usage(lav).free
    if libero < mb * 5 + 300 * 2 ** 20: raise NonSiPuo(f'not enough free disk space for the update ({libero // 2 ** 20} MB free)')
    zp = os.path.join(lav, 'SCN_setup.exe' if p['tipo'] == 'installato' else 'nuovo.zip')
    try:
        log(f'aggiornamento: scarico SCN {versione} ({mb // 2 ** 20} MB)')
        verifica.download(url, zp, (mb or None, sha), progresso, ua=UA)
        if p['tipo'] == 'installato':
            r = {'versione': versione, 'da': attuale, 'tipo': 'installato', 'nuovo': zp, 'radice': p['radice'], 'here': HERE, 'sha': sha}
            _json(os.path.join(lav, 'pronto.json'), r)
            log(f'aggiornamento: installer di SCN {versione} scaricato e controllato, parte alla chiusura'); return r
        dove = os.path.join(lav, 'nuovo')
        os.makedirs(dove)
        if p['tipo'] == 'mac':
            nuovo = _app_mac(zp, dove); prog = os.path.join(nuovo, 'Contents', 'Resources', 'scn')
        else:
            _scompatta_zip(zp, dove); nuovo = os.path.join(dove, 'SCN'); prog = os.path.join(nuovo, 'programma')
            capo = 'SCN.exe' if p['tipo'] == 'win64' else 'SCN.sh'
            for f in (capo, 'programma/server.py', 'programma/core.py', 'programma/ui.html') + (('programma/python/python.exe',) if p['tipo'] == 'win64' else ()):
                if not os.path.isfile(os.path.join(nuovo, *f.split('/'))): raise NonSiPuo(f'the zip is incomplete: {f} is missing')
        v = versione_di(prog)
        if vtuple(v) != vtuple(versione) or vtuple(v) <= vtuple(attuale): raise NonSiPuo(f'the zip contains SCN {v or "?"}, not {versione}')
        os.remove(zp)
        r = {'versione': v, 'da': attuale, 'tipo': p['tipo'], 'nuovo': nuovo, 'radice': p['radice'], 'here': HERE}
        _json(os.path.join(lav, 'pronto.json'), r)
        log(f'aggiornamento: SCN {v} scaricato e controllato, si installa alla chiusura')
        return r
    except BaseException:
        shutil.rmtree(lav, ignore_errors=True); raise


def pronto(p=None):
    p = p or posto()
    r = _json(os.path.join(p['lavoro'], 'pronto.json')) if p else {}
    return r if r.get('versione') and os.path.exists(r.get('nuovo') or '') and vtuple(r['versione']) > vtuple(versione_di(HERE)) else {}


def _setup(r, lav, riapri, log):
    """(5.33) l'installer nuovo, in silenzio, col permesso di Windows. Aspetta lui che SCN sia chiuso; com'e' andata si vede al
    prossimo avvio (esito). -> True se e' partito"""
    import ctypes
    from ctypes import wintypes as T

    class Info(ctypes.Structure):
        _fields_ = [('cbSize', T.DWORD), ('fMask', T.ULONG), ('hwnd', T.HWND), ('lpVerb', T.LPCWSTR), ('lpFile', T.LPCWSTR), ('lpParameters', T.LPCWSTR),
                    ('lpDirectory', T.LPCWSTR), ('nShow', ctypes.c_int), ('hInstApp', T.HINSTANCE), ('lpIDList', ctypes.c_void_p), ('lpClass', T.LPCWSTR),
                    ('hkeyClass', T.HKEY), ('dwHotKey', T.DWORD), ('hIcon', T.HANDLE), ('hProcess', T.HANDLE)]
    h = hashlib.sha256()
    with open(r['nuovo'], 'rb') as fh:                     # di nuovo, un attimo prima di dargli i permessi
        for b in iter(lambda: fh.read(1 << 20), b''): h.update(b)
    ok, err = False, 'the installer was changed after the download'
    if h.hexdigest() == r.get('sha'):
        i = Info(cbSize=ctypes.sizeof(Info), fMask=0x40 | 0x100, lpVerb='runas', lpFile=r['nuovo'], lpParameters='/S /AGGIORNA' + (' /RIAPRI' if riapri else ''), lpDirectory=lav, nShow=0)
        S = ctypes.WinDLL('shell32', use_last_error=True).ShellExecuteExW; S.argtypes = [ctypes.POINTER(Info)]
        ok = bool(S(ctypes.byref(i))); e = ctypes.get_last_error()
        err = 'Windows did not get the permission to install it' if e == 1223 else f'the installer did not start: Windows error {e}'
    if not ok:
        os.remove(os.path.join(lav, 'pronto.json'))
        _json(os.path.join(lav, 'esito.json'), {'versione': r['versione'], 'da': r['da'], 'ok': False, 'errore': err}); log('aggiornamento: ' + err); return False
    _json(os.path.join(lav, 'provato.json'), {'versione': r['versione'], 'da': r['da'], 't': time.time()})
    os.remove(os.path.join(lav, 'pronto.json'))
    log(f'aggiornamento: parte l\'installer di SCN {r["versione"]}'); return True


def lancia(riapri, pids, log=print):
    """parte la seconda meta', staccata da SCN: aspetta che questi processi finiscano e installa. -> True se e' partita"""
    p = posto(); r = pronto(p)
    if not r: return False
    lav = p['lavoro']; me = os.path.join(lav, 'esegui.py')
    if p['tipo'] == 'installato': return _setup(r, lav, riapri, log)
    shutil.copyfile(os.path.join(HERE, 'aggiorna.py'), me)
    env = {k: v for k, v in os.environ.items() if not k.startswith(('PYTHON', '_PYI'))}
    if p['tipo'] == 'win64':
        py = os.path.join(r['nuovo'], 'programma', 'python', 'python.exe')     # il Python nuovo: quello di adesso va sostituito
    elif p['tipo'] == 'mac':
        # il Python sta dentro l'app che si sostituisce: se ne usa una copia (senza le librerie di SCN, qui non servono)
        a = re.search(r'\.app/Contents/Resources/(python-[^/]+)/', sys.executable).group(1)
        shutil.rmtree(os.path.join(lav, 'py'), ignore_errors=True)
        shutil.copytree(os.path.join(p['radice'], 'Contents', 'Resources', a), os.path.join(lav, 'py'), symlinks=True,
                        ignore=shutil.ignore_patterns('site-packages', '__pycache__', 'test'))
        py = os.path.join(lav, 'py', 'bin', os.path.basename(sys.executable))
    else:
        py = sys.executable
    _json(os.path.join(lav, 'ordine.json'), dict(r, riapri=bool(riapri), pids=[int(x) for x in pids], lavoro=lav))
    kw = {'creationflags': NOWIN | 0x200 | 0x01000000} if os.name == 'nt' else {'start_new_session': True}   # nuovo gruppo, fuori dal job di SCN

    def via(kw):
        with open(os.path.join(lav, 'aggiorna.log'), 'a', encoding='utf-8') as lf:
            return subprocess.Popen([py, '-I', '-B', me, '--applica', os.path.join(lav, 'ordine.json')], cwd=lav, env=env,
                                    stdin=subprocess.DEVNULL, stdout=lf, stderr=lf, **kw)
    try: q = via(kw)
    except OSError:
        if os.name != 'nt': raise
        q = via({'creationflags': NOWIN | 0x200})          # il job non lascia uscire: si parte lo stesso
    _json(os.path.join(lav, 'in_corso.json'), {'pid': q.pid, 't': time.time()})
    log(f'aggiornamento: installo SCN {r["versione"]} (processo {q.pid})')
    return True


def in_corso(here=HERE):
    """SCN aperto proprio mentre si aggiorna: si lascia detto di riaprirlo alla fine. -> True = questa copia deve chiudersi"""
    p = posto(here)
    if not p: return False
    c = _json(os.path.join(p['lavoro'], 'in_corso.json'))
    if not c or time.time() - c.get('t', 0) > 1800 or not vivo(c.get('pid')): return False
    try: open(os.path.join(p['lavoro'], 'riapri'), 'w').close()
    except OSError: return False
    return True


def _butta(d):
    """in sottofondo, insistendo: su Windows chi ha installato sta ancora finendo e tiene aperti i suoi file"""
    def via():
        for _ in range(20):
            shutil.rmtree(d, ignore_errors=True)
            if not os.path.exists(d): return
            time.sleep(3)
    threading.Thread(target=via, daemon=True).start()


def esito():
    """al primo avvio dopo: com'e' andata -> {'ok', 'versione', 'errore'} o {}. Butta via i file di lavoro e la copia di prima."""
    p = posto()
    if not p: return {}
    f = os.path.join(p['lavoro'], 'esito.json'); r = _json(f)
    t = _json(os.path.join(p['lavoro'], 'provato.json'))   # (5.33) l'installer e' partito: SCN adesso e' quello nuovo?
    if t.get('versione') and not r:
        r = {'versione': t['versione'], 'da': t.get('da'), 'ok': vtuple(versione_di(HERE)) >= vtuple(t['versione'])}
        if not r['ok']: r['errore'] = 'the installer did not finish'
        os.remove(os.path.join(p['lavoro'], 'provato.json')); _json(f, r)
    if not r:
        if os.path.isdir(p['lavoro']) and not pronto(p) and not _json(os.path.join(p['lavoro'], 'in_corso.json')): _butta(p['lavoro'])
        return {}
    if r.get('ok'):
        _butta(p['lavoro'])
    else:                                                  # si tiene l'esito (questa versione non si riprova da sola) e il registro
        for n in os.listdir(p['lavoro']):
            q = os.path.join(p['lavoro'], n)
            if n not in ('esito.json', 'aggiorna.log'):
                if os.path.isdir(q) and not os.path.islink(q): shutil.rmtree(q, ignore_errors=True)
                else:
                    try: os.remove(q)
                    except OSError: pass
        if r.get('detto'): return dict(r, vecchio=True)
        _json(f, dict(r, detto=True))
    return r


# ================================================================== 2. CON SCN CHIUSO: installare
def vivo(pid):
    pid = int(pid or 0)
    if pid <= 0: return False
    if os.name == 'nt':
        import ctypes
        k = ctypes.windll.kernel32; k.OpenProcess.restype = ctypes.c_void_p
        h = k.OpenProcess(0x00100000, False, pid)          # SYNCHRONIZE
        if not h: return False
        h = ctypes.c_void_p(h)
        try: return k.WaitForSingleObject(h, 0) == 0x102   # WAIT_TIMEOUT = ancora in piedi
        finally: k.CloseHandle(h)
    try: os.kill(pid, 0)
    except ProcessLookupError: return False
    except PermissionError: return True
    try:                                                   # Linux: un processo finito ma non ancora raccolto non conta
        with open(f'/proc/{pid}/stat') as fh: return fh.read().rsplit(')', 1)[1].split()[0] != 'Z'
    except (OSError, IndexError): return True


def dico(*a):
    print(time.strftime('%Y-%m-%d %H:%M:%S'), *a, flush=True)


def _insisti(f, *a, volte=40):
    """su Windows l'antivirus tiene aperto un file appena scritto per qualche secondo: si riprova"""
    for i in range(volte):
        try: return f(*a)
        except PermissionError:
            if os.name != 'nt' or i == volte - 1: raise
            time.sleep(0.25)


def scambia(nuovo, radice, copia):
    """i file di nuovo in radice, i vecchi in copia. Prima si copia tutto accanto (la parte lunga, che non cambia niente), poi
    si scambiano i nomi. Errore -> tutto com'era. I file che ci sono solo in radice (archivio, impostazioni) non si toccano."""
    da_fare, fatti = [], []
    SUF = '.scn-nuovo'
    try:
        for d, _dd, ff in os.walk(nuovo):
            for f in ff:
                a = os.path.join(d, f); rel = os.path.relpath(a, nuovo); b = os.path.join(radice, rel)
                if os.path.isfile(b) and filecmp.cmp(a, b, shallow=False): continue
                if os.path.isdir(b): raise RuntimeError(f'{rel} is a folder')
                da_fare.append((rel, b)); os.makedirs(os.path.dirname(b), exist_ok=True)
                shutil.copy2(a, b + SUF)
        dico(f'{len(da_fare)} file da cambiare')
        for rel, b in da_fare:
            v = os.path.join(copia, rel); c_era = os.path.lexists(b)
            if c_era:                                      # rinominare va anche con una DLL in uso; cancellarla no
                os.makedirs(os.path.dirname(v), exist_ok=True); _insisti(os.replace, b, v)
            fatti.append((b, v if c_era else None))
            _insisti(os.replace, b + SUF, b)
        return fatti
    except BaseException:
        indietro(fatti)
        for _rel, b in da_fare:
            try: os.remove(b + SUF)
            except OSError: pass
        raise


def indietro(fatti):
    for b, v in reversed(fatti):
        try:
            if v is None:
                if os.path.exists(b): _insisti(os.remove, b)
            elif os.path.exists(v): _insisti(os.replace, v, b)
        except OSError as e: dico(f'NON rimesso {b}: {e}')


def _prova(py, prog, librerie=True):
    """la versione nuova si carica? tutti i sorgenti si compilano e le librerie si aprono"""
    c = ('import sys,glob,os\nd=sys.argv[1]\n'
         'for f in glob.glob(os.path.join(d,"*.py")): compile(open(f,encoding="utf-8").read(),f,"exec")\n'
         + ('import numpy,cv2,PIL\n' if librerie else ''))
    r = subprocess.run([py, '-B', '-c', c, prog], capture_output=True, text=True, timeout=300, cwd=prog, creationflags=NOWIN)
    if r.returncode: raise RuntimeError('the new version does not load: ' + ((r.stderr or '').strip().splitlines() or ['?'])[-1][:300])


def _righe_req(sh):
    try:
        with open(sh, encoding='utf-8') as fh: return re.findall(r'^(?:PBS_\w+|REQ|OPT_\w+)=.*$', fh.read(), re.M)
    except OSError: return []


def _applica_cartella(o):
    prog = os.path.join(o['radice'], 'programma'); sh = os.path.join(prog, 'SCN.sh')
    prima = _righe_req(sh)
    fatti = scambia(o['nuovo'], o['radice'], os.path.join(o['lavoro'], 'prima'))
    try:
        if o['tipo'] == 'win64':
            _prova(os.path.join(prog, 'python', 'python.exe'), prog)
        else:
            cambiate = _righe_req(sh) != prima
            _prova(sys.executable, prog, librerie=not cambiate)
            if cambiate:                                   # librerie di un'altra versione: SCN.sh le rimette al prossimo avvio
                dico('librerie cambiate: SCN.sh le prepara al prossimo avvio')
                for f in ('.venv/.ok', '.python/.ok', '.venv/.extra_ok', '.python/.extra_ok'):
                    try: os.remove(os.path.join(prog, *f.split('/')))
                    except OSError: pass
    except BaseException:
        indietro(fatti); raise


def _applica_mac(o):
    app, nuova = o['radice'], o['nuovo']; accanto = app + '.scn-nuovo'; prima = app + '.scn-prima'
    for x in (accanto, prima): shutil.rmtree(x, ignore_errors=True)
    try:
        subprocess.run(['/usr/bin/ditto', nuova, accanto], check=True, capture_output=True)
        subprocess.run(['/usr/bin/xattr', '-dr', 'com.apple.quarantine', accanto], capture_output=True)
        subprocess.run(['/usr/bin/codesign', '--force', '--sign', '-', accanto], check=True, capture_output=True)     # come Install SCN
        arch = 'arm64' if os.uname().machine == 'arm64' else 'x86_64'
        res = os.path.join(accanto, 'Contents', 'Resources')
        _prova(os.path.join(res, 'python-' + arch, 'bin', 'python3.13'), os.path.join(res, 'scn'))
        os.rename(app, prima)
        try: os.rename(accanto, app)
        except OSError: os.rename(prima, app); raise
        shutil.rmtree(prima, ignore_errors=True)
    finally:
        shutil.rmtree(accanto, ignore_errors=True)


def riapri(o):
    kw = {'stdin': subprocess.DEVNULL, 'stdout': subprocess.DEVNULL, 'stderr': subprocess.DEVNULL, 'cwd': o['radice']}
    if o['tipo'] == 'win64': subprocess.Popen([os.path.join(o['radice'], 'SCN.exe')], creationflags=0x200, **kw)
    elif o['tipo'] == 'mac': subprocess.Popen(['/usr/bin/open', o['radice']], **dict(kw, cwd='/'))
    else: subprocess.Popen(['/bin/sh', os.path.join(o['radice'], 'SCN.sh')], start_new_session=True, **kw)


def applica(ordine):
    o = _json(ordine); lav = o['lavoro']; r = {'versione': o['versione'], 'da': o['da'], 'ok': False}
    dico(f'SCN {o["da"]} -> {o["versione"]} in {o["radice"]}')
    try:
        t0 = time.time()
        while any(vivo(x) for x in o['pids']):
            if time.time() - t0 > 240: raise RuntimeError('SCN did not close')
            time.sleep(0.3)
        if os.name == 'nt': time.sleep(1)                  # i processi aiutanti lasciano andare i loro file
        (_applica_mac if o['tipo'] == 'mac' else _applica_cartella)(o)
        r['ok'] = True; dico('fatto')
    except BaseException as e:
        r['errore'] = (str(e) or type(e).__name__)[:400]; dico('NON RIUSCITO, resta la versione di prima:', r['errore'])
    _json(os.path.join(lav, 'esito.json'), r)
    for f in ('pronto.json', 'in_corso.json'):
        try: os.remove(os.path.join(lav, f))
        except OSError: pass
    if o.get('riapri') or os.path.exists(os.path.join(lav, 'riapri')): riapri(o)
    return 0 if r['ok'] else 1


if __name__ == '__main__' and len(sys.argv) == 3 and sys.argv[1] == '--applica':
    sys.exit(applica(sys.argv[2]))
