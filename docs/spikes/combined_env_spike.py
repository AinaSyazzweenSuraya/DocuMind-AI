import os, time, threading
os.environ["PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK"]="True"; os.environ["HF_HUB_OFFLINE"]="1"
import psutil, numpy as np
pr=psutil.Process(); peak=[0]; stop=[False]
def mon():
    while not stop[0]:
        peak[0]=max(peak[0],pr.memory_info().rss); time.sleep(0.05)
threading.Thread(target=mon,daemon=True).start()
import torch, paddle, cv2, pypdfium2, qdrant_client, numpy, sentence_transformers, paddleocr
print('ok', cv2.__version__, cv2.__file__)
cv2.imwrite("combined_tmp.png", cv2.putText(np.full((120,500,3),255,np.uint8),"INVOICE 12345 Total RM 99.50",(10,70),cv2.FONT_HERSHEY_SIMPLEX,1,(0,0,0),2))
from paddleocr import PaddleOCR
o=PaddleOCR(text_detection_model_name="PP-OCRv5_mobile_det",text_recognition_model_name="en_PP-OCRv5_mobile_rec",use_doc_orientation_classify=False,use_doc_unwarping=False,use_textline_orientation=False,enable_mkldnn=False)
r=o.predict("combined_tmp.png"); print("OCR",r[0]["rec_texts"])
from sentence_transformers import SentenceTransformer
e=SentenceTransformer("sentence-transformers/all-MiniLM-L6-v2").encode(["hello"]); print("EMB",e.shape)
stop[0]=True; print("PEAK_GB",round(peak[0]/2**30,2),"PEAK_WSET_GB",round(pr.memory_info().peak_wset/2**30,2),"PRIVATE_GB",round(pr.memory_info().private/2**30,2))
