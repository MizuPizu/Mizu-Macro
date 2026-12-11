"""Experimental Miku ring tracker. Offline detection is independent of Windows input."""
import cv2, numpy as np, time, csv, argparse, threading, queue
from collections import deque
from pathlib import Path

"""Experimental hybrid timing core; timestamps in seconds, gaps in 540p pixels."""
import numpy as np
import cv2
from collections import deque

FAST, SLOW = 108.0, 76.8

class HybridTrack:
    def __init__(self):
        self.samples = deque(maxlen=16)
        self.deadline = None
        self.speed = None
        self.fired = False
    def observe(self, t, gap, confidence=1.0):
        if self.fired or confidence < .45 or not np.isfinite([t,gap]).all() or not 0 <= gap <= 65:
            return self.deadline
        if self.samples and t <= self.samples[-1][0]:
            return self.deadline
        if self.deadline is not None and abs(gap-max(0,(self.deadline-t)*self.speed)) > 5:
            return self.deadline
        self.samples.append((t,gap))
        if len(self.samples)<8 or t-self.samples[0][0]<.05:
            return self.deadline
        a=np.array(self.samples); dt=a[:,0,None]-a[None,:,0]; dg=a[None,:,1]-a[:,1,None]
        slopes=dg[dt>=.025]/dt[dt>=.025]
        if not len(slopes): return self.deadline
        measured=float(np.median(slopes))
        if not 55 <= measured <= 130: return self.deadline
        prior=FAST if measured>90 else SLOW
        speed=.65*measured+.35*prior
        ends=a[:,0]+a[:,1]/speed
        target=float(np.median(ends))
        if np.median(abs(ends-target))*speed>2: return self.deadline
        self.speed=speed
        self.deadline=target if self.deadline is None else .7*self.deadline+.3*target
        return self.deadline
    def due(self, now, offset_ms=0):
        if not self.fired and self.deadline is not None and now>=self.deadline-offset_ms/1000:
            self.fired=True
            return True
        return False

def polar_gap(frame,x,y,r,expected=None):
    """Estimate ring gap from circumferential grayscale contrast; 540p input."""
    gray=cv2.cvtColor(frame,cv2.COLOR_BGR2GRAY) if frame.ndim==3 else frame
    radii=np.arange(r+1,r+42,.5,dtype=np.float32)
    theta=np.arange(128,dtype=np.float32)*2*np.pi/128
    xx=(x+radii[:,None]*np.cos(theta)).astype(np.float32)
    yy=(y+radii[:,None]*np.sin(theta)).astype(np.float32)
    if xx.min()<0 or yy.min()<0 or xx.max()>=gray.shape[1]-1 or yy.max()>=gray.shape[0]-1:return None
    p=cv2.remap(gray,xx,yy,cv2.INTER_LINEAR).astype(np.float32)
    edge=np.maximum(abs(p[2:-2]-p[:-4]),abs(p[2:-2]-p[4:]))
    support=(edge>14).mean(axis=1); gaps=radii[2:-2]-r
    score=support.copy()
    if expected is not None: score-=.025*abs(gaps-expected)
    i=int(np.argmax(score))
    if support[i]<.45:return None
    return float(gaps[i]),float(support[i])


ANGLES=np.linspace(0,2*np.pi,128,endpoint=False)
COS=np.cos(ANGLES); SIN=np.sin(ANGLES)

def ring(gray,mask,x,y,r,prior=None):
    radii=np.arange(max(r+0.5,prior-18 if prior is not None else r+0.5),min(r*2.5,prior+4 if prior is not None else 110),.5)
    if len(radii)<3: return None
    def sample(im,rr):
        return cv2.remap(im,(x+rr[:,None]*COS).astype(np.float32),(y+rr[:,None]*SIN).astype(np.float32),cv2.INTER_LINEAR)
    mid=sample(gray,radii).astype(float)
    left=sample(gray,radii-2).astype(float); right=sample(gray,radii+2).astype(float)
    contrast=np.maximum(abs(mid-left),abs(mid-right))
    cyan=sample(mask,radii)>100
    # Require support across the circumference rather than isolated bright arcs.
    support=np.mean((contrast>12)&cyan,axis=1)
    coverage=np.mean(cyan,axis=1)
    score=support+.35*coverage
    peaks=np.where((score[1:-1]>=score[:-2])&(score[1:-1]>=score[2:]))[0]+1
    peaks=[i for i in peaks if coverage[i]>.45 and support[i]>.20]
    if not peaks: return None
    i=max(peaks,key=lambda i:score[i]-(.008*abs(radii[i]-prior) if prior is not None else 0))
    return float(radii[i])

