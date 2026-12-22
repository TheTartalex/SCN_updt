"""SCN - (5.32) FOLDER: le foto finite anche con i nomi, le sottocartelle e i formati scelti da chi usa SCN.

L'archivio resta quello di sempre (cut/CS_0001.png: serve a SCN per abbinare i retri, rifare i tagli, le persone). Qui si
tengono allineate delle COPIE, nella cartella scelta:
  - i nomi e le sottocartelle vengono da un modello con parti fra graffe: {number} {date} {place}... (vedi PARTI);
  - la foto nel formato scelto nella finestra principale e, volendo, altre copie della stessa foto: ognuna col suo formato, bit,
    risoluzione e sottocartella (il TIFF a 48 bit e 1200 dpi, e un JPG a 300 dpi dentro "jpg");
  - retri accanto, in una sottocartella loro o niente; una seconda copia di sicurezza;
  - un indice per cartella dice quali file ha fatto SCN: gli altri non si toccano mai, e una copia cambiata da te non si
    sovrascrive e non si cancella (la nuova si chiama "nome (2)");
  - si copia davvero (niente collegamenti): modificare una copia non cambia l'originale.
Spento (cosi' nasce): resta tutto com'era, compresa la copia nel formato scelto in 'export' (core.sync_exports)."""
import os, re, json, time, shutil, threading, traceback
import layout as LY

DEF = {'attivo': False, 'dest': '', 'nome': '{number} - {text}', 'sotto': '', 'copie': [], 'retri': 'accanto',
       'parola_retro': '', 'vuoto': '', 'titoli': [], 'ultima': 0, 'auto': True, 'apri': False, 'togli': False, 'sicurezza': ''}
PARTI = ('number', 'n', 'text', 'date', 'year', 'decade', 'place', 'person', 'people', 'title', 'scan_date', 'scan_year', 'scan_month', 'scan_day', 'kind', 'roll')
PAROLE = {'en': ('back', 'To sort', 'Prints', 'Film'), 'it': ('retro', 'Da sistemare', 'Stampe', 'Pellicola'), 'fr': ('dos', 'À trier', 'Tirages', 'Films'),
          'es': ('reverso', 'Por ordenar', 'Copias', 'Película'), 'de': ('Rückseite', 'Zu sortieren', 'Abzüge', 'Film')}
FORMATI = {'png': '.png', 'tiff': '.tif', 'jpeg': '.jpg', 'jxl': '.jxl'}
STATO = {'fase': '', 'fatti': 0, 'totale': 0, 'ultimo': '', 'errore': ''}
OCCUPATO = lambda: False
AVVISA = lambda: None
_L = threading.RLock(); _GIRO = threading.Lock(); _SV = threading.Event(); _MEM = {}


def _core():
    import core
    return core


def _tec(n):
    c = _core(); d = LY.path(c.OUT, 'tech')
    return os.path.join(d, n if LY.active() == 'en' else '_' + n)


def _leggi_json(p, alt):
    try:
        with open(p, encoding='utf-8') as fh: return json.load(fh)
    except (OSError, ValueError): return alt


def _scrivi_json(p, x):
    with open(p + '.tmp', 'w', encoding='utf-8') as fh: json.dump(x, fh, ensure_ascii=False)
    os.replace(p + '.tmp', p)


# ---------------------------------------------------------------- impostazioni e cartelle recenti
def leggi():
    import lingua
    c = dict(DEF, **{k: v for k, v in (_leggi_json(_tec('folder.json'), {}) or {}).items() if k in DEF or k == 'parole'})
    w = c.get('parole') if isinstance(c.get('parole'), list) and len(c['parole']) == 4 else list(PAROLE[lingua.attuale()])
    c['parole'] = w; c['parola_retro'] = _pulisci(c['parola_retro']) or w[0]; c['vuoto'] = _pulisci(c['vuoto']) or w[1]
    return c


