import tkinter as tk
from tkinter import messagebox
from PIL import Image, ImageTk, ImageOps
import sys, os, subprocess, threading, queue, json
from pathlib import Path
BASE=Path(__file__).resolve().parent
HOME=Path(os.environ.get('LOCALAPPDATA',str(Path.home())))/'Mizu Macro'
HOME.mkdir(parents=True,exist_ok=True)
if '--engine' in sys.argv or '--miku' in sys.argv:
    import engine
    is_miku='--miku' in sys.argv
    engine.__file__=str(HOME/'engine.py')
    sys.argv=[sys.argv[0]]+sys.argv[sys.argv.index('--miku' if is_miku else '--engine')+1:]
    commands=queue.Queue()
    def listen():
        for line in sys.stdin: commands.put(line.strip())
        commands.put('stop')
    def drain():
        out=[]
        while not commands.empty(): out.append(commands.get_nowait())
        return out
    threading.Thread(target=listen,daemon=True).start()
    if is_miku:
        import miku_engine
        miku_engine.main(drain,HOME)
    else: engine.main(drain)
    raise SystemExit
from tkinter import ttk, font as tkfont
from PIL import ImageDraw
root=tk.Tk(); root.title('Mizu Macro! — V2.3.0'); root.geometry('1120x760'); root.minsize(850,700)
try: root.iconbitmap(str(BASE/'mizu.ico'))
except tk.TclError: pass
art=Image.open(BASE/'art.png').convert('RGB')
family=next((f for f in ('Comic Sans MS','Trebuchet MS','Segoe UI','DejaVu Sans') if f in tkfont.families()),'TkDefaultFont')
canvas=tk.Canvas(root,highlightthickness=0,bg='#16465d'); canvas.pack(fill='both',expand=True)
style=ttk.Style(root); style.theme_use('clam'); style.configure('Mizu.TCombobox',fieldbackground='#286178',background='#a9e0ce',foreground='#e3f5ef'); style.map('Mizu.TCombobox',fieldbackground=[('readonly','#286178')],foreground=[('readonly','#e3f5ef')])
q=queue.Queue(); proc=None; closing=False; status=tk.StringVar(value='OFFLINE'); tab=tk.StringVar(value='Nanami')
keymap={**{f'F{i}':111+i for i in range(1,13)},**{chr(i):i for i in range(65,91)},**{str(i):48+i for i in range(10)},'Mouse 4':5,'Mouse 5':6,'Insert':45,'Delete':46,'Home':36,'End':35,'Page Up':33,'Page Down':34,'Space':32,'Escape':27,'Left Shift':160,'Right Shift':161,'Left Ctrl':162,'Right Ctrl':163,'Left Alt':164,'Right Alt':165}
settings={'ping':'35','lead':'0','tol':'1','key':'F6','stop':'F8','miku_timeout':'0','miku_gap':'3','miku_ping':'0','miku_method':'legacy'}
try:
    loaded=json.loads((HOME/'settings.json').read_text()); settings.update({k:str(loaded[k]) for k in settings if k in loaded})
except (OSError,ValueError,TypeError): pass
if any(settings[k] not in keymap for k in ('key','stop')) or len({settings[k] for k in ('key','stop')})!=2:
    settings.update(key='F6',stop='F8')
vars={k:tk.StringVar(value=v) for k,v in settings.items()}
def save(kind='Settings'):
    try:
        if kind=='Nanami':
            p,l,t=[float(vars[k].get()) for k in ('ping','lead','tol')]
            if not (0<=p<=500 and -20<=l<=20 and .2<=t<=3): raise ValueError('Invalid Nanami timing settings')
        if kind=='Miku':
            timeout=float(vars['miku_timeout'].get()); gap=float(vars['miku_gap'].get())
            if not (0<=timeout<float('inf')): raise ValueError('Timeout must be zero or a positive number')
            if not -250<=float(vars['miku_ping'].get())<=250: raise ValueError('Ping adjustment must be between -250 and 250 ms')
            if not (0<=gap<=15): raise ValueError('Ring gap must be between 0 and 15')
            if any(vars[k].get() in ('1','3') for k in ('key','stop')): raise ValueError('Miku hotkeys cannot be 1 or 3')
        if any(vars[k].get() not in keymap for k in ('key','stop')) or vars['key'].get()==vars['stop'].get(): raise ValueError('Invalid or duplicate hotkeys')
        (HOME/'settings.json').write_text(json.dumps({k:v.get() for k,v in vars.items()},indent=2)); return True
    except (ValueError,OSError) as e: messagebox.showerror('Settings',str(e)); return False
stats=dict(critical=0,black_flash=0,failed=0,uncertain=0,streak=0,best=0,timing_failure=0,missed_input=0,streak_failure=0)
history=[]
widgets=[]
photos=[]
buttons=[]
def append(s):
    history.append(s)
    if len(history)>300: del history[:-300]
    refresh_log()
def refresh_log():
    canvas.itemconfigure('logtext',text='\n'.join(history[-4:]))