def detect(frame,tracks=(),hybrid=False):
    h,w=frame.shape[:2]
    small=cv2.resize(frame,(round(w*540/h),540))
    hsv=cv2.cvtColor(small,cv2.COLOR_BGR2HSV)
    gray=cv2.cvtColor(small,cv2.COLOR_BGR2GRAY)
    mask=cv2.inRange(hsv,(85,80,100),(115,255,255))
    filled=cv2.morphologyEx(mask,cv2.MORPH_CLOSE,np.ones((5,5),np.uint8))
    contours,_=cv2.findContours(filled,cv2.RETR_LIST,cv2.CHAIN_APPROX_SIMPLE)
    cores=[]
    for c in contours:
        (x,y),r=cv2.minEnclosingCircle(c)
        if 33<r<51 and cv2.contourArea(c)/(np.pi*r*r)>.65:
            cores.append((x,y,r))
    out=[]
    for x,y,r in cores:
        if any(np.hypot(x-a,y-b)<22 for a,b,_,_ in out): continue
        t=min(tracks,key=lambda t:np.hypot(t[0]-x,t[1]-y),default=None)
        prior=t[2] if t is not None and np.hypot(t[0]-x,t[1]-y)<22 and not t[4] else None
        outer=ring(gray,mask,x,y,r,prior)
        if hybrid:
            p=polar_gap(gray,x,y,r,None if prior is None else prior-r)
            if p is not None and (outer is None or abs(r+p[0]-outer)<4): outer=r+p[0]
        if outer is not None: out.append((x,y,r,outer))
    for t in tracks:
        if t[4] or time.perf_counter()-t[5]>.08: continue
        x,y,r=t[0],t[1],t[8]
        if any(np.hypot(x-a,y-b)<22 for a,b,_,_ in out): continue
        xx=np.rint(x+r*.55*COS).astype(int); yy=np.rint(y+r*.55*SIN).astype(int)
        if np.mean(mask[np.clip(yy,0,mask.shape[0]-1),np.clip(xx,0,mask.shape[1]-1)]>0)<.30: continue
        outer=ring(gray,mask,x,y,r,t[2])
        if outer is not None: out.append((x,y,r,outer))
    return out


