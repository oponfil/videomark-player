# VideoMark Player server: serves the page and the videos, stores marks next to the videos,
# and transcribes voice comments on this computer with Whisper. Nothing is sent to the internet.
# Usage: python server.py <folder with videos>
import json, os, queue, re, subprocess, sys, threading, time, mimetypes, shutil
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs, unquote

APP = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.realpath(os.path.expanduser(sys.argv[1])) if len(sys.argv) > 1 else os.getcwd()   # folder with videos
# "Marks" is the default folder; early versions used Russian names, so an existing "Метки" folder keeps working
OLD = os.path.isdir(os.path.join(ROOT, 'Метки'))
MARKS = os.path.join(ROOT, 'Метки' if OLD else 'Marks'); VOICE = os.path.join(MARKS, 'голос' if OLD else 'voice')
os.makedirs(VOICE, exist_ok=True)
DB = os.path.join(MARKS, 'метки.json' if OLD else 'marks.json'); MD = os.path.join(MARKS, 'Метки.md' if OLD else 'Marks.md')
BACKUP = os.path.join(MARKS, 'backup')
EDITS = os.path.join(MARKS, 'edits.json')   # written by the editor or an AI assistant, the player only reads it
PORT = int(os.environ.get('VIDEOMARK_PORT', '8765'))
LANG = os.environ.get('REVIEW_LANG') or None   # speech language, such as en or ru; detected automatically if empty
MODEL = 'mlx-community/whisper-large-v3-turbo'
PROMPT = os.environ.get('REVIEW_PROMPT') or None   # hint for transcription: names and terms used in the video
NOISE = re.compile(r'субтитр|продолжение следует|DimaTorzok|Amara\.org', re.I)   # captions Whisper invents for silence and noise
FFMPEG = shutil.which('ffmpeg') or next((p for p in (os.path.expanduser('~/.pixi/bin/ffmpeg'), os.path.expanduser('~/.local/bin/ffmpeg'), '/opt/homebrew/bin/ffmpeg') if os.path.exists(p)), 'ffmpeg')
lock = threading.Lock(); wlock = threading.Lock()

def load():
    """All marks. An unreadable file is an error, not an empty list: otherwise the next save would erase the marks."""
    for n in range(5):
        try:
            with open(DB, encoding='utf-8') as f: return json.load(f)
        except FileNotFoundError: return {}
        except (OSError, ValueError):   # a cloud drive or an antivirus may hold the file for a moment
            if n == 4: raise
            time.sleep(0.1)
def backup(lost):
    """Copies the marks file before it is overwritten: every 10 minutes of work, and always when a save removes several marks."""
    try:
        if not os.path.exists(DB): return
        os.makedirs(BACKUP, exist_ok=True)
        old = sorted(f for f in os.listdir(BACKUP) if re.fullmatch(r'marks_[\d_-]+\.json', f))
        if old and lost < 2 and time.time() - os.path.getmtime(os.path.join(BACKUP, old[-1])) < 600: return
        shutil.copyfile(DB, os.path.join(BACKUP, time.strftime('marks_%Y-%m-%d_%H-%M-%S') + '-%03d.json' % (time.time() % 1 * 1000)))
        for f in old[:-49]: os.remove(os.path.join(BACKUP, f))   # the last 50 copies stay
    except OSError as e: print('The marks were not backed up:', e, flush=True)
