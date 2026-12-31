"""Small CPU-only BGE service. Listens on the isolated candidate loopback address only."""
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
import json
import os
import hmac

import numpy as np
import onnxruntime as ort
from tokenizers import Tokenizer

base = Path.home()/'runtime/bge'
secret = os.environ['XZ_BGE_ACCESS']
tok = Tokenizer.from_file(str(base/'tokenizer.json'))
tok.enable_padding(pad_id=0, pad_token='[PAD]')
tok.enable_truncation(max_length=512)
opts = ort.SessionOptions()
opts.intra_op_num_threads = 2
opts.inter_op_num_threads = 1
session = ort.InferenceSession(str(base/'model_quantized.onnx'), opts, providers=['CPUExecutionProvider'])


def encode(texts):
    batch = tok.encode_batch(texts)
    values = {name:np.array([getattr(x, field) for x in batch], dtype=np.int64)
              for name,field in [('input_ids','ids'),('attention_mask','attention_mask'),('token_type_ids','type_ids')]}
    result = session.run(None, {i.name:values[i.name] for i in session.get_inputs()})[0]
    vec = result[:,0,:] if result.ndim == 3 else result
    if vec.shape != (len(batch), 512):
        raise ValueError()
    return (vec/np.linalg.norm(vec,axis=1,keepdims=True)).tolist()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        self.send_response(200 if self.path == '/health' else 404)
        self.end_headers()

    def do_POST(self):
        if self.path != '/v1/embeddings' or not hmac.compare_digest(self.headers.get('Authorization',''), 'Bearer '+secret):
            return self.send_error(403)
        try:
            self.connection.settimeout(5)
            length = int(self.headers['Content-Length'])
            if not 0 < length <= 65536:
                raise ValueError()
            body = json.loads(self.rfile.read(length))
            items = body['input']
            if isinstance(items,str):
                items = [items]
            if not isinstance(items,list) or not 0 < len(items) <= 32 or not all(
                    isinstance(s,str) and 0 < len(s) <= 4096 for s in items):
                raise ValueError()
            data = [dict(object='embedding',index=i,embedding=v) for i,v in enumerate(encode(items))]
            payload = json.dumps(dict(object='list',data=data,model='bge-small-zh-v1.5'),allow_nan=False).encode()
        except Exception:
            return self.send_error(400)
        self.send_response(200)
        self.send_header('Content-Type','application/json')
        self.send_header('Content-Length',str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


if __name__ == '__main__':
    HTTPServer(('127.0.0.2', 27186), Handler).serve_forever()
