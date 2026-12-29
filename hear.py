# Speech recognition for server.py on Windows, in a process of its own: when it stops answering, the server can close it.
# Usage: python hear.py auto|cpu. Reads paths of recordings from stdin, one per line, and answers with JSON lines on stdout.
import glob, json, os, re, shutil, site, subprocess, sys, threading, queue

LANG = os.environ.get('REVIEW_LANG') or None
PROMPT = os.environ.get('REVIEW_PROMPT') or None
NOISE = re.compile(r'субтитр|продолжение следует|DimaTorzok|Amara\.org', re.I)   # captions Whisper invents for silence and noise

def load(want):
    """faster-whisper on an NVIDIA GPU, or on the CPU without one."""
    for r in site.getsitepackages() + [site.getusersitepackages()]:
        for d in glob.glob(os.path.join(r, 'nvidia', '*', 'bin')): os.environ['PATH'] = d + os.pathsep + os.environ['PATH']
    import numpy as np
    from faster_whisper import WhisperModel
    for dev, ct in (('cuda', 'int8_float16'), ('cpu', 'int8')):
        if want == 'cpu' and dev != 'cpu': continue
        try:
            m = WhisperModel(os.environ.get('WHISPER_MODEL', 'large-v3-turbo'), device=dev, compute_type=ct)
            list(m.transcribe(np.zeros(16000, dtype=np.float32), language=LANG or 'en')[0])
            return m, dev
        except Exception as e: print('Whisper', dev, 'did not start:', e, file=sys.stderr, flush=True)
    raise RuntimeError('faster-whisper did not start')

def main():
    import numpy as np
    out = os.fdopen(os.dup(1), 'w', encoding='utf-8'); os.dup2(2, 1)   # whatever the libraries print must not get into the answers
    def say(**k): out.write(json.dumps(k) + '\n'); out.flush()
    jobs = queue.Queue()
    def read():
        for line in sys.stdin.buffer: jobs.put(line.decode('utf-8').strip())
        os._exit(0)   # the server is gone
    threading.Thread(target=read, daemon=True).start()
    model, dev = load(sys.argv[1]); say(ready=dev)
    ffmpeg = os.environ.get('FFMPEG') or shutil.which('ffmpeg') or 'ffmpeg'
    while True:
        path = jobs.get()
        try:
            pcm = subprocess.run([ffmpeg, '-loglevel', 'error', '-i', path, '-ar', '16000', '-ac', '1', '-f', 's16le', '-'], stdin=subprocess.DEVNULL, check=True, capture_output=True).stdout
            audio = np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768; say(seconds=len(audio) / 16000)
            segs = [g for g in model.transcribe(audio, language=LANG, initial_prompt=PROMPT, condition_on_previous_text=False)[0]
                    if g.no_speech_prob < 0.6 and not NOISE.search(g.text)]
            say(text=' '.join(g.text.strip() for g in segs).strip())
        except Exception as e: say(error=str(e))

if __name__ == '__main__': main()
