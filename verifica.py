"""SCN - (5.31) download controllati.

Tutto quello che SCN scarica da internet (il Python a 32 bit per il TWAIN, la rete del verso, i modelli delle persone,
llama.cpp e i lettori) passa da qui:
  - si scarica accanto (file.part) e il file vero compare solo quando e' finito: un download interrotto non viene mai
    preso per buono;
  - si confrontano i byte arrivati con quelli annunciati dal server (Content-Length) e con la misura attesa;
  - si confronta l'impronta SHA-256 con quella scritta qui sotto (PINS): un file diverso da quello provato da noi, anche
    se l'autore lo cambia sul suo sito, non viene usato;
  - un file gia' sul disco si controlla una volta sola (l'esito resta in un piccolo registro accanto) e se e' a meta'
    o diverso si toglie, cosi' alla volta dopo si riscarica.
Le impronte sono quelle dei file alle versioni fisse che SCN usa (tag di llama.cpp, commit dei modelli)."""
import os, json, time, hashlib, urllib.request

UA = 'SCN-scanner'

# nome del file -> (byte, sha256). Stessi file, stesse versioni degli indirizzi nel codice.
PINS = {
    # Python a 32 bit (embeddable) per il ponte TWAIN, python.org
    'python-3.12.8-embed-win32.zip': (9933069, 'c9500db942a6d4f08248d2c47cb2800dc3737963f2ee8a4db340ae998346a380'),
    'pytwain-2.3.0.tar.gz': (29049, 'c64a181369577ad600929ad64cb6ad702ec41fd8cf9886d785e3b87516e7b369'),
    # rete del verso (opencv_zoo, commit fisso)
    'image_classification_ppresnet50_2022jan.onnx': (102567035, 'ad5486b0de6c2171ea4d28c734c2fb7c5f64fcdbd97180a0ef515cf4b766a405'),
    # PEOPLE (opencv_zoo su Hugging Face, commit fissi)
    'face_detection_yunet_2023mar.onnx': (232589, '8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4'),
    'face_recognition_sface_2021dec.onnx': (38696353, '0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79'),
    # lettori (Hugging Face, commit fissi)
    'Qwen3.5-9B-UD-Q4_K_XL.gguf': (5966095584, '6f5d30666c2d8ae16a306e616d95341dcf3cc46810df84d7e6f5a7d1e4c1b293'),
    'mmproj-BF16.gguf': (921705024, '853698ce7aa6c7ba732478bad280240969ddf7b0fcbf93900046f63903a83383'),
    'glm-ocr-ocr-ita-v8-native-3ep-clean-q8_0.gguf': (718935776, '95c6a7b7f318293c4a5276a5dab773d0ef55d49ad357e24f89f9d4a701a5be8a'),
    'glm-ocr-base-mmproj-q8_0.gguf': (484403520, '2f83f69e7e5268474c8e257606ace1c1c28ff3546e1308a63fb15d3dc2ebf459'),
    'olmOCR-2-7B-1025-Q4_K_M.gguf': (4683072032, '821ed0a31450d7d265bcc05519a28ebb43eb3cd2738ca543fa11b78f35153e25'),
    'mmproj-olmOCR-2-7B-1025-F16.gguf': (1354162944, 'fe90b9db826810aa37a17b53bd575ee15a9947e9075d73a8f68e284a38ab5eb4'),
    'text-q8_0.gguf': (639443296, '94c54222e13e26a94a653fa157d329960e5783286cb198ac4e809fef59a2d681'),
    'mmproj-bf16.gguf': (828905408, '419421b9b894e7794e856087f729f7243ddbb3729db25dacda30525be60f545d'),
    'PaddleOCR-VL-1.6-GGUF.gguf': (935769056, 'f3ae46ec885050acf4b3d31944431e1fd90d50664fb09126af4a3c050ba14ee8'),
    'PaddleOCR-VL-1.6-GGUF-mmproj.gguf': (881770560, '204d757d7610d9b3faab10d506d69e5b244e32bf765e2bab2d0167e65e0a058a'),
}
# llama.cpp: le build ufficiali ai tag fissi (deep.TAG e i tag dei lettori), per ogni sistema
PINS_LLAMA = {
    'llama-b11669-bin-win-vulkan-x64.zip': (32182350, '2c07574e7bde71321cb785282b20cc821e951132149eeceeea32ddebdbf0598e'),
    'llama-b11669-bin-win-cpu-x64.zip': (19537886, '37b3efcf962847ca869745fd4ccf7f5e7e8dacfeff9fa3523b4ca8cdc66d632b'),
    'llama-b11669-bin-macos-arm64.tar.gz': (12191582, 'dbed55493d72bc1ba2babc8770d669c2289b5bc4ee9fb2a4dfc158d45b7d13fd'),
    'llama-b11669-bin-macos-x64.tar.gz': (11677404, 'cab28238d78158109b48deb27b05d50e0dcef56275d2e76da9ca8281526c7532'),
    'llama-b11669-bin-ubuntu-vulkan-x64.tar.gz': (30497889, 'e8709e5ba6c1b093dea7f3de57f4aba842f9a188fba6b465782d65d6fcfa4d9f'),
    'llama-b11669-bin-ubuntu-vulkan-arm64.tar.gz': (24187561, 'd283522e479c0d532e3a04d715dd852ffb2d95925caa6d41ef2ba53a65e46a51'),
    'llama-b11669-bin-ubuntu-x64.tar.gz': (17851611, 'cf07c1c112d709bd67e522017471de57ed0ec8bea031d732c5422351c07f65ac'),
    'llama-b11669-bin-ubuntu-arm64.tar.gz': (13900160, '9ac6fda2058d35677608a06f751a50122ddfa4ce0ddb7f084466b8e79b6d4a99'),
    'llama-b12110-bin-win-vulkan-x64.zip': (37661146, '9732a5e48887ca54d0bfe4af4324dc85fd56cd8cda19b52df3542fa6ebe6874f'),
    'llama-b12110-bin-win-cpu-x64.zip': (24708445, '98901e327c252875accaf2d1bf364e10e868843b0b63468baad1aa945cdc5da2'),
    'llama-b12110-bin-macos-arm64.tar.gz': (16650691, '4f5b8de12e0b9516658ca6a5764c6ffb3d7c659c3dd538556b1413c7b4050662'),
    'llama-b12110-bin-macos-x64.tar.gz': (12388601, 'c8094268b6bf62f4998f0e45656fd9f5e2d4afb6b1cd0044d761db64be1dd47d'),
    'llama-b12110-bin-ubuntu-vulkan-x64.tar.gz': (35858360, 'a5d741940956ec62e8783aee7e5a4c7c761af867d6f027c3277a51e1a3ac59b0'),
    'llama-b12110-bin-ubuntu-vulkan-arm64.tar.gz': (29168359, '1c68bf23d35230cc607e3d30f8d447d21fef500d9fa8d65e15520dfa3619ad73'),
    'llama-b12110-bin-ubuntu-x64.tar.gz': (23051958, '368227edcc229be5f9bed16a2223d79b5e41d0ac2e19bcf5825e82291c060e55'),
    'llama-b12110-bin-ubuntu-arm64.tar.gz': (18723578, '4758b51335e37b4346251f2687d64841ff1c07ecb27fc46323945bb2ec9c44d2'),
}
# file con lo stesso nome in due modelli diversi (chat_template.jinja): chiave 'cartella/nome'
PINS_PATH = {
    'b-straub--LightOnOCR-3-1B-Historic-German-Handwriting/chat_template.jinja': (720, '0942a43ee0ba48a608814e0b40ac9cb70bcc29ea72f19c84b1bf2597f05aa2bd'),
    'PaddlePaddle--PaddleOCR-VL-1.6-GGUF/chat_template.jinja': (1831, '1369e43952c7a84e834be95732d65111e96cbefe30aa32a4826eca344f5ef939'),
}