def controlla(d, vecchio=None):
    """impostazioni arrivate dalla finestra -> impostazioni valide (ValueError con un messaggio inglese)"""
    v = dict(vecchio or leggi())
    for k in ('attivo', 'auto', 'apri', 'togli'):
        if k in d: v[k] = d[k] in (True, 1, 'on', 'true')
    for k in ('nome', 'sotto', 'parola_retro', 'vuoto'):
        if k in d: v[k] = str(d[k]).strip()[:200]
    if d.get('retri') in ('accanto', 'sotto', 'no'): v['retri'] = d['retri']
    if isinstance(d.get('copie'), list):
        v['copie'] = []
        for r in [x for x in d['copie'] if isinstance(x, dict)][:8]:
            f = r.get('fmt') if r.get('fmt') in FORMATI else 'jpeg'
            try: dpi = int(r.get('dpi') or 0)
            except (TypeError, ValueError): dpi = 0
            i = str(r.get('id') or ''); usati = [x['id'] for x in v['copie']]
            if not re.fullmatch(r'c\d{1,6}', i) or i in usati:
                v['ultima'] = max([v['ultima']] + [int(x['id'][1:]) for x in v['copie']]) + 1; i = f"c{v['ultima']}"
            v['copie'].append({'id': i, 'fmt': f, 'bit': 16 if f == 'tiff' and r.get('bit') in (16, '16') else 8, 'dpi': dpi if 50 <= dpi <= 4800 else 0,
                               'cart': str(r.get('cart') or '').strip()[:120]})
    for t in re.findall(r'\{([^{}]*)\}', v['nome'] + v['sotto'] + ''.join(r['cart'] for r in v['copie'])):
        if t not in PARTI: raise ValueError(f'unknown part in the name: {t}')
    if not re.search(r'\{(number|n|text|date|place|person|people|title|scan_date)\}', v['nome']): v['nome'] = (v['nome'] + ' {number}').strip()
    if 'titolo' in d:
        t = _pulisci(str(d['titolo']))[:80]
        if t != titolo_ora(v): v['titoli'] = (v['titoli'] + [[time.strftime('%Y-%m-%dT%H:%M:%S'), t]])[-500:]
    for k in ('dest', 'sicurezza'):
        if k in d: v[k] = _cartella_ok(d[k])
    if v['sicurezza'] and _norm(v['sicurezza']) == _norm(dest(v)): raise ValueError('The safety copy needs a folder of its own.')
    return v


def salva(d):
    with _L:
        v = controlla(d); _scrivi_json(_tec('folder.json'), v)
    if v['attivo']: ricorda(dest(v))
    return v


def _norm(p): return os.path.normcase(os.path.abspath(p))


def _cartella_ok(p):
    p = str(p or '').strip().strip('"')
    if not p: return ''
    p = os.path.expanduser(p)
    if not os.path.isabs(p): raise ValueError('Not a full folder path.')
    c = _core(); p = os.path.abspath(p); q = _norm(p) + os.sep
    for r in (c.HERE, c.DIR_PRONTE, c.DIR_GREZZE, c.DIR_ARRIVO, LY.path(c.OUT, 'documents'), os.path.join(c.OUT, '.scn')):
        if q.startswith(_norm(r) + os.sep): raise ValueError('Choose another folder: this one is used by SCN for its own files.')
    try:
        os.makedirs(p, exist_ok=True)
        t = os.path.join(p, '.scn_prova'); open(t, 'w').close(); os.remove(t)
    except OSError as e: raise ValueError(f'SCN cannot write in that folder: {e}')
    return p


def dest(c=None):
    c = c or leggi()
    return c['dest'] or _core().DIR_EXPORT


def da_aprire():
    """il tasto FOLDER: la cartella di destinazione (accesa) o quella delle foto finite, come sempre"""
    c = leggi(); d = dest(c)
    return d if c['attivo'] and os.path.isdir(d) else _core().DIR_PRONTE


def _rec(): return os.path.join(_core().BASE, 'cartelle_recenti.json')


def recenti():
    c = _core(); out = []
    for p in [da_aprire(), c.DIR_PRONTE] + [x for x in _leggi_json(_rec(), []) if isinstance(x, str)]:
        if _norm(p) not in [_norm(x) for x in out]: out.append(p)
    return out[:10]


def ricorda(p):
    v = [x for x in _leggi_json(_rec(), []) if isinstance(x, str) and _norm(x) != _norm(p)]
    try: _scrivi_json(_rec(), ([p] + v)[:12])
    except OSError: pass


def titolo_ora(c): return c['titoli'][-1][1] if c['titoli'] else ''