def text(x,y,t,size=12,color='#e4f5ee',bold=False,anchor='nw',tag=''):
    return canvas.create_text(x,y,text=t,fill=color,font=(family,size,'bold' if bold else 'normal'),anchor=anchor,tags=tag)
def pill_image(w,h,color,edge):
    scale=3; im=Image.new('RGBA',(w*scale,h*scale)); d=ImageDraw.Draw(im); d.rounded_rectangle((1*scale,4*scale,(w-1)*scale,(h-1)*scale),radius=(h//2)*scale,fill=(8,35,49,145)); d.rounded_rectangle((1*scale,0,(w-1)*scale,(h-5)*scale),radius=((h-5)//2)*scale,fill=color,outline=edge,width=2*scale); return ImageTk.PhotoImage(im.resize((w,h),Image.Resampling.LANCZOS))
def button(x,y,w,h,t,cmd,active=False):
    normal=pill_image(w,h,'#f0b8df' if active else '#a9e0ce','#f9d4ec' if active else '#d5f5e7'); hover=pill_image(w,h,'#f9d4ec' if active else '#d5f5e7','#f5e3f0'); photos.extend([normal,hover]); tag='button'+str(len(buttons)); buttons.append(tag); item=canvas.create_image(x,y,image=normal,anchor='nw',tags=tag); text(x+w/2,y+(h-5)/2,t,11,'#24495a',True,'center',tag); canvas.tag_bind(tag,'<Enter>',lambda e: (canvas.itemconfigure(item,image=hover),canvas.configure(cursor='hand2'))); canvas.tag_bind(tag,'<Leave>',lambda e: (canvas.itemconfigure(item,image=normal),canvas.configure(cursor=''))); canvas.tag_bind(tag,'<Button-1>',lambda e:cmd())
def field(x,y,w,k,combo=False):
    if combo: obj=ttk.Combobox(canvas,textvariable=vars[k],values=list(keymap),state='readonly',style='Mizu.TCombobox')
    else: obj=tk.Entry(canvas,textvariable=vars[k],bg='#286178',fg='#e4f5ee',insertbackground='#e4f5ee',relief='flat',font=(family,11))
    widgets.append(obj); canvas.create_window(x,y,window=obj,width=w,height=28,anchor='nw')
def switch_miku():
    if proc and proc.poll() is None:
        messagebox.showinfo('Miku','Stop the engine before switching.')
        return
    vars['miku_method'].set('image' if vars['miku_method'].get()=='legacy' else 'legacy')
    save('Miku'); render()
def show(name):
    tab.set(name); render()
def render(event=None):
    w,h=canvas.winfo_width(),canvas.winfo_height()
    if w<10 or h<10:return
    for obj in widgets: obj.destroy()
    widgets.clear(); canvas.delete('all'); photos.clear(); buttons.clear()
    # Cover the window without distorting the artwork; right anchor protects mascot.
    img=ImageOps.fit(art,(w,h),Image.Resampling.LANCZOS,centering=(1,.5)); photo=ImageTk.PhotoImage(img); photos.append(photo); canvas.create_image(0,0,image=photo,anchor='nw')
    text(26,20,'Mizu Macro!',26,bold=True); text(w-24,35,'V2.3.0  /  NANAMI V5.2',10,anchor='ne')
    x=24
    for name,bw in [('Nanami',112),('Miku',146),('Settings',110),('Statistics',146)]:
        button(x,79,bw,43,name,lambda n=name:show(n),tab.get()==name); x+=bw+8
    button(w-135,79,111,43,'Open logs',lambda:os.startfile(HOME))
    name=tab.get(); text(35,148,name.upper(),19,'#f5b2df',True)
    if name=='Nanami':
        text(35,190,status.get(),17,'#a9e0ce' if status.get()=='ARMED' else '#f5b2df',True,tag='status'); text(35,226,'Black Flash  /  V5.2',12)
        bw=min(350,int(w*.40))
        for i,(t,c) in enumerate([('Start engine',start),('Arm / disarm',lambda:send('toggle') if active_engine=='Nanami' else None),('Stop engine',lambda:send('stop'))]): button(35,265+i*58,bw,49,t,c,i==1)
        for i,(k,label) in enumerate([('ping','Reference ping (ms)'),('lead','Prediction lead (ms)'),('tol','Alignment tolerance (%)')]):
            y=440+i*32; text(35,y+5,label,10); field(235,y,90,k)
        button(35,542,180,38,'Save settings',lambda:save('Nanami'))
    elif name=='Miku':
        text(35,190,status.get() if active_engine=='Miku' else 'OFFLINE',17,'#a9e0ce',True,tag='status')
        button(35,220,320,38,'Engine: '+('Image / timer' if vars['miku_method'].get()=='image' else 'Legacy')+' (switch)',switch_miku)
        bw=min(350,int(w*.40))
        button(35,265,bw,49,'Start Miku',lambda:start('Miku'),True)
        button(35,323,bw,49,'Arm / disarm',lambda:send('toggle') if active_engine=='Miku' else None)
        button(35,381,bw,49,'Stop engine',lambda:send('stop'))
        text(35,450,'Timeout (0 = off)'); field(235,445,90,'miku_timeout')
        text(35,485,'Ring gap (540p px)'); field(235,480,90,'miku_gap')
        text(35,520,'Ping adjustment (ms)'); field(235,515,90,'miku_ping')
        button(35,550,180,38,'Save settings',lambda:save('Miku'))
    elif name=='Statistics':
        text(35,190,'Nanami / session verification',12)
        text(35,226,'Critical hit progression',11,'#a9e0ce',True)
        for i in range(6):
            pic=pill_image(43,22,'#a9e0ce' if i<stats['streak'] else '#315d6e','#83b9b7'); photos.append(pic); canvas.create_image(35+i*48,252,image=pic,anchor='nw')
        text(35,283,'Black Flash ready' if stats['streak']>=6 else f"{stats['streak']} / 6 critical hits",11)
        good=stats['critical']+stats['black_flash']; total=good+stats['failed']
        accuracy=f'{100*good/total:.1f}%' if total else '—'
        for i,(label,value) in enumerate([('Verified attempt accuracy',accuracy),('Total attempts',total+stats['uncertain']),('Critical hits',stats['critical']),('Black Flashes',stats['black_flash']),('Timing / missed input',f"{stats['timing_failure']} / {stats['missed_input']}"),('Streak / uncertain',f"{stats['streak_failure']} / {stats['uncertain']}"),('Current / best streak',f"{stats['streak']} / {stats['best']}")]):
            y=310+i*29; text(35,y,label,11); text(310,y,str(value),15,'#f5b2df',True,anchor='ne')
        text(35,520,'Uncertain excluded from accuracy; detected bars only.',9)
    elif name=='Settings':
        for i,(k,t) in enumerate([('key','Activate / deactivate'),('stop','Emergency stop')]):
            y=190+i*43; text(35,y+5,t,10); field(235,y,135,k,True)
        button(35,295,180,43,'Save settings',lambda:save('Settings')); text(35,346,'Restart engine to apply changes.',10)
    else: text(35,210,'Reserved for a future macro.',13)
    text(35,h-112,'Activity log',11,'#a9e0ce',True); text(35,h-87,'',10,tag='logtext'); refresh_log()
def update_status(*args):
    canvas.itemconfigure('status',text=status.get(),fill='#a9e0ce' if status.get()=='ARMED' else '#f5b2df')
status.trace_add('write',update_status)
def send(s):
    if proc and proc.poll() is None:
        try: proc.stdin.write(s+'\n'); proc.stdin.flush()
        except OSError: pass
active_engine=None
def start(kind="Nanami",dry=False):
    global proc,active_engine
    if proc and proc.poll() is None: return
    if not save(kind): return
    cmd=[sys.executable] if getattr(sys,'frozen',False) else [sys.executable,str(Path(__file__).resolve())]
    hotkeys=['--toggle-vk',str(keymap[vars['key'].get()]),'--stop-vk',str(keymap[vars['stop'].get()])]
    if kind=='Miku':
        cmd+=['--miku','--method',vars['miku_method'].get()]+hotkeys+['--timeout',vars['miku_timeout'].get(),'--gap',vars['miku_gap'].get(),'--ping-ms',vars['miku_ping'].get()]+(['--dry'] if dry else [])
    else:
        cmd+=['--engine','--ping-ms',vars['ping'].get(),'--lead-ms',vars['lead'].get(),'--tolerance',str(float(vars['tol'].get())/100)]+hotkeys
    try: proc=subprocess.Popen(cmd,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0),env={**os.environ,'PYTHONUNBUFFERED':'1'})
    except OSError as e: messagebox.showerror('Launch failed',str(e)); return
    active_engine=kind
    if kind=='Nanami': stats.update({k:0 for k in stats})
    status.set('STARTING'); p=proc; render()
    if tab.get()=='Statistics': render()
    def reader():
        for line in p.stdout: q.put(line.rstrip())
        q.put('ENGINE EXITED')
    threading.Thread(target=reader,daemon=True).start()
def poll():
    while not q.empty():
        s=q.get()
        if s.startswith("VERIFY "):
            stats.update(json.loads(s[7:])); append("Hit verification updated")
            if tab.get()=="Statistics": render()
            continue
        append(s)
        if 'Capture started' in s or 'Tracking: False' in s: status.set('DISARMED')
        elif 'Tracking: True' in s: status.set('ARMED')
        elif s=='ENGINE EXITED': status.set('OFFLINE')
    if closing and (not proc or proc.poll() is not None): root.destroy(); return
    root.after(100,poll)
def close():
    global closing
    closing=True; send('stop')
root.protocol('WM_DELETE_WINDOW',close)
canvas.bind('<Configure>',render)
poll(); root.mainloop()
