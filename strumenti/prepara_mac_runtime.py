# -*- coding: utf-8 -*-
r"""(4.21) Prepara il Python di SCN per Mac, da mettere DENTRO SCN.app: cosi' l'app parte subito, senza installare
niente al primo avvio (prima scaricava Python e librerie la prima volta: minuti con l'icona "non risponde").

Uno per tipo di Mac:  _build/mac_runtime/python-arm64   (Apple Silicon: M1, M2, M3, M4...)
                      _build/mac_runtime/python-x86_64  (Intel)
Python: python-build-standalone (lo stesso di uv), versione e impronta fisse. Librerie: le stesse del pacchetto Windows,
prese da pip gia' compilate per macOS 14 (le installa pip con --platform: funziona anche da Windows o da Linux).

Uso:  python strumenti/prepara_mac_runtime.py      (poi: python crea_pacchetto.py --mac)
"""
import hashlib, io, os, shutil, subprocess, sys, tarfile, tempfile, urllib.request

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.environ.get('SCN_MAC_RT') or os.path.join(HERE, '_build', 'mac_runtime')   # non in _pacchetto: li' solo gli zip
TAG, VER = '20261026', '3.13.18'
PBS = {   # install_only_stripped: senza simboli di debug (meta' peso)
    'arm64':  ('aarch64-apple-darwin', '8392b6ea51d94391befb2c31ebe75463f045d0b69dfcf5e1bb3234e1f5fa3405', 'macosx_14_0_arm64'),
    'x86_64': ('x86_64-apple-darwin',  '7412c19d896c99431b74a18a5643e110449a7f9590fbab179c3e5ab27b9aa9e3', 'macosx_14_0_x86_64'),
}
LIBS = ['numpy==2.5.5', 'opencv-python-headless==5.0.0.93', 'Pillow==13.0.0', 'onnxruntime', 'pywebview==6.2.1',
        # pywebview su Mac (pip da un altro sistema non le vede da solo: sono legate a "sys_platform == darwin")
        'pyobjc-core', 'pyobjc-framework-Cocoa', 'pyobjc-framework-Quartz', 'pyobjc-framework-WebKit',
        'pyobjc-framework-Security', 'pyobjc-framework-UniformTypeIdentifiers',
        'pyobjc-framework-ImageCaptureCore',      # scanner visti da Acquisizione Immagine
        'rawpy', 'zeroconf', 'zstandard', 'pyusb', 'rapidocr', 'certifi']
PURE = ['proxy_tools']                            # solo sorgente (puro Python): se ne fa la ruota qui
VIA = ['include', 'share', 'lib/pkgconfig', 'lib/python3.13/test', 'lib/python3.13/idlelib', 'lib/python3.13/turtledemo',
       'lib/python3.13/ensurepip', 'lib/python3.13/site-packages/bin']


def scarica(url, sha):
    print('  scarico', url.rsplit('/', 1)[1], flush=True)
    data = urllib.request.urlopen(url, timeout=300).read()
    if hashlib.sha256(data).hexdigest() != sha: raise SystemExit('download danneggiato: ' + url)
    return data


def main():
    py = sys.executable
    tmp = tempfile.mkdtemp(prefix='scn_macrt_')
    try:
        subprocess.check_call([py, '-m', 'pip', 'wheel', '-q', '--no-deps', '-w', os.path.join(tmp, 'w')] + PURE)
        solo = [a for a in sys.argv[1:] if a in PBS]           # es. "arm64": uno solo (per stare nei tempi)
        for arch, (triple, sha, plat) in PBS.items():
            if solo and arch not in solo: continue
            dest = os.path.join(OUT, 'python-' + arch)
            print('==', arch, '->', dest, flush=True)
            shutil.rmtree(dest, ignore_errors=True)
            url = f'https://github.com/astral-sh/python-build-standalone/releases/download/{TAG}/cpython-{VER}%2B{TAG}-{triple}-install_only_stripped.tar.gz'
            x = os.path.join(tmp, arch); os.makedirs(x)
            with tarfile.open(fileobj=io.BytesIO(scarica(url, sha))) as t:
                for m in t.getmembers():                  # i collegamenti simbolici non servono (e su Windows non si fanno)
                    if m.issym() or m.islnk(): continue
                    t.extract(m, x, filter='data') if hasattr(tarfile, 'data_filter') else t.extract(m, x)
            shutil.move(os.path.join(x, 'python'), dest)
            sp = os.path.join(dest, 'lib', 'python3.13', 'site-packages')
            subprocess.check_call([py, '-m', 'pip', 'install', '-q', '--disable-pip-version-check', '--no-compile', '--upgrade',
                                   '--target', sp, '--platform', plat, '--python-version', '3.13', '--implementation', 'cp',
                                   '--only-binary=:all:', '--find-links', os.path.join(tmp, 'w')] + LIBS)
            for v in VIA: shutil.rmtree(os.path.join(dest, *v.split('/')), ignore_errors=True)
            for f in os.listdir(os.path.join(dest, 'bin')):   # resta solo l'interprete
                if f != 'python3.13': os.remove(os.path.join(dest, 'bin', f))
            for base, dirs, files in os.walk(dest):
                for d in [d for d in dirs if d == '__pycache__']: shutil.rmtree(os.path.join(base, d)); dirs.remove(d)
            n = sum(len(f) for _, _, f in os.walk(dest)); mb = sum(os.path.getsize(os.path.join(b, f)) for b, _, fs in os.walk(dest) for f in fs) / 1e6
            print(f'   pronto: {n} file, {mb:.0f} MB', flush=True)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print('PRONTO: ora python crea_pacchetto.py --mac')


if __name__ == '__main__':
    main()