# ---------------------------------------------------------------- nomi
_RIS = re.compile(r'^(con|prn|aux|nul|com\d|lpt\d)(\.|$)', re.I)


def _pulisci(x, n=100):
    x = re.sub(r'[<>:"/\\|?*\x00-\x1f]', ' ', str(x or ''))
    x = re.sub(r'\s+', ' ', x).strip(' .')[:n].strip(' .')
    return '_' + x if _RIS.match(x) else x


def componi(modello, dati):
    """'{number} - {place}' + dati -> testo. Le parti senza dato spariscono con il separatore che le precede (o le segue)."""
    def gruppo(m):                                             # "({place})" senza luogo: via anche le parentesi
        ps = re.findall(r'\{([a-z_]+)\}', m.group(0))
        if not ps: return m.group(0)
        x = componi(m.group(0)[1:-1], dati)
        return m.group(0)[0] + x + m.group(0)[-1] if x else ''
    modello = re.sub(r'\([^()]*\)|\[[^\[\]]*\]', gruppo, modello)
    pz = re.split(r'(\{[a-z_]+\})', modello); out = ''; sep = ''; pieno = False
    for p in pz:
        if p.startswith('{') and p.endswith('}'):
            v = _pulisci(dati.get(p[1:-1]), 80)
            if v: out += sep + v; sep = ''; pieno = True
            elif not re.search(r'\w', sep): sep = sep if not out else ''
            else: out += re.sub(r'\W+$', '', sep); sep = ''
        else:
            if sep and not re.search(r'\w', sep) and re.search(r'^\W+$', p or ' '): sep = p or sep
            else: sep += p
    if re.search(r'\w', sep) or sep.strip() in (')', ']'): out += sep
    if not pieno and '{' in modello: return ''
    return _pulisci(re.sub(r'^[\s\-_·,.]+|[\s\-_·,]+$|\(\s*\)|\[\s*\]', '', out), 120)


def percorso(c, d, retro=False, cart=''):
    """-> cartella relativa e nome senza estensione. cart: la sottocartella di una copia in piu', dentro quella della foto"""
    segs = []
    for s in re.split(r'[\\/]+', c['sotto']) + re.split(r'[\\/]+', cart):
        if s.strip(): segs.append(componi(s, d) or _pulisci(c['vuoto']) or '_')
    nome = componi(c['nome'], d) or d['number']
    if retro:
        if c['retri'] == 'sotto': segs.append(_pulisci(c['parola_retro']) or 'back')
        nome = f"{nome} - {_pulisci(c['parola_retro']) or 'back'}"
    return segs, nome


def _persone():
    try:
        import volti
        ix = _leggi_json(LY.path(_core().OUT, 'people_index'), {}); out = {}
        g = ix.get('gruppi') or {}
        for f in (ix.get('facce') or {}).values():
            n = (g.get(f.get('g')) or {}).get('nome')
            q = os.path.splitext(str(f.get('foto')))[0]
            if n and n not in out.setdefault(q, []): out[q].append(n)
        return out
    except Exception: return {}


def _scn(p):
    try: mt = os.path.getmtime(p)
    except OSError: return {}
    if _MEM.get(p, (0,))[0] != mt: _MEM[p] = (mt, _core()._png_scn(p, full=True))
    return _MEM[p][1]


def _dati(c, nome, file, pers, retro='', film=False):
    k = _core(); fd = (_scn(file) or {}).get('fdeep') or {} if not film else {}
    bd = _scn(os.path.join(k.DIR_PRONTE, retro + '.png')) if retro else {}
    luogo, _h, data, come = k.where_when(fd, bd) if (fd or bd) else ('', '', '', '')
    a = k._year(data) if come.startswith('written') else None
    t = k._scan_time(nome) or time.strftime('%Y-%m-%dT%H:%M:%S', time.localtime(os.path.getmtime(file)))
    tit = next((x[1] for x in reversed(c['titoli']) if x[0] <= t), '')
    ps = pers.get(nome) or []; rl = re.match(r'R(\d{4})_', nome) if film else None
    return {'number': nome, 'n': re.sub(r'^\D+', '', nome), 'text': k.label_full(fd, bd) if (fd or bd) else '', 'date': str(data).replace('/', '-'), 'year': str(a or ''),
            'decade': f'{a // 10 * 10}' if a else '', 'place': luogo, 'person': ps[0] if ps else '', 'people': ', '.join(ps[:3]), 'title': tit, 'scan_date': t[:10],
            'scan_year': t[:4], 'scan_month': t[5:7], 'scan_day': t[8:10], 'kind': c['parole'][3 if film else 2], 'roll': 'R' + rl.group(1) if rl else ''}


