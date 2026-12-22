"""SCN - (5.32) la lingua: quella scelta con la bandierina (lingua.txt accanto al programma), se no quella del sistema."""
import os, sys, subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
FILE = os.path.join(HERE, 'lingua.txt')
LINGUE = ('en', 'it', 'fr', 'es', 'de')
_SIS = [None]


def _nota(x):
    x = str(x or '')[:2].lower()
    return x if x in LINGUE else ''


def sistema():
    """la lingua del sistema, '' se SCN non la parla"""
    if _SIS[0] is None:
        x = ''
        try:
            if os.name == 'nt':
                import ctypes, locale
                x = locale.windows_locale.get(ctypes.windll.kernel32.GetUserDefaultUILanguage(), '')
            elif sys.platform == 'darwin':
                r = subprocess.run(['/usr/bin/defaults', 'read', '-g', 'AppleLanguages'], capture_output=True, text=True, timeout=5)
                x = next((y.strip(' ",()') for y in r.stdout.splitlines() if y.strip(' ",()')), '')
            else: x = next((os.environ[k] for k in ('LANGUAGE', 'LC_ALL', 'LC_MESSAGES', 'LANG') if os.environ.get(k)), '')
        except Exception: pass
        _SIS[0] = _nota(x)
    return _SIS[0]


def scelta():
    try:
        with open(FILE, encoding='ascii') as fh: return _nota(fh.read().strip())
    except (OSError, ValueError): return ''


def scegli(x):
    if not _nota(x): return
    with open(FILE, 'w', encoding='ascii') as fh: fh.write(_nota(x))


def attuale(): return scelta() or sistema() or 'en'
