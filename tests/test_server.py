"""Server tests. Run from the repository root: python -m unittest discover tests"""
import http.client, json, os, shutil, socket, subprocess, sys, tempfile, time, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CLIP = bytes(range(256)) * 8
# Stands in for hear.py: the GPU process breaks off in the middle of the work, the CPU one answers.
HEAR = """
import json, sys
cpu = sys.argv[1] == 'cpu'; say = lambda **k: print(json.dumps(k), flush=True)
say(ready='cpu' if cpu else 'cuda')
for line in sys.stdin:
    say(seconds=1)
    if not cpu: sys.exit(1)
    say(text='heard on the CPU')
"""


class ServerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        with open(os.path.join(cls.tmp.name, 'clip.mp4'), 'wb') as f: f.write(CLIP)
        with socket.socket() as s: s.bind(('127.0.0.1', 0)); cls.port = s.getsockname()[1]
        app = os.path.join(cls.tmp.name, 'app'); os.mkdir(app)
        for f in ('server.py', 'player.html'): shutil.copy(os.path.join(ROOT, f), app)
        with open(os.path.join(app, 'hear.py'), 'w') as f: f.write(HEAR)
        env = dict(os.environ, VIDEOMARK_PORT=str(cls.port), PYTHONUTF8='1')
        cls.proc = subprocess.Popen([sys.executable, os.path.join(app, 'server.py'), cls.tmp.name], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(100):
            try: socket.create_connection(('127.0.0.1', cls.port), 1).close(); return
            except OSError: time.sleep(0.1)
        raise RuntimeError('the server did not start')

    @classmethod
    def tearDownClass(cls):
        cls.proc.kill(); cls.proc.wait(); cls.tmp.cleanup()

    def ask(self, method, path, body=None, headers={}):
        c = http.client.HTTPConnection('127.0.0.1', self.port, timeout=10)
        c.request(method, path, body, headers); r = c.getresponse(); data = r.read(); c.close()
        return r, data

    def test_page_and_file_list(self):
        r, data = self.ask('GET', '/')
        self.assertEqual(r.status, 200); self.assertIn(b'VideoMark Player', data)
        self.assertEqual(json.loads(self.ask('GET', '/api/files')[1]), ['clip.mp4'])

    def test_seeking_uses_byte_ranges(self):
        r, data = self.ask('GET', '/clip.mp4', headers={'Range': 'bytes=10-19'})
        self.assertEqual(r.status, 206); self.assertEqual(data, CLIP[10:20])
        self.assertEqual(r.getheader('Content-Range'), 'bytes 10-19/%d' % len(CLIP))

    def test_marks_are_saved_as_json_and_text(self):
        marks = [{'id': 'a', 't': 65.2, 'text': 'Cut this pause', 'audio': []}]
        self.assertEqual(self.ask('POST', '/api/marks?file=clip.mp4', json.dumps(marks))[0].status, 200)
        self.assertEqual(json.loads(self.ask('GET', '/api/marks?file=clip.mp4')[1]), marks)
        with open(os.path.join(self.tmp.name, 'Marks', 'Marks.md'), encoding='utf-8') as f:
            self.assertIn('- **1:05** — Cut this pause', f.read())

    def save(self, n):
        marks = [{'id': str(i), 't': i, 'text': '', 'audio': []} for i in range(n)]
        return self.ask('POST', '/api/marks?file=other.mp4', json.dumps(marks))[0].status

    def test_marks_are_copied_before_several_are_removed(self):
        folder = os.path.join(self.tmp.name, 'Marks', 'backup')
        self.assertEqual(self.save(5), 200); self.assertEqual(self.save(0), 200)
        with open(os.path.join(folder, sorted(os.listdir(folder))[-1]), encoding='utf-8') as f:
            self.assertEqual(len(json.load(f)['other.mp4']), 5)

    def test_unreadable_marks_are_not_overwritten(self):
        path = os.path.join(self.tmp.name, 'Marks', 'marks.json'); self.save(1)
        with open(path, encoding='utf-8') as f: good = f.read()
        try:
            with open(path, 'w', encoding='utf-8') as f: f.write(good[:-5])
            self.assertEqual(self.ask('GET', '/api/marks?file=other.mp4')[0].status, 500); self.assertEqual(self.save(2), 500)
            with open(path, encoding='utf-8') as f: self.assertEqual(f.read(), good[:-5])
        finally:
            with open(path, 'w', encoding='utf-8') as f: f.write(good)

    def test_edits_are_read_for_their_own_file(self):
        self.assertEqual(json.loads(self.ask('GET', '/api/edits?file=clip.mp4')[1]), [])
        edits = [{'t': 12.5, 'text': 'The pause is cut'}]; path = os.path.join(self.tmp.name, 'Marks', 'edits.json')
        try:
            with open(path, 'w', encoding='utf-8') as f: json.dump({'clip.mp4': edits}, f)
            self.assertEqual(json.loads(self.ask('GET', '/api/edits?file=clip.mp4')[1]), edits)
            self.assertEqual(json.loads(self.ask('GET', '/api/edits?file=other.mp4')[1]), [])
            with open(path, 'w', encoding='utf-8') as f: f.write('{')
            self.assertEqual(self.ask('GET', '/api/edits?file=clip.mp4')[0].status, 500)
        finally: os.remove(path)

    @unittest.skipUnless(sys.platform == 'win32', 'Windows only')
    def test_the_cpu_transcribes_when_the_gpu_fails(self):
        for _ in range(2):
            r, data = self.ask('POST', '/api/voice?file=clip.mp4&id=a&t=1', b'sound', {'Content-Type': 'audio/webm'})
            self.assertEqual(r.status, 200); self.assertEqual(json.loads(data)['text'], 'heard on the CPU')

    def test_other_sites_and_folders_are_refused(self):
        self.assertEqual(self.ask('GET', '/api/files', headers={'Origin': 'https://example.com'})[0].status, 403)
        self.assertEqual(self.ask('GET', '/api/files', headers={'Host': 'example.com'})[0].status, 403)
        self.assertEqual(self.ask('GET', '/../server.py')[0].status, 404)


if __name__ == '__main__':
    unittest.main()