def foto():
    """[(nome, file, retro, film?)] dell'archivio"""
    k = _core(); out = []; pr = set(os.listdir(k.DIR_PRONTE))
    for f in sorted(pr):
        if re.fullmatch(r'CS_\d{4,}\.png', f):
            n = f[:-4]; r = next((n + s for s in LY.back_suffixes() if n + s + '.png' in pr), '')
            out.append((n, os.path.join(k.DIR_PRONTE, f), r, False))
    if os.path.isdir(k.DIR_PELLICOLA):
        for q, _d, fs in os.walk(k.DIR_PELLICOLA):
            out += [(f[:-4], os.path.join(q, f), '', True) for f in sorted(fs) if re.fullmatch(r'R\d{4}_\d{2,3}\.jpg', f)]
    return out


def _principale():
    k = _core(); p = k.EXPORT.get('formato', 'png')
    return p if p in FORMATI and (p != 'jxl' or k.jxl_available()) else 'png'


def _regole(c, fm, film):
    """la foto stessa ('p', nel formato della finestra principale) e le copie in piu' -> [(id, formato, bit, dpi, sottocartella)]"""
    k = _core(); fm = ('tiff' if fm == 'tiff' else 'jpeg') if film else fm
    return [('p', fm, 16, 0, '')] + [(r['id'], r['fmt'], r['bit'], r['dpi'], r['cart']) for r in c['copie'] if r['fmt'] != 'jxl' or k.jxl_available()]


def piano(c, ix=None):
    """{chiave: (sorgente, come farla, segmenti, nome, estensione)}, nell'ordine dell'archivio. Una foto gia' consegnata tiene il formato
    che aveva: cambiare quello della finestra principale vale per le prossime"""
    out = {}; pers = _persone(); k = _core(); ora = _principale()
    for n, file, retro, film in foto():
        try: d = _dati(c, n, file, pers, retro, film)
        except OSError: continue
        for nm, src, dietro in [(n, file, False)] + ([(retro, os.path.join(k.DIR_PRONTE, retro + '.png'), True)] if retro and c['retri'] != 'no' else []):
            for i, fm, bit, dpi, cart in _regole(c, ((ix or {}).get(f'{nm}|p') or {}).get('fm') or ora, film):
                segs, nome = percorso(c, d, dietro, cart)
                if film and fm != 'jpeg' and not os.path.exists(src[:-4] + '.tif') and fm == 'tiff': fm = 'jpeg'
                out[f'{nm}|{i}'] = (src, (fm, bit, dpi, film), segs, nome, FORMATI[fm])
    return out


# ---------------------------------------------------------------- le copie
def _nostra(p, r):
    """il file e' ancora quello scritto da SCN?"""
    try: st = os.stat(p)
    except OSError: return False
    return [st.st_size, int(st.st_mtime)] == r.get('st')


def _vuote(cart, radice):
    """toglie le sottocartelle rimaste vuote (solo quelle vuote), mai la radice"""
    while _norm(cart).startswith(_norm(radice) + os.sep):
        try: os.rmdir(cart)
        except OSError: return
        cart = os.path.dirname(cart)


