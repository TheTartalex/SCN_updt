"""SCN - (5.33) SCN installato in Programmi (installer/scn.nsi).

In C:\\Program Files\\SCN nessun programma puo' scrivere, e SCN accanto ai suoi file tiene impostazioni, log, driver e
modelli. Quindi in Programmi stanno i file di serie, e chi apre SCN lavora con la sua copia in %LOCALAPPDATA%\\SCN\\programma:
la fa SCN.exe al primo avvio (meno di 30 MB) e la aggiorna quando in Programmi arriva una versione nuova. Python e il
modello grande restano solo in Programmi e si usano da li'. Le foto vanno nella cartella personale (o in quella scelta
durante l'installazione), mai qui dentro.

Segni: programma\\.installato (in Programmi: il numero della confezione; nella copia: anche la cartella di Programmi)."""
import os, sys, json, time, shutil

HERE = os.path.dirname(os.path.abspath(__file__))
SEGNO = '.installato'
CHIAVE = r'SOFTWARE\SCN'
GRANDI = ('resnet50_imagenet.onnx',)                 # restano in Programmi (modelli.ALTRE)
INTERE = ('py32', 'sane', 'sane_extra')              # programmi di contorno: SCN li aggiorna, si copiano solo se la confezione e' nuova
SALTA = ('python', '__pycache__', SEGNO, '.in_corso', 'installer') + INTERE


def leggi(d=HERE):
    """{} se quella cartella non e' di un SCN installato"""
    try:
        with open(os.path.join(d, SEGNO), encoding='utf-8-sig') as fh: t = fh.read().strip()
    except (OSError, ValueError): return {}
    if not t.startswith('{'): return {'id': t, 'programmi': ''}
    try: r = json.loads(t); return r if isinstance(r, dict) else {}
    except ValueError: return {}


INFO = leggi()
PROGRAMMI = INFO.get('programmi') or ''              # ...\Program Files\SCN, solo nella copia di chi usa SCN


def mia():
    return os.path.join(os.environ.get('LOCALAPPDATA') or os.path.join(os.path.expanduser('~'), 'AppData', 'Local'), 'SCN', 'programma')


def casa(base):
    """la cartella in cui sta l'archivio (SCANS): quella scelta installando, di solito %USERPROFILE%\\SCN"""
    if not PROGRAMMI: return base
    p = ''
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, CHIAVE, 0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as k:
            p = winreg.ExpandEnvironmentStrings(str(winreg.QueryValueEx(k, 'Archivio')[0])).strip()
    except (OSError, ImportError): pass
    sua = os.path.join(os.path.expanduser('~'), 'SCN')
    for c in (p, sua):
        if not c or not os.path.isabs(c): continue
        try:
            os.makedirs(c, exist_ok=True); t = os.path.join(c, '.scn_prova'); open(t, 'w').close(); os.remove(t); return c
        except OSError: continue
    return base


def _copia(a, b):
    """un file, solo se e' diverso; prima accanto e poi al suo posto"""
    try:
        x, y = os.stat(a), os.stat(b)
        if x.st_size == y.st_size and int(x.st_mtime) == int(y.st_mtime): return
    except OSError: pass
    os.makedirs(os.path.dirname(b), exist_ok=True)
    shutil.copyfile(a, b + '.nuovo'); shutil.copystat(a, b + '.nuovo')
    try: os.chmod(b + '.nuovo', 0o666)
    except OSError: pass
    os.replace(b + '.nuovo', b)


def _albero(a, b, salta=()):
    visti = []
    for d, dd, ff in os.walk(a):
        rel = os.path.relpath(d, a); dd[:] = [x for x in dd if x != '__pycache__' and not (rel == '.' and x in salta)]
        for f in ff:
            if (rel == '.' and f in salta) or f in GRANDI: continue
            _copia(os.path.join(d, f), os.path.normpath(os.path.join(b, rel, f))); visti.append(os.path.normpath(os.path.join(rel, f)))
    return visti


