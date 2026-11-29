import os, time, json, threading, sys
os.environ["PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK"]="True"
import psutil
from PIL import Image, ImageDraw, ImageFont
p = psutil.Process()
peak=[0]
def mon():
    while True:
        peak[0]=max(peak[0], p.memory_info().rss); time.sleep(0.05)
threading.Thread(target=mon,daemon=True).start()
img = Image.new("RGB",(1240,800),"white"); d=ImageDraw.Draw(img)
try: f=ImageFont.truetype("arial.ttf",36)
except Exception: f=ImageFont.load_default()
lines=["Invoice 12345 - Acme Widgets Ltd","Total due: 1,250.00 USD","Payment terms: net 30 days","The quick brown fox jumps over the lazy dog"]
for i,l in enumerate(lines): d.text((60,80+i*120),l,fill="black",font=f)
img.save("spike_ocr.png")
from paddleocr import PaddleOCR
t=time.time()
ocr = PaddleOCR(lang="en", use_doc_orientation_classify=False, use_doc_unwarping=False, use_textline_orientation=False, enable_mkldnn=False)
print("init_s",time.time()-t, "rss_MB", p.memory_info().rss/1e6)
res = ocr.predict("spike_ocr.png")
print("type",type(res), "len",len(res)); r=res[0]
print("rtype",type(r), "keys",list(r.keys()))
for k in ("rec_texts","rec_scores","rec_polys","rec_boxes"):
    v=r[k]; print(k,type(v).__name__, (v[:2] if k!="rec_polys" else v[0]))
ts=[]
for i in range(20):
    t=time.time(); ocr.predict("spike_ocr.png"); ts.append(time.time()-t)
print("20 pages s", sum(ts), "per page", sum(ts)/20, "min",min(ts),"max",max(ts))
print("peak_rss_MB", peak[0]/1e6)