def allinea(c, radice, ix, fermo=lambda: False):
    """porta la cartella a corrispondere al piano. ix = indice di quella cartella {chiave: {file, key, st}} -> nuove foto copiate"""
    k = _core(); pl = piano(c, ix); nuove = []; os.makedirs(radice, exist_ok=True)
    # 1) il nome di ognuna: chi l'ha gia' (anche col "(2)") lo tiene, poi le altre in ordine
    base = {q: '/'.join(s + [nm]) for q, (_f, _fm, s, nm, _e) in pl.items()}
    preso = {}; meta = {}
    for q, b in base.items():
        r = ix.get(q); e = pl[q][4]
        if r and r['file'].endswith(e) and re.fullmatch(re.escape(b) + r'( \(\d+\))?', r['file'][:-len(e)]) and r['file'].lower() not in preso:
            meta[q] = r['file']; preso[r['file'].lower()] = q
    # una copia tolta e poi rimessa uguale: il file che c'e' gia' torna suo
    orfane = {r['file'].lower(): q for q, r in ix.items() if q not in pl}
    for q, b in base.items():
        o = orfane.pop((b + pl[q][4]).lower(), None) if q not in ix else None
        if o and o.split('|')[0] == q.split('|')[0]: ix[q] = ix.pop(o); meta[q] = ix[q]['file']; preso[ix[q]['file'].lower()] = q
    suoi = {r['file'].lower() for r in ix.values()}
    for q, b in base.items():
        if q in meta: continue
        e = pl[q][4]; i = 1; f = b + e
        while f.lower() in preso or (os.path.exists(os.path.join(radice, *f.split('/'))) and f.lower() not in suoi): i += 1; f = f'{b} ({i}){e}'
        meta[q] = f; preso[f.lower()] = q
    STATO.update(fatti=0, totale=len(pl))
    # 2) le rinominate: prima tutte su un nome provvisorio (due foto possono scambiarsi il nome), poi su quello giusto
    mosse = []
    for q, f in meta.items():
        r = ix.get(q)
        if r and r['file'] != f:
            p = os.path.join(radice, *r['file'].split('/'))
            if _nostra(p, r):
                t = p + '.scn-tmp'; os.replace(p, t); mosse.append((q, t, p))
            else: ix.pop(q)                                    # spostata, cancellata o cambiata da te: resta tua
    for q, t, p in mosse:
        v = os.path.join(radice, *meta[q].split('/')); os.makedirs(os.path.dirname(v), exist_ok=True)
        if os.path.exists(v) and not any(_norm(v) == _norm(x[2]) for x in mosse): os.replace(t, p); continue
        os.replace(t, v); ix[q]['file'] = meta[q]; _vuote(os.path.dirname(p), radice)
    # 3) le nuove e quelle cambiate
    for q, (src, come, _s, _n, e) in pl.items():
        if fermo(): break
        STATO['fatti'] += 1
        try: mt = os.path.getmtime(src)
        except OSError: continue
        if time.time() - mt < 2: _SV.set(); continue           # appena scritta (o ancora in scrittura): al giro dopo
        n0 = q.split('|')[0]; bk = ''
        if not come[3] and come[0] != 'png' and not LY.is_back(n0):                          # il fronte prende data e testo dal suo retro
            b = next((x for x in (os.path.join(k.DIR_PRONTE, n0 + s + '.png') for s in LY.back_suffixes()) if os.path.exists(x)), '')
            bk = f'{os.path.getmtime(b):.0f}' if b else ''
        key = f'{mt:.0f}|{bk}|{come[0]}|{come[1]}|{come[2]}'; r = ix.get(q); v = os.path.join(radice, *meta[q].split('/'))
        if r and r['key'] == key and os.path.exists(v): continue
        if r and os.path.exists(v) and not _nostra(v, r):       # l'hai modificata: la nuova accanto
            b = meta[q][:-len(e)]; i = 2
            while f'{b} ({i}){e}'.lower() in preso or os.path.exists(os.path.join(radice, *f'{b} ({i}){e}'.split('/'))): i += 1
            meta[q] = f'{b} ({i}){e}'; preso[meta[q].lower()] = q; v = os.path.join(radice, *meta[q].split('/'))
        try:
            os.makedirs(os.path.dirname(v), exist_ok=True)
            if come[3]: k.export_film(src, v, come[0], come[1])
            elif come[0] != 'png' or come[2]: k.export_file(src, v, *come[:3])
            else:
                shutil.copyfile(src, v + '.scn-tmp'); os.replace(v + '.scn-tmp', v)
            st = os.stat(v); ix[q] = {'file': meta[q], 'key': key, 'fm': come[0], 'st': [st.st_size, int(st.st_mtime)]}
            if not r and n0 not in nuove: nuove.append(n0)
        except Exception as x:
            STATO['errore'] = str(x)[:200]; k.log_line(f'copie: {q}: ' + traceback.format_exc()[-300:])
            if isinstance(x, OSError) and x.errno == 28: break  # disco pieno
        if STATO['fatti'] % 5 == 0: AVVISA()
    # 4) quelle che non servono piu': i retri tolti si', le foto sparite dall'archivio solo se richiesto. I file di una copia tolta
    #    dalle impostazioni restano dove sono (SCN smette solo di farne di nuovi)
    vive = {n for n, *_ in foto()}
    for q in [x for x in ix if x not in pl]:
        n0 = LY.front_of(q.split('|')[0])
        if (n0 not in vive and not c['togli']) or (n0 in vive and not (LY.is_back(q.split('|')[0]) and c['retri'] == 'no')): continue
        p = os.path.join(radice, *ix[q]['file'].split('/'))
        if _nostra(p, ix[q]):
            try: os.remove(p); _vuote(os.path.dirname(p), radice)
            except OSError: continue
        ix.pop(q)
    return nuove


