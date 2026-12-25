"""A one-page local app: upload, download, upload, download. Runs only on your own computer."""

from __future__ import annotations

import base64
import json
import secrets
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from . import __version__
from .core import list_keys, load_key
from .files import SUPPORTED, UnsupportedFile, mask_file, restore_file, restore_pasted_text

MAX_BYTES = 50 * 1024 * 1024
SESSION = secrets.token_urlsafe(24)  # stops other websites from posting to this local app

PROMPT_TIP = ("Please keep words like PERSON_001, ORG_002, PAN_003 exactly as they are, "
              "and write every rupee amount with the ₹ sign.")

PAGE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Parda</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
 body{font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;max-width:760px;margin:32px auto;padding:0 16px;color:#1d1d1f;background:#fafafa}
 h1{margin:0 0 4px} .sub{color:#666;margin:0 0 24px}
 .card{background:#fff;border:1px solid #e3e3e3;border-radius:12px;padding:20px;margin-bottom:18px}
 .step{font-size:13px;font-weight:600;color:#7a5af8;text-transform:uppercase;letter-spacing:.05em}
 h2{margin:4px 0 12px;font-size:20px}
 .drop{border:2px dashed #c9c9c9;border-radius:10px;padding:26px;text-align:center;cursor:pointer;color:#555}
 .drop:hover{border-color:#7a5af8;color:#7a5af8}
 button{background:#7a5af8;color:#fff;border:0;border-radius:8px;padding:10px 16px;font-size:15px;cursor:pointer}
 button.ghost{background:#eee;color:#333}
 textarea{width:100%;min-height:120px;border:1px solid #ccc;border-radius:8px;padding:10px;font:14px/1.4 ui-monospace,monospace;box-sizing:border-box}
 .ok{color:#137333} .warn{color:#b06000} .err{color:#b3261e}
 .tip{background:#f3f0ff;border-radius:8px;padding:10px 12px;font-size:14px;margin-top:10px}
 select{padding:6px;border-radius:6px} ul{margin:6px 0 0 18px;padding:0} small{color:#666}
 .hidden{display:none}
</style></head><body>
<h1>Parda</h1>
<p class="sub">Hide names, IDs and amounts before you share a file with ChatGPT or Claude. Everything stays on this computer.</p>

<div class="card">
 <div class="step">Step 1</div><h2>Upload your file</h2>
 <label class="drop" id="drop1">Click to choose a file, or drop it here<br><small>CSV, Excel, text, PDF (with text) or Word</small>
  <input type="file" id="file1" class="hidden"></label>
 <div id="out1"></div>
</div>

<div class="card">
 <div class="step">Step 2</div><h2>Bring back the AI's answer</h2>
 <p style="margin:0 0 8px">Which masked file was it? <select id="key"></select></p>
 <label class="drop" id="drop2">Click to upload the answer file (CSV, Excel, text)
  <input type="file" id="file2" class="hidden"></label>
 <p style="margin:12px 0 6px">or paste the answer text:</p>
 <textarea id="paste" placeholder="Paste ChatGPT's reply here"></textarea>
 <p><button id="restoreText">Restore pasted text</button></p>
 <div id="out2"></div>
</div>
<p><small>Parda __VERSION__. Keys are saved in your home folder under .parda/keys. Don't share them.</small></p>

<script>
const S = "__SESSION__";
const esc = s => String(s).replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
function download(name, b64){
  const bytes = Uint8Array.from(atob(b64), c => c.charCodeAt(0));
  const a = document.createElement('a'); a.href = URL.createObjectURL(new Blob([bytes]));
  a.download = name; document.body.appendChild(a); a.click(); a.remove();
}
async function post(url, body, type){
  const r = await fetch(url, {method:'POST', headers:{'X-Parda':S, 'Content-Type':type||'application/octet-stream'}, body});
  const j = await r.json(); if(!r.ok) throw new Error(j.error || 'Something went wrong'); return j;
}
async function loadKeys(select){
  const r = await fetch('/api/keys', {headers:{'X-Parda':S}}); const keys = await r.json();
  const el = document.getElementById('key');
  el.innerHTML = keys.length ? keys.map(k => `<option value="${esc(k.id)}">${esc(k.source_name)} (${new Date(k.created*1000).toLocaleString()})</option>`).join('')
                             : '<option value="">No masked files yet</option>';
  if(select) el.value = select;
}
function summary(rep){
  const m = Object.entries(rep.masked||{}).map(([k,v]) => `${v} ${k}`).join(', ') || 'nothing';
  let h = `<p class="ok">Masked: ${esc(m)}.</p>`;
  h += rep.scaled_columns.length ? `<p>Amounts scaled by a secret number in: ${esc(rep.scaled_columns.join(', '))} (${rep.amounts_scaled} amounts).</p>`
                                 : (rep.amounts_scaled ? `<p>${rep.amounts_scaled} rupee amounts in the text were scaled.</p>` : '<p>No money columns were found, so no amounts were changed.</p>');
  if(rep.possible_misses.length) h += `<p class="warn">Check before sharing: ${rep.possible_misses.length} long numbers were left as they are (for example ${esc(rep.possible_misses.slice(0,3).join(', '))}).</p>`;
  return h;
}
async function maskFile(f){
  const out = document.getElementById('out1'); out.innerHTML = '<p>Masking…</p>';
  try{
    const j = await post('/api/mask?name=' + encodeURIComponent(f.name), f);
    download(j.filename, j.data);
    out.innerHTML = summary(j.report) + `<p><button onclick='download(${JSON.stringify(j.filename)}, ${JSON.stringify(j.data)})'>Download ${esc(j.filename)} again</button></p>`
      + `<div class="tip"><b>Tip:</b> add this line to your ChatGPT message so the answer comes back cleanly:<br><i id="tip">${esc(j.prompt_tip)}</i> <button class="ghost" onclick="navigator.clipboard.writeText(document.getElementById('tip').innerText)">Copy</button></div>`;
    await loadKeys(j.key_id);
  }catch(e){ out.innerHTML = `<p class="err">${esc(e.message)}</p>`; }
}
function restoredSummary(rep){
  let h = `<p class="ok">Put back ${rep.tokens_restored} names and IDs and ${rep.amounts_restored.length} amounts.</p>`;
  if(rep.unknown_tokens.length) h += `<p class="warn">Not from this file, left as they are: ${esc(rep.unknown_tokens.slice(0,8).join(', '))}. Did you pick the right masked file?</p>`;
  if(rep.left_unchanged && rep.left_unchanged.length) h += `<p class="warn">These numbers had no ₹ sign, so they were not changed: ${esc(rep.left_unchanged.slice(0,8).join(', '))}. If any is an amount, ask the AI to add ₹ and paste again.</p>`;
  return h;
}
async function restoreFile(f){
  const out = document.getElementById('out2'); const key = document.getElementById('key').value;
  if(!key){ out.innerHTML = '<p class="err">Mask a file first.</p>'; return; }
  try{
    const j = await post(`/api/restore?name=${encodeURIComponent(f.name)}&key=${encodeURIComponent(key)}`, f);
    download(j.filename, j.data); out.innerHTML = restoredSummary(j.report);
  }catch(e){ out.innerHTML = `<p class="err">${esc(e.message)}</p>`; }
}
async function restoreText(){
  const out = document.getElementById('out2'); const key = document.getElementById('key').value;
  const text = document.getElementById('paste').value;
  if(!key || !text.trim()){ out.innerHTML = '<p class="err">Pick a masked file and paste the answer first.</p>'; return; }
  try{
    const j = await post('/api/restore-text', JSON.stringify({key, text}), 'application/json');
    out.innerHTML = restoredSummary(j.report) + `<textarea id="restored">${esc(j.text)}</textarea>
      <p><button onclick="navigator.clipboard.writeText(document.getElementById('restored').value)">Copy</button>
      <button class="ghost" onclick='download("answer.restored.txt", btoa(unescape(encodeURIComponent(document.getElementById("restored").value))))'>Download as text</button></p>`;
  }catch(e){ out.innerHTML = `<p class="err">${esc(e.message)}</p>`; }
}
function wire(dropId, inputId, fn){
  const d = document.getElementById(dropId), i = document.getElementById(inputId);
  i.addEventListener('change', () => { if(i.files[0]) fn(i.files[0]); i.value=''; });
  d.addEventListener('dragover', e => { e.preventDefault(); });
  d.addEventListener('drop', e => { e.preventDefault(); if(e.dataTransfer.files[0]) fn(e.dataTransfer.files[0]); });
}
wire('drop1','file1',maskFile); wire('drop2','file2',restoreFile);
document.getElementById('restoreText').onclick = restoreText;
loadKeys();
</script></body></html>"""


class Handler(BaseHTTPRequestHandler):
    server_version = "Parda"

    def log_message(self, *args):  # keep the terminal quiet
        pass

    def _json(self, obj, status=200):
        body = json.dumps(obj).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _authorised(self) -> bool:
        if self.headers.get("X-Parda") != SESSION:
            self._json({"error": "Not allowed"}, 403)
            return False
        return True

    def _body(self) -> bytes:
        n = int(self.headers.get("Content-Length") or 0)
        if n > MAX_BYTES:
            raise UnsupportedFile("That file is over 50 MB.")
        return self.rfile.read(n)

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/":
            body = PAGE.replace("__SESSION__", SESSION).replace("__VERSION__", __version__).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif path == "/api/keys":
            if self._authorised():
                self._json([{k: v for k, v in key.items() if k != "path"} for key in list_keys()[:30]])
        else:
            self._json({"error": "Not found"}, 404)

    def do_POST(self):
        if not self._authorised():
            return
        url = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        try:
            if url.path == "/api/mask":
                name, data, key, report = mask_file(q.get("name", "file.txt"), self._body())
                self._json({"filename": name, "data": base64.b64encode(data).decode(), "report": report,
                            "key_id": key.id, "prompt_tip": PROMPT_TIP})
            elif url.path == "/api/restore":
                key = load_key(q["key"])
                name, data, report = restore_file(q.get("name", "answer.txt"), self._body(), key)
                self._json({"filename": name, "data": base64.b64encode(data).decode(), "report": report})
            elif url.path == "/api/restore-text":
                req = json.loads(self._body() or b"{}")
                text, report = restore_pasted_text(req.get("text", ""), load_key(req["key"]))
                self._json({"text": text, "report": report})
            else:
                self._json({"error": "Not found"}, 404)
        except UnsupportedFile as e:
            self._json({"error": str(e)}, 400)
        except FileNotFoundError:
            self._json({"error": "That key isn't on this computer any more."}, 400)
        except Exception as e:  # show the problem instead of a blank screen
            self._json({"error": f"Couldn't read that file ({type(e).__name__}: {e})"}, 400)


def serve(port: int = 8765, open_browser: bool = True):
    for p in range(port, port + 20):
        try:
            httpd = ThreadingHTTPServer(("127.0.0.1", p), Handler)
            break
        except OSError:
            continue
    else:
        raise SystemExit("No free port between 8765 and 8784.")
    url = f"http://127.0.0.1:{httpd.server_port}/"
    print(f"Parda is running at {url}  (press Ctrl+C to stop)")
    print("Supported files:", ", ".join(sorted(SUPPORTED)))
    if open_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
