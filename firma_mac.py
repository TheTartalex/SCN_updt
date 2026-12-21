"""SCN per Mac (4.38): la firma "ad hoc" di SCN.app, fatta senza un Mac.

Perche': un'app scaricata da internet SENZA nessuna firma e con uno script come programma di avvio, sui Mac di oggi non
arriva nemmeno all'avviso di Gatekeeper: macOS dice "Impossibile aprire l'applicazione SCN" con il solo OK e in
Privacy e sicurezza non compare "Apri comunque". Un'app con un vero programma di avvio (Mach-O) e la firma ad hoc
completa (il programma + il sigillo di tutti i file dell'app, _CodeSignature/CodeResources) invece segue la strada
normale di Apple per le app non notarizzate: la prima volta "Apple non puo' verificare...", Fine, poi Impostazioni di
Sistema > Privacy e sicurezza > "Apri comunque". Da li' in poi si apre con un doppio clic.
La firma ad hoc non e' la firma di uno sviluppatore Apple (quella costa 99 $/anno e toglie anche l'avviso): dice solo a
macOS che l'app e' intera e non e' stata toccata dopo il pacchetto.

Formato: lo stesso di `codesign -s -` (CodeDirectory SHA-256 versione 0x20400, requisiti vuoti, CMS vuoto) e lo stesso
CodeResources (regole standard di codesign, files + files2).
"""
import hashlib
import plistlib
import re
import struct

PAGE = 4096
CSMAGIC_EMBEDDED_SIGNATURE = 0xfade0cc0
CSMAGIC_CODEDIRECTORY = 0xfade0c02
CSMAGIC_REQUIREMENTS = 0xfade0c01
CSMAGIC_BLOBWRAPPER = 0xfade0b01
CS_ADHOC = 0x2
CS_EXECSEG_MAIN_BINARY = 0x1
LC_SEGMENT_64 = 0x19
LC_CODE_SIGNATURE = 0x1d
MH_MAGIC_64 = 0xfeedfacf
FAT_MAGIC = 0xcafebabe
CPU_ARM64 = 0x0100000c
CPU_X86_64 = 0x01000007

REQUIREMENTS = struct.pack('>III', CSMAGIC_REQUIREMENTS, 12, 0)        # insieme di requisiti vuoto (come codesign -s -)
CMS_VUOTO = struct.pack('>II', CSMAGIC_BLOBWRAPPER, 8)                  # firma CMS vuota (ad hoc)


def _al(x, a):
    return (x + a - 1) // a * a


def _comandi(b):
    """i load command di un Mach-O a 64 bit: [(offset, cmd, cmdsize)]"""
    magic, cpu, sub, ftype, ncmds, sizeofcmds, flags, _r = struct.unpack_from('<IiiIIIII', b, 0)
    assert magic == MH_MAGIC_64, 'non e\' un Mach-O a 64 bit'
    out, off = [], 32
    for _ in range(ncmds):
        cmd, size = struct.unpack_from('<II', b, off)
        out.append((off, cmd, size)); off += size
    return cpu, out


def _segmento(b, off):
    name = b[off + 8:off + 24].rstrip(b'\0').decode()
    vmaddr, vmsize, fileoff, filesize = struct.unpack_from('<QQQQ', b, off + 24)
    return name, vmaddr, vmsize, fileoff, filesize


