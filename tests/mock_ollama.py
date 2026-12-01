"""Mock of the Ollama HTTP API for integration testing (not a model: canned but schema-correct replies)."""
import hashlib
import json
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

MODE = "ok"
def vec(t, d=768):
    v=[0.0]*d
    for w in t.lower().split():
        h=int(hashlib.md5(w.strip('.,?!').encode()).hexdigest(),16); v[h%d]+=1
    n=sum(x*x for x in v)**.5 or 1; return [x/n for x in v]
class H(BaseHTTPRequestHandler):
    def log_message(self,*a): pass
    def _send(self, obj, nd=False):
        b=(json.dumps(obj)+"\n").encode(); self.send_response(200)
        self.send_header("Content-Type","application/x-ndjson" if nd else "application/json"); self.send_header("Content-Length",str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_GET(self):
        if self.path=="/api/tags": self._send({"models":[{"name":"llama3.2:1b"},{"name":"nomic-embed-text:latest"}]})
    def do_POST(self):
        body=json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path=="/api/embed":
            inp=body["input"]; inp=[inp] if isinstance(inp,str) else inp
            return self._send({"model":body["model"],"embeddings":[vec(t) for t in inp]})
        if self.path=="/api/chat":
            if MODE=="slow": time.sleep(5)
            sysmsg=body["messages"][0]["content"]; user=body["messages"][-1]["content"]
            if "Classify" in sysmsg:
                cat = "IT Support" if "vpn" in user.lower() else "Finance" if "hotel" in user.lower() else "HR"
                content=json.dumps({"category":cat,"reason":"mock"})
            elif MODE=="liar":
                content=json.dumps({"answer":"The limit is 999 dollars [S1].","applied_rules":[],"covered":True})
            else:
                content=json.dumps({"answer":"Per policy [S1], see the excerpt.","applied_rules":["Policy excerpt applies [S1]"],"covered":True})
            msg={"model":body["model"],"created_at":"2026-12-01T00:00:00Z","message":{"role":"assistant","content":content},"done":True,"done_reason":"stop","total_duration":1,"prompt_eval_count":1,"eval_count":1}
            return self._send(msg, nd=True)


def start(mode: str = "ok") -> tuple[ThreadingHTTPServer, str]:
    """Start the mock on a free port in a background thread. Returns (server, base_url)."""
    global MODE
    MODE = mode
    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


if __name__ == "__main__":
    MODE = sys.argv[2] if len(sys.argv) > 2 else "ok"
    ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1])), H).serve_forever()
