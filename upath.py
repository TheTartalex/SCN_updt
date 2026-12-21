"""SCN - file di immagini e modelli anche quando la cartella ha lettere accentate (4.17).

Su Windows OpenCV apre i file con il nome in UTF-8 e una cartella come C:\\Users\\José\\... non la trova:
cv2.imread da' None, cv2.imwrite non scrive e i rilevatori di volti non partono. Qui gli stessi comandi passano
dalla memoria (numpy legge e scrive il file, OpenCV lavora sui byte). Con un percorso normale si usa il comando
di sempre, quindi il risultato e' identico."""
import os
import numpy as np
import cv2

_PLAIN = os.name != 'nt'


def _ok(p):
    return _PLAIN or str(p).isascii()


def imread(path, flags=cv2.IMREAD_COLOR):
    if _ok(path): return cv2.imread(path, flags)
    try:
        buf = np.fromfile(path, dtype=np.uint8)
    except (OSError, ValueError):
        return None
    return cv2.imdecode(buf, flags) if buf.size else None


def imwrite(path, img, params=()):
    if _ok(path): return cv2.imwrite(path, img, list(params))
    ok, buf = cv2.imencode(os.path.splitext(path)[1] or '.png', img, list(params))
    if ok: buf.tofile(path)
    return bool(ok)


def face_detector(path, size=(320, 320), score=0.6, nms=0.3, top_k=5000):
    if _ok(path): return cv2.FaceDetectorYN.create(path, '', size, score, nms, top_k)
    return cv2.FaceDetectorYN.create('onnx', np.fromfile(path, dtype=np.uint8), np.zeros(0, np.uint8), size, score, nms, top_k)


def face_recognizer(path):
    if _ok(path): return cv2.FaceRecognizerSF.create(path, '')
    return cv2.FaceRecognizerSF.create('onnx', np.fromfile(path, dtype=np.uint8), np.zeros(0, np.uint8))