def prepara(prog, dove):
    """la copia di chi usa SCN, uguale alla confezione in Programmi. Si toccano solo i file di serie: impostazioni,
    archivio e modelli scaricati restano. Il segno si scrive per ultimo: interrotta a meta', la volta dopo si rifa'."""
    c = leggi(prog); m = leggi(dove)
    if m.get('id') == c['id'] and m.get('programmi') == os.path.dirname(prog): return False
    os.makedirs(dove, exist_ok=True)
    visti = _albero(prog, dove, SALTA)
    for n in INTERE:
        a, b = os.path.join(prog, n), os.path.join(dove, n)
        if os.path.isdir(a): _albero(a, b)
    for f in m.get('file') or []:                    # i sorgenti che la versione nuova non ha piu'
        f = os.path.normpath(str(f))
        if f not in visti and f.endswith('.py') and os.path.dirname(f) == '':
            try: os.remove(os.path.join(dove, f))
            except OSError: pass
    s = os.path.join(dove, SEGNO)
    with open(s + '.nuovo', 'w', encoding='utf-8') as fh: json.dump({'id': c['id'], 'programmi': os.path.dirname(prog), 'file': visti}, fh)
    os.replace(s + '.nuovo', s)
    return True


def _meta(lnk):
    """il programma avviato da un collegamento"""
    import pythoncom
    from win32com.shell import shell
    s = pythoncom.CoCreateInstance(shell.CLSID_ShellLink, None, pythoncom.CLSCTX_INPROC_SERVER, shell.IID_IShellLink)
    s.QueryInterface(pythoncom.IID_IPersistFile).Load(lnk, 0)
    return s.GetPath(shell.SLGP_RAWPATH)[0] or ''


def _scrivania(comune=False):
    from win32com.shell import shell, shellcon
    return shell.SHGetFolderPath(0, shellcon.CSIDL_COMMON_DESKTOPDIRECTORY if comune else shellcon.CSIDL_DESKTOPDIRECTORY, None, 0)


def icona_comune():
    """l'installer ha gia' messo SCN sul desktop di tutti (e quel programma c'e')?"""
    if os.name != 'nt': return False
    try:
        p = os.path.join(_scrivania(True), 'SCN.lnk')
        return os.path.isfile(p) and os.path.isfile(_meta(p))
    except Exception: return False


def doppioni(prog, sempre=False):
    """una sola icona di SCN sul desktop. L'installer la mette sul desktop di tutti; su quello della persona ne resta una se
    prima usava lo zip (SCN dello zip se la crea da solo). Via solo i collegamenti SCN*.lnk che avviano questa installazione,
    una copia di SCN che non c'e' piu' o una non piu' nuova di questa. sempre=True: disinstallando, solo quelli di questa"""
    import re, glob
    def ver(d):
        for f in (os.path.join(d, 'programma', 'server.py'), os.path.join(d, 'server.py')):
            try:
                with open(f, encoding='utf-8') as fh: return tuple(int(x) for x in re.findall(r'\d+', re.search(r"^VERSION\s*=\s*'([^']+)'", fh.read(), re.M).group(1)))
            except (OSError, AttributeError, ValueError): continue
    if not sempre and not icona_comune(): return []
    via = []; mio = os.path.normcase(os.path.join(prog, 'SCN.exe'))
    for p in glob.glob(os.path.join(glob.escape(_scrivania()), 'SCN*.lnk')):
        try: t = _meta(p)
        except Exception: continue
        if os.path.basename(t).lower() not in ('scn.exe', 'scn.bat'): continue          # non e' un avvio di SCN
        v = ver(os.path.dirname(t))
        if os.path.normcase(t) == mio or not sempre and (not os.path.exists(t) or v and v <= (ver(prog) or ())):
            try: os.remove(p); via.append(p)
            except OSError: pass
    return via


def avvia(file):
    """chiamato da window.py: se questa e' la copia in Programmi fa partire quella di chi usa SCN. -> True = fatto, qui si esce"""
    if os.name != 'nt' or not INFO or PROGRAMMI: return False
    import subprocess
    t = os.path.join(HERE, '.in_corso')              # si sta installando proprio adesso
    try:
        if time.time() - os.path.getmtime(t) < 600: return True
    except OSError: pass
    dove = mia()
    try: prepara(HERE, dove)
    except OSError as e:
        if not os.path.exists(os.path.join(dove, file)): raise
        with open(os.path.join(dove, 'log.txt'), 'a', encoding='utf-8') as fh: fh.write(f'{time.strftime("%Y-%m-%d %H:%M:%S")}  copia di SCN non aggiornata: {e}\n')
    env = dict(os.environ, PYTHONPYCACHEPREFIX=os.path.join(os.path.dirname(dove), 'cache'))
    subprocess.Popen([sys.executable, os.path.join(dove, file)] + sys.argv[1:], cwd=dove, env=env)
    return True


def errore(e):
    """in Programmi non c'e' un log dove scriverlo: lo si dice"""
    import ctypes
    ctypes.windll.user32.MessageBoxW(None, f'SCN could not prepare its folder:\n{mia()}\n\n{e}', 'SCN - cannot start', 0x10)