def fmt(t): return '%d:%02d' % (t // 60, t % 60)
def save(db):
    tmp = DB + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f: json.dump(db, f, ensure_ascii=False, indent=1)
    os.replace(tmp, DB)
    out = ['# Video marks and comments', '']
    for f, ms in db.items():
        if not ms: continue
        out += ['## ' + f, '']
        out += ['- **%s** — %s' % (fmt(m['t']), (m.get('text') or '').strip() or '_no comment_') for m in sorted(ms, key=lambda m: m['t'])]
        out.append('')
    with open(MD, 'w', encoding='utf-8') as f: f.write('\n'.join(out))

class Hearing:
    """Whisper on Windows: hear.py in a process of its own. Every wait has a limit, because the GPU may stop answering for good."""
    def __init__(self, want):
        self.want = want; self.dev = None; self.said = queue.Queue()
        self.p = subprocess.Popen([sys.executable, '-B', os.path.join(APP, 'hear.py'), want], stdin=subprocess.PIPE, stdout=subprocess.PIPE, encoding='utf-8', env=dict(os.environ, FFMPEG=FFMPEG))
        threading.Thread(target=self.read, daemon=True).start()
    def read(self):
        for line in self.p.stdout: self.said.put(json.loads(line))
        self.said.put({'error': 'speech recognition has stopped, see the player window'})
    def wait(self, key, limit):
        try: a = self.said.get(timeout=limit)
        except queue.Empty: raise RuntimeError('no answer in %d seconds' % limit)
        if key not in a: raise RuntimeError(a.get('error', 'unexpected answer'))
        return a[key]
    def start(self, limit=None):
        self.dev = self.wait('ready', limit); print('Whisper is ready:', self.dev, flush=True)
    def text(self, path):
        self.p.stdin.write(path + '\n'); self.p.stdin.flush(); n = self.wait('seconds', 30)
        return self.wait('text', 15 + n / 4 if self.dev == 'cuda' else 60 + n * 5)
    def close(self): self.p.kill(); self.p.wait()

_ear = None; _rest = 0   # the running recognition; until this time the GPU is left alone
def listen(path):
    """Tries the GPU first. When it fails or does not answer, the CPU does the work, and the GPU gets another chance in 10 minutes."""
    global _ear, _rest
    with wlock:
        for want in ('auto', 'cpu') if time.time() >= _rest else ('cpu',):
            try:
                if _ear is None or _ear.p.poll() is not None or _ear.want != want:
                    if _ear: _ear.close()
                    _ear = Hearing(want); _ear.start(90)
                return _ear.text(path)
            except (OSError, RuntimeError) as e:
                dev = _ear.dev if _ear else None; print('Whisper', dev or want, 'failed:', e, flush=True)
                if _ear: _ear.close(); _ear = None
                if want == 'cpu' or dev == 'cpu': raise
                _rest = time.time() + 600

def transcribe(path):
    if sys.platform == 'win32':
        return listen(path)
    import mlx_whisper
    wav = path + '.wav'
    subprocess.run([FFMPEG, '-y', '-loglevel', 'error', '-i', path, '-ar', '16000', '-ac', '1', wav], check=True)
    try:
        with wlock:
            r = mlx_whisper.transcribe(wav, path_or_hf_repo=MODEL, language=LANG, initial_prompt=PROMPT, condition_on_previous_text=False)
        segs = [g for g in r.get('segments', []) if g.get('no_speech_prob', 0) < 0.6 and not NOISE.search(g['text'])]
        return ' '.join(g['text'].strip() for g in segs).strip()
    finally:
        try: os.remove(wav)   # our own temporary file
        except OSError: pass

def warm():
    global _ear
    try:
        if sys.platform == 'win32':
            with wlock: _ear = Hearing('auto'); _ear.start()   # no limit: the first start downloads the model
            return
        import mlx_whisper, numpy as np
        with wlock: mlx_whisper.transcribe(np.zeros(16000, dtype=np.float32), path_or_hf_repo=MODEL, language=LANG or 'en')
        print('Whisper is ready', flush=True)
    except Exception as e: print('Whisper did not load:', e, flush=True)

class H(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    def log_message(self, *a): pass
    def js(self, obj, code=200):
        b = json.dumps(obj, ensure_ascii=False).encode(); self.send_response(code)
        self.send_header('Content-Type', 'application/json; charset=utf-8'); self.send_header('Content-Length', str(len(b))); self.send_header('Cache-Control', 'no-store'); self.end_headers(); self.wfile.write(b)
    def body(self): return self.rfile.read(int(self.headers.get('Content-Length') or 0))
    def local(self):
        # accept requests only from this page on this computer
        o = self.headers.get('Origin'); h = (self.headers.get('Host') or '').split(':')[0]
        return h in ('127.0.0.1', 'localhost') and (o is None or re.match(r'^http://(127\.0\.0\.1|localhost):%d$' % PORT, o))
    def do_GET(self):
        if not self.local(): return self.js({'error': 'forbidden'}, 403)
        u = urlparse(self.path); q = parse_qs(u.query); p = unquote(u.path)
        if p == '/api/marks':
            try:
                with lock: ms = load().get(q.get('file', [''])[0], [])
            except (OSError, ValueError) as e: return self.js({'error': str(e)}, 500)
            return self.js(ms)
        if p == '/api/edits':
            try:
                with open(EDITS, encoding='utf-8') as f: es = json.load(f).get(q.get('file', [''])[0], [])
            except FileNotFoundError: es = []
            except (OSError, ValueError) as e: return self.js({'error': str(e)}, 500)
            return self.js(es)
        if p == '/api/files':
            fs = [f for f in os.listdir(ROOT) if f.lower().endswith(('.mp4', '.mov', '.webm')) and not f.startswith('.')]
            fs.sort(key=lambda f: -os.path.getmtime(os.path.join(ROOT, f))); return self.js(fs)
        full = os.path.join(APP, 'player.html') if p == '/' else os.path.realpath(os.path.join(ROOT, p.lstrip('/')))
        if not (p == '/' or full.startswith(ROOT + os.sep)) or not os.path.isfile(full): return self.js({'error': 'not found'}, 404)
        size = os.path.getsize(full); a, b = 0, size - 1; code = 200
        m = re.match(r'bytes=(\d*)-(\d*)', self.headers.get('Range') or '')
        if m and (m.group(1) or m.group(2)):
            if m.group(1): a = int(m.group(1)); b = int(m.group(2)) if m.group(2) else size - 1
            else: a = max(0, size - int(m.group(2)))
            b = min(b, size - 1); code = 206
            if a > b: self.send_response(416); self.send_header('Content-Range', 'bytes */%d' % size); self.send_header('Content-Length', '0'); self.end_headers(); return
        self.send_response(code)
        self.send_header('Content-Type', mimetypes.guess_type(full)[0] or 'application/octet-stream')
        self.send_header('Accept-Ranges', 'bytes'); self.send_header('Content-Length', str(b - a + 1))
        if code == 206: self.send_header('Content-Range', 'bytes %d-%d/%d' % (a, b, size))
        if full.endswith('.html'): self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        try:
            with open(full, 'rb') as f:
                f.seek(a); left = b - a + 1
                while left > 0:
                    chunk = f.read(min(1 << 20, left))
                    if not chunk: break
                    self.wfile.write(chunk); left -= len(chunk)
        except (BrokenPipeError, ConnectionResetError): pass
    def do_POST(self):
        if not self.local(): return self.js({'error': 'forbidden'}, 403)
        u = urlparse(self.path); q = parse_qs(u.query); p = u.path; f = os.path.basename(q.get('file', [''])[0])
        if p == '/api/marks':
            ms = json.loads(self.body() or b'[]')
            try:
                with lock: db = load(); backup(len(db.get(f, [])) - len(ms)); db[f] = ms; save(db)
            except (OSError, ValueError) as e: return self.js({'error': str(e)}, 500)
            return self.js({'ok': True})
        if p == '/api/voice':
            data = self.body(); mid = re.sub(r'\W', '', q.get('id', ['x'])[0]); t = float(q.get('t', ['0'])[0])
            ext = 'mp4' if 'mp4' in (self.headers.get('Content-Type') or '') else 'webm'
            name = '%s_%s_%s_%d.%s' % (os.path.splitext(f)[0], fmt(t).replace(':', '-'), mid, int(time.time()), ext)
            path = os.path.join(VOICE, name); open(path, 'wb').write(data)
            try: text = transcribe(path)
            except Exception as e: return self.js({'error': str(e), 'audio': name}, 500)
            return self.js({'text': text, 'audio': name})
        self.js({'error': 'not found'}, 404)

if __name__ == '__main__':
    try: srv = ThreadingHTTPServer(('127.0.0.1', PORT), H)
    except OSError: print('The player is already running: http://127.0.0.1:%d/' % PORT); sys.exit(0)
    threading.Thread(target=warm, daemon=True).start()
    print('Player: http://127.0.0.1:%d/  videos: %s  (keep this window open while you watch)' % (PORT, ROOT), flush=True)
    srv.serve_forever()