def main(drain,home):
    import ctypes, dxcam
    p=argparse.ArgumentParser(); p.add_argument('--toggle-vk',type=int,default=117); p.add_argument('--stop-vk',type=int,default=119); p.add_argument('--timeout',type=float,default=0); p.add_argument('--gap',type=float,default=3); p.add_argument('--ping-ms',type=float,default=0); p.add_argument('--dry',action='store_true'); p.add_argument('--mode',choices=['legacy','hybrid'],default='legacy'); args=p.parse_args()
    if not -250<=args.ping_ms<=250: p.error('Ping adjustment must be between -250 and 250 ms')
    lead=args.ping_ms/1000
    from ctypes import wintypes
    class KEYBDINPUT(ctypes.Structure):
        _fields_=[('wVk',wintypes.WORD),('wScan',wintypes.WORD),('dwFlags',wintypes.DWORD),('time',wintypes.DWORD),('dwExtraInfo',ctypes.c_size_t)]
    class MOUSEINPUT(ctypes.Structure):
        _fields_=[('dx',wintypes.LONG),('dy',wintypes.LONG),('mouseData',wintypes.DWORD),('dwFlags',wintypes.DWORD),('time',wintypes.DWORD),('dwExtraInfo',ctypes.c_size_t)]
    class INPUTUNION(ctypes.Union):
        _fields_=[('ki',KEYBDINPUT),('mi',MOUSEINPUT)]
    class INPUT(ctypes.Structure):
        _fields_=[('type',wintypes.DWORD),('data',INPUTUNION)]
    u=ctypes.WinDLL('user32',use_last_error=True)
    u.SendInput.argtypes=[wintypes.UINT,ctypes.POINTER(INPUT),ctypes.c_int]
    u.SendInput.restype=wintypes.UINT
    def press_key(vk):
        scan=u.MapVirtualKeyW(vk,0)
        def send(flags):
            packet=INPUT(1,INPUTUNION(ki=KEYBDINPUT(0,scan,flags,0,0)))
            ctypes.set_last_error(0)
            result=u.SendInput(1,ctypes.byref(packet),ctypes.sizeof(packet))
            return result,ctypes.get_last_error()
        down=send(8)
        up=send(10)
        print(f'Miku SendInput down={down} up={up}',flush=True)
        return down[0]==1 and up[0]==1
    jobs=queue.Queue(); results=queue.Queue()
    pending={}; pending_lock=threading.Lock()
    armed=False; running=True; tracks=[]; move=None
    def scheduler():
        while running:
            now=time.perf_counter()
            with pending_lock:
                for ident,(track,vk,target,owner) in list(pending.items()):
                    if not armed or tracks is not owner or move!=vk:
                        pending.pop(ident,None); continue
                    if now>=target:
                        pending.pop(ident,None)
                        track[4]=True
                        if not args.dry and now-target<.035: jobs.put((vk,target))
            time.sleep(.001)
    threading.Thread(target=scheduler,daemon=True).start()
    def input_worker():
        while True:
            job=jobs.get()
            if job is None: return
            vk,scheduled=job
            actual=time.perf_counter()
            hwnd=u.GetForegroundWindow(); title=ctypes.create_unicode_buffer(256); u.GetWindowTextW(hwnd,title,256)
            ok=armed and running and 'roblox' in title.value.lower() and actual-scheduled<.035 and press_key(vk)
            results.put((actual,vk,scheduled,ok))
    worker=threading.Thread(target=input_worker,daemon=True); worker.start()
    cam=dxcam.create(output_color='BGR'); cam.start(target_fps=120,video_mode=False)
    armed=False; move=None; deadline=0; tracks=[]; prev={}; suppress=0; running=True
    previous_frame=None
    print('Capture started',flush=True)
    try:
        with open(Path(home)/time.strftime('miku_%Y%m%d_%H%M%S.csv'),'w',newline='') as f:
            log=csv.writer(f); log.writerow(['time','move','x','y','orb_radius','ring_radius','event','processing_ms','scheduled_time','input_delay_ms'])
            while running:
                now=time.perf_counter(); commands=drain()
                while not results.empty():
                    actual,vk,scheduled,ok=results.get_nowait()
                    log.writerow([actual,vk-48,'','','','', 'input_sent' if ok else 'input_failed','',scheduled,(actual-scheduled)*1000])
                for k in (args.toggle_vk,args.stop_vk,49,51):
                    down=bool(u.GetAsyncKeyState(k)&0x8000)
                    if down and not prev.get(k):
                        if k==args.toggle_vk: commands.append('toggle')
                        elif k==args.stop_vk: commands.append('stop')
                        elif armed and now>suppress and (move is None or not any(now-t[5]<.35 for t in tracks)): move=k; deadline=now+args.timeout; tracks=[]; print('Waiting for orb',flush=True)
                    prev[k]=down
                for c in commands:
                    if c=='stop': running=False
                    elif c=='toggle': armed=not armed; move=None; tracks=[]; print('Tracking: '+str(armed),flush=True)
                if not running: break
                if not armed or move is None: time.sleep(.005); continue
                if args.timeout>0 and now>deadline: move=None; tracks=[]; print('Sequence ended / timeout',flush=True); continue
                frame=cam.get_latest_frame()
                if frame is None: continue
                hwnd=u.GetForegroundWindow(); buf=ctypes.create_unicode_buffer(256); u.GetWindowTextW(hwnd,buf,256)
                if 'roblox' not in buf.value.lower(): move=None; tracks=[]; continue
                fresh=previous_frame is None or not np.array_equal(frame,previous_frame)
                captured=time.perf_counter()
                observations=detect(frame,tracks,args.mode=='hybrid') if fresh else []
                processing_ms=(time.perf_counter()-captured)*1000
                if fresh: previous_frame=frame.copy()
                now=captured
                for x,y,r,outer in observations:
                    deadline=now+args.timeout
                    t=next((t for t in tracks if np.hypot(t[0]-x,t[1]-y)<22),None)
                    if args.mode=='hybrid':
                        if t is None:
                            t=[x,y,outer,0,False,now,deque(maxlen=7),None,r,HybridTrack()]; tracks.append(t)
                        if t[4]: continue
                        t[0],t[1],t[2],t[5]=x,y,outer,now
                        target=t[9].observe(now,max(0,outer-r))
                        if target is not None:
                            target-=args.gap/t[9].speed+lead
                            with pending_lock:
                                if not t[4]: pending[id(t)]=(t,move,target,tracks)
                        log.writerow([now,move-48,x,y,r,outer,'hybrid_track',processing_ms,target,''])
                        continue
                    if t is None: t=[x,y,outer,0,False,now,deque(maxlen=7),None,r]; tracks.append(t)
                    else:
                        if outer>t[2]+4 or (now-t[5]<.025 and t[2]-outer>18):
                            t[7]=None
                            continue
                        if outer<t[2]-.4: t[3]+=1
                        t[0],t[1]=x,y
                        t[2]=outer; t[5]=now
                    if not t[6] or abs((outer-t[8])-t[6][-1][1])>=.5:
                        t[6].append((now,outer-t[8]))
                    t[6]=deque(((a,b) for a,b in t[6] if now-a<.25),maxlen=7)
                    if outer-r>args.gap: t[7]=None
                    if len(t[6])>=3 and t[3]>=2:
                        ts=np.array([a for a,b in t[6]]); gaps=np.array([b for a,b in t[6]])
                        if ts[-1]-ts[0]>.025:
                            weights=np.linspace(.5,1,len(ts))
                            slopes=[(gaps[i]-gaps[j])/(ts[j]-ts[i]) for i in range(len(ts)) for j in range(i+1,len(ts)) if ts[j]-ts[i]>.015]
                            speed=float(np.median(slopes)) if slopes else 0
                            if 15<speed<500 and gaps[-1]>args.gap:
                                residual=np.max(np.abs(gaps-np.polyval(np.polyfit(ts-ts[0],gaps,1,w=weights),ts-ts[0])))
                                eta=(gaps[-1]-args.gap)/speed
                                if residual<=3 and eta<=.09+max(0,lead): t[7]=ts[-1]+eta-lead
                                else: t[7]=None
                    event='track'
                    if not t[4] and t[3]>=2 and 0<=outer-r<=args.gap and t[7] is None:
                        t[7]=now+max(0,-lead)
                    log.writerow([now,move-48,round(x,1),round(y,1),round(r,2),outer,event,processing_ms,t[7],''])
                for t in tracks:
                    if args.mode=='hybrid': continue
                    if not t[4] and t[7] is not None and time.perf_counter()>=t[7] and time.perf_counter()-t[5]<.08+max(0,-lead) and time.perf_counter()-t[7]<.025:
                        t[4]=True; suppress=time.perf_counter()+.15
                        event='would_press_predicted' if args.dry else 'press_predicted'
                        if not args.dry:
                            jobs.put((move,t[7])); event += '_queued'
                        log.writerow([suppress-.15,move-48,round(t[0],1),round(t[1],1),'',t[2],event]); print(f'Miku {event}: {move-48}',flush=True)
                tracks[:]=[t for t in tracks if now-t[5]<.55+max(0,-lead)]; f.flush()
    finally:
        running=False
        cam.stop()
        jobs.put(None)
        worker.join(timeout=1)