def code_directory(code, ident, special, text_off, text_size, flags=CS_ADHOC, exec_flags=CS_EXECSEG_MAIN_BINARY):
    """CodeDirectory SHA-256 (versione 0x20400) per i byte `code` (tutto il file fino alla firma).
    special: {slot: hash} (1 Info.plist, 2 requisiti, 3 CodeResources)"""
    nspecial = max(special) if special else 0
    ncode = (len(code) + PAGE - 1) // PAGE
    idb = ident.encode() + b'\0'
    hdr = 88
    ident_off = hdr
    hash_off = hdr + len(idb) + nspecial * 32
    length = hash_off + ncode * 32
    out = bytearray(struct.pack('>IIIIIIIII', CSMAGIC_CODEDIRECTORY, length, 0x20400, flags, hash_off, ident_off,
                                nspecial, ncode, len(code)))
    out += struct.pack('>BBBB', 32, 2, 0, 12)                         # SHA-256, pagine da 4096
    out += struct.pack('>IIII', 0, 0, 0, 0)                           # spare2, scatter, team, spare3
    out += struct.pack('>QQQQ', 0, text_off, text_size, exec_flags)   # codeLimit64, execSeg base/limit/flags
    assert len(out) == hdr
    out += idb
    for s in range(nspecial, 0, -1):                                  # slot speciali: -n ... -1 prima degli hash del codice
        out += special.get(s, b'\0' * 32)
    for i in range(ncode):
        out += hashlib.sha256(code[i * PAGE:(i + 1) * PAGE]).digest()
    assert len(out) == length
    return bytes(out)


def _superblob(blobs):
    """blobs: [(tipo, bytes)]"""
    n = len(blobs)
    off = 12 + 8 * n
    idx, data = b'', b''
    for t, bl in blobs:
        idx += struct.pack('>II', t, off + len(data)); data += bl
    return struct.pack('>III', CSMAGIC_EMBEDDED_SIGNATURE, 12 + 8 * n + len(data), n) + idx + data


def firma_slice(b, ident, special):
    """rifirma un Mach-O a 64 bit che ha gia' il posto per la firma (LC_CODE_SIGNATURE, come lo fa il linker)."""
    b = bytearray(b)
    cpu, cmds = _comandi(b)
    cs = [o for o, c, s in cmds if c == LC_CODE_SIGNATURE]
    assert cs, 'manca LC_CODE_SIGNATURE: va linkato con -adhoc_codesign'
    cso = cs[0]
    dataoff, _ds = struct.unpack_from('<II', b, cso + 8)
    text = le = None
    for o, c, s in cmds:
        if c == LC_SEGMENT_64:
            nm = _segmento(b, o)[0]
            if nm == '__TEXT': text = o
            if nm == '__LINKEDIT': le = o
    _n, _va, _vs, t_off, t_size = _segmento(b, text)
    # grandezza della firma nuova: si calcola con un primo giro, poi si scrivono i comandi e si fa quello vero
    ncode = (dataoff + PAGE - 1) // PAGE
    nspecial = max(special) if special else 0
    cd_len = 88 + len(ident) + 1 + (nspecial + ncode) * 32
    sig_len = _al(12 + 8 * 3 + cd_len + len(REQUIREMENTS) + len(CMS_VUOTO), 16)
    struct.pack_into('<II', b, cso + 8, dataoff, sig_len)
    _n, l_va, l_vs, l_off, l_fs = _segmento(b, le)
    l_fs = dataoff + sig_len - l_off
    l_vs = _al(l_fs, 16384 if cpu == CPU_ARM64 else 4096)
    struct.pack_into('<QQ', b, le + 24 + 8, l_vs, l_off)
    struct.pack_into('<Q', b, le + 24 + 24, l_fs)
    code = bytes(b[:dataoff])
    req = REQUIREMENTS
    sp = dict(special); sp[2] = hashlib.sha256(req).digest()
    cd = code_directory(code, ident, sp, t_off, t_size)
    sb = _superblob([(0, cd), (2, req), (0x10000, CMS_VUOTO)])
    assert len(sb) <= sig_len
    return code + sb + b'\0' * (sig_len - len(sb))


def fat(slices):
    """slices: [bytes] -> Mach-O universale (allineamento 2^14)"""
    n = len(slices)
    off = _al(8 + 20 * n, 16384)
    hdr = struct.pack('>II', FAT_MAGIC, n)
    body = b''
    pos = off
    parts = []
    for s in slices:
        cpu, sub = struct.unpack_from('<ii', s, 4)
        hdr += struct.pack('>iiIII', cpu, sub, pos, len(s), 14)
        parts.append((pos, s)); pos = _al(pos + len(s), 16384)
    out = bytearray(hdr + b'\0' * (off - len(hdr)))
    for p, s in parts:
        out += b'\0' * (p - len(out)); out += s
    return bytes(out)


