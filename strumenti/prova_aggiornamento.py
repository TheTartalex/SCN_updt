"""Prova dell'aggiornamento automatico SENZA pubblicare niente: una Release finta, su questo computer.

Dal programma installato (Windows, Linux o l'app del Mac) fa lo zip di una versione finta, uguale a quella che c'e' ma col
numero piu' alto; poi risponde al posto di GitHub su 127.0.0.1 e apre SCN dicendogli di chiedere li'. Da avviare col Python
di SCN, a SCN chiuso:
  Windows   programma\\python\\python.exe programma\\strumenti\\prova_aggiornamento.py
  Linux     programma/.venv/bin/python programma/strumenti/prova_aggiornamento.py     (o .python/bin/python3)
  Mac       /Applications/SCN.app/Contents/Resources/python-arm64/bin/python3.13 ~/SCN/strumenti/prova_aggiornamento.py
Opzioni: --rotta (la versione finta non si carica: deve tornare quella di prima) · --impronta (SHA-256 sbagliato: non deve
installare). Alla fine SCN dice di essere la versione finta: per tornare a quella vera si scompatta il suo zip sopra."""
import os, re, sys, json, time, hashlib, shutil, tarfile, tempfile, threading, subprocess, zipfile, http.server

PROG = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROG)
import aggiorna

SALTA = {'__pycache__', '.aggiorna', '.venv', '.python', '.cache', '.finestra_wv', 'SCANS', 'SCANSIONI', 'modelli', 'sane', 'sane_extra', 'py32'}


def nuova(t, v, rotta):
    t = re.sub(r"^VERSION = '[^']+'", f"VERSION = '{v}'", t, flags=re.M)
    return t + ('\ndef rotta(:\n' if rotta else '')


def del_programma(prog):
    """i file del programma, senza archivio, impostazioni e registri"""
    for d, dd, ff in os.walk(prog):
        dd[:] = [x for x in dd if x not in SALTA]
        for f in ff:
            if f.endswith(('.pyc', '.log', '.jsonl')) or f in ('log.txt', 'log_vecchio.txt', 'stato.json', 'condivisione.json', '.in_corso', 'cartella_archivio.txt'): continue
            yield os.path.join(d, f), os.path.relpath(os.path.join(d, f), prog).replace(os.sep, '/')


def main():
    p = aggiorna.posto()
    if not p: sys.exit('Questo SCN non viene da un pacchetto: la prova va fatta su SCN installato.')
    male = aggiorna.puo(p)
    if male: sys.exit(male)
    ora = aggiorna.versione_di(PROG); a, b = (aggiorna.vtuple(ora) + (0,))[:2]; v = f'{a}.{b + 1}'; rotta = '--rotta' in sys.argv
    tmp = tempfile.mkdtemp(prefix='scn_prova_'); nome = f'SCN_{v}_{p["tipo"]}.zip'; zp = os.path.join(tmp, nome)
    print(f'SCN {ora} in {p["radice"]}\nPreparo la versione finta {v} (qualche minuto)...', flush=True)
    with zipfile.ZipFile(zp, 'w', zipfile.ZIP_STORED) as z:
        def metti(src, n):
            if n.endswith('programma/server.py'):
                i = zipfile.ZipInfo(n, time.localtime()[:6]); i.external_attr = 0o644 << 16
                with open(src, encoding='utf-8') as fh: z.writestr(i, nuova(fh.read(), v, rotta))
            else: z.write(src, n)
        if p['tipo'] == 'mac':
            app = os.path.join(tmp, 'SCN.app'); subprocess.run(['/usr/bin/ditto', p['radice'], app], check=True)
            scn = os.path.join(app, 'Contents', 'Resources', 'scn')
            for src, n in del_programma(PROG):
                if n.split('/')[0] in ('strumenti',) or n == '.versione': continue
                os.makedirs(os.path.dirname(os.path.join(scn, n)), exist_ok=True); shutil.copy2(src, os.path.join(scn, n))
            with open(os.path.join(scn, 'server.py'), encoding='utf-8') as fh: t = fh.read()
            with open(os.path.join(scn, 'server.py'), 'w', encoding='utf-8') as fh: fh.write(nuova(t, v, rotta))
            with open(os.path.join(scn, '.versione'), 'w') as fh: fh.write(f'{v} {time.strftime("%Y%m%d%H%M%S")}\n')
            cmd = os.path.join(tmp, 'Install SCN.command')
            with open(cmd, 'wb') as fh:
                fh.write(b'#!/bin/bash\nexit 0\n' + aggiorna.MARCA_MAC)
                with tarfile.open(fileobj=fh, mode='w|gz', compresslevel=1) as tg: tg.add(app, 'SCN.app')
            z.write(cmd, 'SCN/Install SCN.command'); shutil.rmtree(app)
        else:
            capo = 'SCN.exe' if p['tipo'] == 'win64' else 'SCN.sh'
            metti(os.path.join(p['radice'], capo), 'SCN/' + capo)
            for src, n in del_programma(PROG): metti(src, 'SCN/programma/' + n)
    h = hashlib.sha256()
    with open(zp, 'rb') as fh:
        for x in iter(lambda: fh.read(1 << 22), b''): h.update(x)
    sha = '0' * 64 if '--impronta' in sys.argv else h.hexdigest()

    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a): pass

        def do_GET(self):
            u = f'http://127.0.0.1:{srv.server_port}'
            if self.path == '/' + nome:
                print('SCN scarica la versione finta', flush=True)
                self.send_response(200); self.send_header('Content-Length', str(os.path.getsize(zp))); self.end_headers()
                with open(zp, 'rb') as fh: shutil.copyfileobj(fh, self.wfile, 1 << 20)
                return
            b = json.dumps({'tag_name': 'v' + v, 'html_url': u, 'assets': [{'name': nome, 'size': os.path.getsize(zp), 'digest': 'sha256:' + sha,
                                                                         'browser_download_url': f'{u}/{nome}'}]}).encode()
            self.send_response(200); self.send_header('Content-Length', str(len(b))); self.end_headers(); self.wfile.write(b)
    srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    env = dict(os.environ, SCN_UPDATE_API=f'http://127.0.0.1:{srv.server_port}/release')
    for k in ('PYTHONHOME', 'PYTHONPATH'): env.pop(k, None)
    if p['tipo'] == 'win64': c = [os.path.join(p['radice'], 'SCN.exe')]
    elif p['tipo'] == 'mac': c = [os.path.join(p['radice'], 'Contents', 'MacOS', 'SCN')]     # non "open": perderebbe l'indirizzo finto
    else: c = ['/bin/sh', os.path.join(p['radice'], 'SCN.sh')]
    print(f'\nApro SCN. In SCANNER > updates scegli BY ITSELF: scarica la {v} da qui.\n'
          'Poi chiudi SCN e riaprilo, oppure premi RESTART AND UPDATE.\nQuando hai finito: INVIO in questa finestra.', flush=True)
    subprocess.Popen(c, env=env, cwd=os.path.expanduser('~'), start_new_session=os.name != 'nt')
    try: input()
    except (EOFError, KeyboardInterrupt): pass
    srv.shutdown(); shutil.rmtree(tmp, ignore_errors=True)
    print('SCN adesso e\' la versione', aggiorna.versione_di(PROG if p['tipo'] != 'mac' else os.path.join(p['radice'], 'Contents', 'Resources', 'scn')))


if __name__ == '__main__': main()
