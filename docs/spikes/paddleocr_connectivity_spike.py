"""Spike 1.9: record socket attempts during PaddleOCR init + one predict.

Usage: python paddleocr_connectivity_spike.py [set|unset] [miss]
  set/unset: PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK=True present / absent.
  miss: empty PADDLE_PDX_CACHE_HOME (models absent); non-loopback connects are
        recorded then refused, so nothing is downloaded.
"""
import os, sys, socket, tempfile

mode = sys.argv[1]
miss = len(sys.argv) > 2 and sys.argv[2] == "miss"
if mode == "set":
    os.environ["PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK"] = "True"
else:
    os.environ.pop("PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK", None)
os.environ.pop("PADDLE_PDX_MODEL_SOURCE", None)
if miss:
    os.environ["PADDLE_PDX_CACHE_HOME"] = tempfile.mkdtemp(prefix="pdx_empty_")

LOOP = ("127.0.0.1", "localhost", "::1")
rec = []
_c, _ce, _cc, _ga = socket.socket.connect, socket.socket.connect_ex, socket.create_connection, socket.getaddrinfo


def _block(addr):
    if miss and not any(t in repr(addr) for t in LOOP):
        raise OSError("blocked by spike")


def c(self, addr, *a, **k):
    rec.append(("connect", repr(addr))); _block(addr); return _c(self, addr, *a, **k)


def ce(self, addr, *a, **k):
    rec.append(("connect_ex", repr(addr))); _block(addr); return _ce(self, addr, *a, **k)


def cc(addr, *a, **k):
    rec.append(("create_connection", repr(addr))); _block(addr); return _cc(addr, *a, **k)


def ga(host, *a, **k):
    rec.append(("getaddrinfo", repr(host))); _block(host); return _ga(host, *a, **k)


socket.socket.connect, socket.socket.connect_ex, socket.create_connection, socket.getaddrinfo = c, ce, cc, ga

from PIL import Image, ImageDraw

IMG = f"spike_conn_{os.getpid()}.png"
img = Image.new("RGB", (800, 300), "white")
ImageDraw.Draw(img).text((40, 100), "Invoice 12345 Total 1,250.00", fill="black")
img.save(IMG)
from paddleocr import PaddleOCR

try:
    ocr = PaddleOCR(lang="en", text_detection_model_name="PP-OCRv5_mobile_det",
                    text_recognition_model_name="en_PP-OCRv5_mobile_rec",
                    use_doc_orientation_classify=False, use_doc_unwarping=False,
                    use_textline_orientation=False, enable_mkldnn=False)
    print("RESULT_TEXTS", ocr.predict(IMG)[0]["rec_texts"])
except Exception as e:
    print("FAILED", type(e).__name__, str(e)[:100])
ext = [x for x in rec if not any(t in x[1] for t in LOOP)]
print("MODE", mode, "miss" if miss else "cached", "TOTAL_EVENTS", len(rec), "NON_LOOPBACK", len(ext))
for x in ext:
    print("  EVT", x)
os.remove(IMG)