def thin(b):
    """Mach-O universale -> [slice]"""
    magic, n = struct.unpack_from('>II', b, 0)
    if magic != FAT_MAGIC: return [b]
    out = []
    for i in range(n):
        cpu, sub, off, size, al = struct.unpack_from('>iiIII', b, 8 + 20 * i)
        out.append(b[off:off + size])
    return out


# ---- il sigillo dei file dell'app (Contents/_CodeSignature/CodeResources), regole standard di codesign
RULES = {
    '^Resources/': True,
    '^Resources/.*\\.lproj/': {'optional': True, 'weight': 1000.0},
    '^Resources/.*\\.lproj/locversion.plist$': {'omit': True, 'weight': 1100.0},
    '^Resources/Base\\.lproj/': {'weight': 1010.0},
    '^version.plist$': True,
}
RULES2 = {
    '.*\\.dSYM($|/)': {'weight': 11.0},
    '^(.*/)?\\.DS_Store$': {'omit': True, 'weight': 2000.0},
    '^(Frameworks|SharedFrameworks|PlugIns|Plug-ins|XPCServices|Helpers|MacOS|Library/(Automator|Spotlight|LoginItems))/':
        {'nested': True, 'weight': 10.0},
    '^.*': True,
    '^.*\\.lproj/': {'optional': True, 'weight': 1000.0},
    '^.*\\.lproj/locversion.plist$': {'omit': True, 'weight': 1100.0},
    '^Base\\.lproj/': {'weight': 1010.0},
    '^Info\\.plist$': {'omit': True, 'weight': 20.0},
    '^PkgInfo$': {'omit': True, 'weight': 20.0},
    '^[^/]+$': {'nested': True, 'weight': 10.0},
    '^embedded\\.provisionprofile$': {'weight': 20.0},
    '^version\\.plist$': {'weight': 20.0},
}


def _regola(rules, path):
    best, bw = None, -1.0
    for pat, r in rules.items():
        if re.search(pat, path):
            w = r.get('weight', 1.0) if isinstance(r, dict) else 1.0
            if w > bw: best, bw = r, w
    return best


def code_resources(files):
    """files: {percorso relativo a Contents/: (sha1, sha256)} (senza Info.plist, MacOS/<programma>, _CodeSignature)"""
    f1, f2 = {}, {}
    for p in sorted(files):
        h1, h2 = files[p]
        r = _regola(RULES, p)
        if r is not None and not (isinstance(r, dict) and r.get('omit')):
            f1[p] = {'hash': h1, 'optional': True} if isinstance(r, dict) and r.get('optional') else h1
        r = _regola(RULES2, p)
        if r is None or (isinstance(r, dict) and r.get('omit')): continue
        if isinstance(r, dict) and r.get('nested'):
            raise ValueError(f'{p}: in questa cartella vanno solo programmi firmati (nested code)')
        e = {'hash2': h2}
        if isinstance(r, dict) and r.get('optional'): e['optional'] = True
        f2[p] = e
    return plistlib.dumps({'files': f1, 'files2': f2, 'rules': RULES, 'rules2': RULES2}, fmt=plistlib.FMT_XML)


def firma_app(lanciatore, info_plist, files, ident):
    """lanciatore: il Mach-O (universale) con il posto per la firma; info_plist: bytes; files: come code_resources.
    -> (programma firmato, CodeResources)"""
    cr = code_resources(files)
    special = {1: hashlib.sha256(info_plist).digest(), 3: hashlib.sha256(cr).digest()}
    sl = [firma_slice(s, ident, special) for s in thin(lanciatore)]
    return (fat(sl) if len(sl) > 1 else sl[0]), cr


def hash_file(data):
    return hashlib.sha1(data).digest(), hashlib.sha256(data).digest()