def _aperte(attesa=1.5):
    """[(porta, stato)] delle finestre di SCN aperte: True sta lavorando, False no, None non risponde"""
    import socket, urllib.request, urllib.error
    out = []
    for p in range(8765, 8775):
        try:
            r = json.loads(urllib.request.urlopen(f'http://127.0.0.1:{p}/api/ping', timeout=attesa).read().decode('utf-8', 'replace'))
            if isinstance(r, dict) and r.get('app') == 'SCN': out.append((p, bool(r.get('busy'))))
        except (OSError, ValueError) as e:
            if isinstance(e, (socket.timeout, TimeoutError)) or isinstance(getattr(e, 'reason', None), (socket.timeout, TimeoutError)): out.append((p, None))
    return out


def _processi():
    """i processi di QUESTA installazione ancora vivi, dal file da cui sono partiti: il Python in Programmi e i lettori AI
    nella copia di ogni persona. Mai questo processo"""
    if os.name != 'nt': return []
    import ctypes; from ctypes import wintypes as w
    k = ctypes.WinDLL('kernel32', use_last_error=True); k.OpenProcess.restype = w.HANDLE; k.OpenProcess.argtypes = (w.DWORD, w.BOOL, w.DWORD)
    k.QueryFullProcessImageNameW.argtypes = (w.HANDLE, w.DWORD, w.LPWSTR, ctypes.POINTER(w.DWORD)); k.CloseHandle.argtypes = (w.HANDLE,)
    mio = os.path.normcase(os.path.join(HERE, 'python')) + '\\'; copie = os.path.normcase(r'\AppData\Local\SCN\programma') + '\\'
    v = (w.DWORD * 8192)(); n = w.DWORD(); out = []
    if not k.K32EnumProcesses(v, ctypes.sizeof(v), ctypes.byref(n)): return []
    for pid in v[:n.value // ctypes.sizeof(w.DWORD)]:
        h = pid and pid != os.getpid() and k.OpenProcess(0x1000, False, pid)
        if not h: continue
        b = ctypes.create_unicode_buffer(32768); z = w.DWORD(32768)
        if k.QueryFullProcessImageNameW(h, 0, b, ctypes.byref(z)):
            f = os.path.normcase(b.value)
            if f.startswith(mio) or copie in f: out.append(pid)
        k.CloseHandle(h)
    return out


def _ferma(pids):
    import ctypes; from ctypes import wintypes as w
    k = ctypes.WinDLL('kernel32'); k.OpenProcess.restype = w.HANDLE; k.OpenProcess.argtypes = (w.DWORD, w.BOOL, w.DWORD)
    k.TerminateProcess.argtypes = (w.HANDLE, w.UINT); k.WaitForSingleObject.argtypes = (w.HANDLE, w.DWORD); k.CloseHandle.argtypes = (w.HANDLE,)
    for pid in pids:
        h = k.OpenProcess(0x100001, False, pid)
        if h: k.TerminateProcess(h, 1); k.WaitForSingleObject(h, 3000); k.CloseHandle(h)


def chiudi(attesa=15):
    """l'installer: chiude SCN per bene, come la X della finestra; quello che non risponde piu' lo ferma.
    0 = chiuso, 1 = non si chiude, 2 = sta scansionando (non si tocca)"""
    import urllib.request
    p = _aperte()
    for _ in range(4):                                  # occupatissimo non e' bloccato: gli si da' tempo di rispondere
        if not any(b is None for _p, b in p): break
        p = _aperte(5)
    if any(b for _p, b in p): return 2
    for x, b in p:
        if b is None: continue
        try: urllib.request.urlopen(urllib.request.Request(f'http://127.0.0.1:{x}/api/quit', data=b'{}', headers={'Content-Type': 'application/json'}, method='POST'), timeout=3).read()
        except OSError: pass
    fermo = bool(p) and all(b is None for _p, b in p); t0 = time.time()
    while _processi() and time.time() - t0 < (3 if fermo or not p else attesa): time.sleep(0.5)
    r = _processi()
    if r: _ferma(r); time.sleep(0.5)
    return 1 if _processi() else 0


if __name__ == '__main__' and sys.argv[1:2] == ['--chiudi']: sys.exit(chiudi())
if __name__ == '__main__' and sys.argv[1:2] == ['--aperto']: sys.exit(10 if _processi() or _aperte() else 0)