def giro(manuale=False):
    """un allineamento completo (cartella + copia di sicurezza)"""
    c = leggi()
    if not c['attivo'] or not (manuale or c['auto']): return []
    k = _core(); tutte = []
    with _GIRO:
        STATO.update(fase='copio', errore=''); AVVISA()
        try:
            tutto = _leggi_json(_tec('folder_index.json'), {})
            for r in [dest(c)] + ([c['sicurezza']] if c['sicurezza'] else []):
                if r != k.DIR_EXPORT and not os.path.isdir(r): STATO['errore'] = 'folder not found (disk not connected?): ' + r; continue
                ix = tutto.setdefault(_norm(r), {})
                try: n = allinea(c, r, ix, OCCUPATO)
                finally: _scrivi_json(_tec('folder_index.json'), tutto)
                if r == dest(c): tutte = n
            if tutte: k.log_line(f'copie: {len(tutte)} foto nuove in {dest(c)}')
        except Exception as x: STATO['errore'] = str(x)[:200]; k.log_line('copie: ' + traceback.format_exc()[-400:])
        finally: STATO.update(fase='', ultimo=time.strftime('%H:%M')); AVVISA()
    return tutte


def sveglia(): _SV.set()


def ciclo():
    """in sottofondo: dopo una scansione (o un cambio) aspetta che sia tutto fermo e allinea"""
    while True:
        _SV.wait(); _SV.clear(); time.sleep(3)
        while OCCUPATO(): time.sleep(1)
        try:
            n = giro(); c = leggi()
            if n and c['apri']: _core().open_path(dest(c))
        except Exception: _core().log_line('copie: ' + traceback.format_exc()[-300:])


def anteprima(c, quante=2):
    """i file delle ultime foto con queste impostazioni: la foto e, sotto, le sue copie"""
    pers = _persone(); out = []; tutte = foto()[-quante:]
    dati = [(_dati(c, n, file, pers, retro, film), film) for n, file, retro, film in tutte] or [(
        {'number': 'CS_0001', 'n': '0001', 'text': '1937 · Berlin', 'date': '1937', 'year': '1937', 'decade': '1930', 'place': 'Berlin', 'person': 'Anna', 'people': 'Anna, Paul',
         'title': titolo_ora(c), 'kind': c['parole'][2], 'roll': '', 'scan_date': time.strftime('%Y-%m-%d'), 'scan_year': time.strftime('%Y'), 'scan_month': time.strftime('%m'), 'scan_day': time.strftime('%d')}, False)]
    for d, film in dati:
        for i, fm, bit, dpi, cart in _regole(c, _principale(), film):
            s, nm = percorso(c, d, False, cart); out.append(('' if i == 'p' else '+ ') + '/'.join(s + [nm]) + FORMATI[fm])
    return out


def info(c=None):
    c = c or leggi(); k = _core()
    return {'cfg': dict({x: y for x, y in c.items() if x not in ('titoli', 'parole', 'ultima')}, titolo=titolo_ora(c)), 'dest': dest(c), 'archivio': k.DIR_PRONTE, 'apre': da_aprire(),
            'recenti': [{'p': p, 'ok': os.path.isdir(p)} for p in recenti()], 'esempi': anteprima(c), 'foto': len(foto()), 'jxl': k.jxl_available(), 'principale': _principale(), 'bit16': bool(k.QUALITY.get('bit16')), 'stato': dict(STATO)}