class DownloadError(RuntimeError):
    pass


def expected(name, key=None):
    """(byte, sha256) attesi per quel file, oppure None se SCN non ne conosce l'impronta"""
    if key and key in PINS_PATH: return PINS_PATH[key]
    return PINS.get(name) or PINS_LLAMA.get(name)


def sha256_file(path, chunk=1 << 22):
    h = hashlib.sha256()
    with open(path, 'rb') as fh:
        while True:
            b = fh.read(chunk)
            if not b: break
            h.update(b)
    return h.hexdigest()


def download(url, dst, pin=None, progress=None, timeout=60, ua=UA):
    """scarica url in dst SOLO se arriva intero e (con pin) con l'impronta giusta. pin = (byte, sha256) o None.
    progress(done, total) ogni MB. Errore -> DownloadError e niente file a meta' sul disco."""
    tmp = dst + '.part'
    d = os.path.dirname(dst)
    if d: os.makedirs(d, exist_ok=True)
    h = hashlib.sha256(); done = 0; announced = 0
    try:
        req = urllib.request.Request(url, headers={'User-Agent': ua})
        with urllib.request.urlopen(req, timeout=timeout) as r, open(tmp, 'wb') as fh:
            announced = int(r.headers.get('Content-Length') or 0)
            total = announced or (pin[0] if pin else 0)
            while True:
                b = r.read(1 << 20)
                if not b: break
                fh.write(b); h.update(b); done += len(b)
                if progress:
                    try: progress(done, total)
                    except Exception: pass
            fh.flush()
            try: os.fsync(fh.fileno())
            except OSError: pass
        if announced and done != announced:
            raise DownloadError(f'download interrupted: {done} of {announced} bytes')
        if pin and pin[0] and done != pin[0]:
            raise DownloadError(f'unexpected size: {done} bytes instead of {pin[0]}')
        if pin and pin[1] and h.hexdigest() != pin[1]:
            raise DownloadError('the downloaded file is not the expected one (SHA-256 mismatch)')
        if done == 0:
            raise DownloadError('empty download')
        os.replace(tmp, dst)
    except BaseException:
        try: os.remove(tmp)
        except OSError: pass
        raise
    _mark(dst, h.hexdigest())
    return dst


