import sys, os, json, hashlib, zipfile, tempfile, shutil, runpy, re, urllib.request
from pathlib import Path
import tkinter as tk
from tkinter import messagebox
HOME=Path(os.environ.get('LOCALAPPDATA',str(Path.home())))/'Mizu Macro'
HOME.mkdir(parents=True,exist_ok=True)
BASE=Path(getattr(sys,'_MEIPASS',Path(__file__).parent))
REPO='https://api.github.com/repos/MizuPizu/Mizu-Macro/releases/latest'
FILES={'mizu.py','engine.py','miku_engine.py','verifier.py','art.png','mizu.ico','version.json'}
STATE=HOME/'active-version.json'
def version(p): return json.loads((p/'version.json').read_text())['version']
def verkey(v):
    if not re.fullmatch(r'\d+\.\d+\.\d+',v): raise ValueError('Invalid version')
    return tuple(map(int,v.split('.')))
def active():
    try:
        v=json.loads(STATE.read_text())['version']; verkey(v); p=HOME/'versions'/v
        if all((p/f).is_file() for f in FILES): return p
    except (OSError,ValueError,KeyError): pass
    return BASE/'app'
def select(v):
    tmp=STATE.with_suffix('.tmp'); tmp.write_text(json.dumps({'version':v})); os.replace(tmp,STATE)
def fetch(url,limit):
    if not url.startswith(('https://api.github.com/','https://github.com/MizuPizu/Mizu-Macro/releases/download/')): raise ValueError('Unexpected download URL')
    with urllib.request.urlopen(urllib.request.Request(url,headers={'User-Agent':'Mizu-Macro-Updater','Accept':'application/vnd.github+json'}),timeout=8) as r:
        data=r.read(limit+1)
    if len(data)>limit: raise ValueError('Download too large')
    return data
def install(data,expected):
    import io
    verkey(expected); dest=HOME/'versions'/expected; dest.parent.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as td:
        p=Path(td)/'app'; p.mkdir()
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            if set(z.namelist())!=FILES or len(z.namelist())!=len(FILES) or sum(i.file_size for i in z.infolist())>30_000_000: raise ValueError('Invalid package contents')
            for f in FILES: (p/f).write_bytes(z.read(f))
        if version(p)!=expected: raise ValueError('Version mismatch')
        for f in p.glob('*.py'): compile(f.read_bytes(),str(f),'exec')
        if dest.exists(): raise ValueError('Version already installed; publish a new version number')
        os.replace(p,dest)
    select(expected); return dest
def check(p):
    release=json.loads(fetch(REPO,2_000_000)); v=release['tag_name'].removeprefix('v')
    if verkey(v)<=verkey(version(p)): return p
    assets={a['name']:a for a in release['assets']}; a=assets['mizu-update.zip']; digest=a.get('digest','')
    if not isinstance(digest,str) or not re.fullmatch(r'sha256:[a-f0-9]{64}',digest): raise ValueError('GitHub SHA-256 digest unavailable')
    if not messagebox.askyesno('Mizu Macro',f'Update {version(p)} → {v}?'): return p
    data=fetch(a['browser_download_url'],30_000_000)
    if 'sha256:'+hashlib.sha256(data).hexdigest()!=digest: raise ValueError('Download integrity check failed')
    return install(data,v)
def main():
    p=active(); child='--engine' in sys.argv or '--miku' in sys.argv
    if not child:
        root=tk.Tk(); root.withdraw()
        if '--rollback' in sys.argv:
            if STATE.exists(): STATE.unlink()
            p=active(); sys.argv.remove('--rollback')
        else:
            try: p=check(p)
            except Exception as e: print('Update unavailable:',e,flush=True)
        root.destroy()
    sys.path.insert(0,str(p)); runpy.run_path(str(p/'mizu.py'),run_name='__main__')
if __name__=='__main__': main()
