"""Default private, CPU-only quantized FinBERT on English financial headlines.
Uses a pinned public ONNX conversion, no remote custom code or PyTorch pickle.
"""
from __future__ import annotations
from pathlib import Path
from threading import RLock
from functools import lru_cache
import hashlib,json,os,time
import numpy as np

REPO="Xenova/finbert"
REVISION="5459c7bf307c4948a2c697ba7a4cd94e13fa04b4"
MODEL_FILE="onnx/model_quantized.onnx"
MODEL_SHA="56cd19c7068ca5670c326816845bb7d7edda508b68a228697a1460d0e821ce76"
LOCK=RLock()
_MODEL=None
_RETRY=0
_STATUS="NOT LOADED"
class FinBERT:
    def __init__(self,model,tokenizer,config):
        import onnxruntime as ort
        from tokenizers import Tokenizer
        opts=ort.SessionOptions()
        opts.intra_op_num_threads=1;opts.inter_op_num_threads=1
        self.session=ort.InferenceSession(str(model),sess_options=opts,providers=["CPUExecutionProvider"])
        self.tokenizer=Tokenizer.from_file(str(tokenizer))
        self.tokenizer.enable_truncation(max_length=128)
        self.labels=json.loads(Path(config).read_text()).get("id2label",{})
        if {str(v).lower() for v in self.labels.values()}!={"positive","negative","neutral"}:raise ValueError("Unexpected FinBERT labels")
        self.inputs={x.name for x in self.session.get_inputs()}
        if not self.inputs.issubset({"input_ids","attention_mask","token_type_ids"}):raise ValueError("Unexpected ONNX inputs")
    @lru_cache(maxsize=4096)
    def predict(self,title):
        with LOCK:
            encoded=self.tokenizer.encode(title[:1000])
            inp={"input_ids":np.asarray([encoded.ids],dtype=np.int64),"attention_mask":np.asarray([encoded.attention_mask],dtype=np.int64),
                 "token_type_ids":np.asarray([encoded.type_ids],dtype=np.int64)}
            logits=np.asarray(self.session.run(None,{k:inp[k] for k in self.inputs})[0]).reshape(-1)
            if len(logits)!=3 or not np.isfinite(logits).all():raise ValueError("Invalid model output")
            p=np.exp(logits-np.max(logits));p=p/p.sum()
            i=int(p.argmax())
            return {"label":str(self.labels[str(i)]).lower(),"score":float(p[i])}
    def __call__(self,title,**kwargs):
        return [self.predict(str(title))]
def load_finbert():
    global _MODEL,_RETRY,_STATUS
    with LOCK:
        if _MODEL is not None:return _MODEL
        if time.monotonic()<_RETRY:return None
        _STATUS="LOADING"
        try:
            path=os.getenv("MP_FINBERT_ONNX_DIR","").strip()
            if path:
                root=Path(path);m=root/"onnx/model_quantized.onnx";tok=root/"tokenizer.json";cfg=root/"config.json"
            else:
                from huggingface_hub import hf_hub_download
                # No credentials or financial data are transmitted, only public model requests.
                cache_dir=Path(os.getenv("MP_CACHE_DIR") or Path(__file__).resolve().parent/"data/runtime_cache")/"finbert"
                get=lambda filename:Path(hf_hub_download(repo_id=REPO,filename=filename,revision=REVISION,token=False,cache_dir=str(cache_dir),
                                                        etag_timeout=10,local_files_only=os.getenv("HF_HUB_OFFLINE","0")=="1"))
                cfg=get("config.json");tok=get("tokenizer.json");m=get(MODEL_FILE)
                with m.open("rb") as f:
                    digest=hashlib.sha256()
                    for chunk in iter(lambda:f.read(1024*1024),b""):digest.update(chunk)
                if digest.hexdigest()!=MODEL_SHA:raise ValueError("ONNX checksum mismatch")
            _MODEL=FinBERT(m,tok,cfg);_STATUS="READY — FinBERT ONNX INT8 CPU"
        except Exception as exc:
            _MODEL=None;_RETRY=time.monotonic()+900;_STATUS="UNAVAILABLE — "+type(exc).__name__
        return _MODEL
def model_status():return _STATUS