def download_bytes(url, pin=None, timeout=180):
    """come download() ma in memoria (file piccoli)"""
    req = urllib.request.Request(url, headers={'User-Agent': UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        announced = int(r.headers.get('Content-Length') or 0)
        data = r.read()
    if announced and len(data) != announced: raise DownloadError(f'download interrupted: {len(data)} of {announced} bytes')
    if pin and pin[0] and len(data) != pin[0]: raise DownloadError(f'unexpected size: {len(data)} bytes instead of {pin[0]}')
    if pin and pin[1] and hashlib.sha256(data).hexdigest() != pin[1]: raise DownloadError('SHA-256 mismatch')
    return data


# ---------------------------------------------------------------- file gia' sul disco: controllati una volta
_REG = {}


def _reg_path(path):
    return os.path.join(os.path.dirname(path), '.scn_verificati.json')


def _reg(path):
    rp = _reg_path(path)
    if rp not in _REG:
        try:
            with open(rp, encoding='utf-8') as fh: _REG[rp] = json.load(fh)
        except Exception:
            _REG[rp] = {}
    return rp, _REG[rp]


def _mark(path, sha):
    try:
        rp, reg = _reg(path); st = os.stat(path)
        reg[os.path.basename(path)] = [st.st_size, int(st.st_mtime), sha]
        with open(rp + '.tmp', 'w', encoding='utf-8') as fh: json.dump(reg, fh)
        os.replace(rp + '.tmp', rp)
    except Exception:
        pass


def is_good(path, pin=None, remove_bad=True):
    """il file c'e', e' intero e (con pin) e' quello giusto? Il primo controllo legge tutto il file (anche qualche
    secondo per i modelli grandi); poi basta guardare misura e data. Senza pin: c'e' e non e' vuoto."""
    try:
        st = os.stat(path)
    except OSError:
        return False
    if st.st_size == 0: ok = False
    elif not pin: return True
    elif pin[0] and st.st_size != pin[0]: ok = False
    else:
        _rp, reg = _reg(path)
        rec = reg.get(os.path.basename(path))
        if rec and rec[0] == st.st_size and rec[1] == int(st.st_mtime) and rec[2] == pin[1]: return True
        sha = sha256_file(path)
        ok = sha == pin[1]
        if ok: _mark(path, sha)
    if not ok and remove_bad:
        try: os.remove(path)
        except OSError: pass
    return ok
