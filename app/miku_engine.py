"""Experimental Miku ring tracker. Offline detection is independent of Windows input."""
import cv2, numpy as np, time, csv, argparse, threading, queue
from collections import deque
from pathlib import Path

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

def detect(frame,tracks=()):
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


# Experimental image-state detector: synthetic annular templates, not a trained CNN.
def image_states(frame):
    h,w=frame.shape[:2]
    im=cv2.resize(frame,(round(w*540/h),540))
    hsv=cv2.cvtColor(im,cv2.COLOR_BGR2HSV)
    mask=cv2.inRange(hsv,(80,65,110),(120,255,255))
    gray=cv2.cvtColor(im,cv2.COLOR_BGR2GRAY)
    edges=cv2.Canny(gray,45,100)
    circles=cv2.HoughCircles(gray,cv2.HOUGH_GRADIENT,1.5,45,param1=100,param2=32,minRadius=33,maxRadius=51)
    out=[]
    if circles is None: return out
    for x,y,r in circles[0]:
        x,y,r=map(float,(x,y,r))
        if x-r*2<0 or y-r*2<0 or x+r*2>=im.shape[1] or y+r*2>=im.shape[0]: continue
        def sample(img,rr):
            return cv2.remap(img,(x+rr[:,None]*COS).astype(np.float32),(y+rr[:,None]*SIN).astype(np.float32),cv2.INTER_LINEAR)
        if np.mean(sample(mask,np.array([r*.55,r*.75]))>100)<.35: continue
        rr=np.arange(r+1,r*2.3,1)
        e=sample(edges,rr)>40
        c=sample(mask,rr)>100
        # Compare circular edge templates at successive visual phases.
        scores=np.mean(e,axis=1)+.5*np.mean(c,axis=1)
        peaks=np.where((scores[1:-1]>=scores[:-2])&(scores[1:-1]>=scores[2:]))[0]+1
        candidates=[i for i in peaks if np.mean(c[i])>.45 and np.mean(e[i])>.12]
        if not candidates: continue
        i=max(candidates,key=lambda i:scores[i])
        out.append((x,y,r,float(rr[i])))
    return out

class ImageTracker:
    def __init__(self):
        self.tracks=[]
        self.duration={}
    def update(self,frame,now,move,gap,lead):
        obs=image_states(frame)
        self.tracks=[t for t in self.tracks if now-t['seen']<.25]
        used=set(); events=[]
        for x,y,r,outer in obs:
            phase=(outer-r)/r
            choices=[(np.hypot(t['x']-x,t['y']-y),i,t) for i,t in enumerate(self.tracks) if i not in used and np.hypot(t['x']-x,t['y']-y)<55]
            if choices:
                _,i,t=min(choices,key=lambda a:a[0])
                if phase>t['phase']+.35 and (t['done'] or now-t['seen']>.05): choices=[]
            if not choices:
                t=dict(x=x,y=y,seen=now,start=now,initial=phase,phase=phase,done=False,n=0,ready=False)
                self.tracks.append(t); i=len(self.tracks)-1
            used.add(i)
            t['n']+=1
            t.update(x=x,y=y,seen=now,phase=phase)
            ready=phase<=max(gap/r,.045)
            if ready and not t['ready'] and t['initial']>.55 and t['n']>=3:
                self.duration.setdefault(move,deque(maxlen=12)).append(now-t['start'])
                t['ready']=True
            durations=self.duration.get(move,())
            predicted=t['start']+float(np.median(durations)) if len(durations)>=3 and t['initial']>.55 else None
            due=now+max(0,-lead) if ready else None
            if predicted is not None and phase<.22 and abs(predicted-now)<.08:
                due=predicted-lead
            if not t['done'] and t['n']>=3 and due is not None:
                if 'due' not in t: t['due']=due
                if now>=t['due'] and now-t['due']<.04:
                    t['done']=True; events.append((x,y,r,outer,t['due']))
            elif not ready and phase>.22: t.pop('due',None)
        return events


def main(drain,home):
    import ctypes, dxcam
    p=argparse.ArgumentParser(); p.add_argument('--toggle-vk',type=int,default=117); p.add_argument('--stop-vk',type=int,default=119); p.add_argument('--timeout',type=float,default=0); p.add_argument('--gap',type=float,default=3); p.add_argument('--ping-ms',type=float,default=0); p.add_argument('--dry',action='store_true'); p.add_argument('--method',choices=['legacy','image'],default='legacy'); args=p.parse_args()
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
    image_tracker=ImageTracker()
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
                        elif armed and now>suppress and (move is None or not any(now-t[5]<.35 for t in tracks) and not any(now-t['seen']<.35 for t in image_tracker.tracks)): move=k; deadline=now+args.timeout; tracks=[]; image_tracker.tracks.clear(); print('Waiting for orb',flush=True)
                    prev[k]=down
                for c in commands:
                    if c=='stop': running=False
                    elif c=='toggle': armed=not armed; move=None; tracks=[]; image_tracker.tracks.clear(); print('Tracking: '+str(armed),flush=True)
                if not running: break
                if not armed or move is None: time.sleep(.005); continue
                if args.timeout>0 and now>deadline: move=None; tracks=[]; print('Sequence ended / timeout',flush=True); continue
                frame=cam.get_latest_frame()
                if frame is None: continue
                hwnd=u.GetForegroundWindow(); buf=ctypes.create_unicode_buffer(256); u.GetWindowTextW(hwnd,buf,256)
                if 'roblox' not in buf.value.lower(): move=None; tracks=[]; image_tracker.tracks.clear(); continue
                fresh=previous_frame is None or not np.array_equal(frame,previous_frame)
                captured=time.perf_counter()
                if args.method=='image':
                    if fresh:
                        previous_frame=frame.copy()
                        for x,y,r,outer,due in image_tracker.update(frame,captured,move,args.gap,lead):
                            suppress=time.perf_counter()+.15
                            if not args.dry: jobs.put((move,due))
                            log.writerow([captured,move-48,x,y,r,outer,'image_ready',(time.perf_counter()-captured)*1000,due,''])
                        if image_tracker.tracks: deadline=captured+args.timeout
                    f.flush()
                    continue
                observations=detect(frame,tracks) if fresh else []
                processing_ms=(time.perf_counter()-captured)*1000
                if fresh: previous_frame=frame.copy()
                now=captured
                for x,y,r,outer in observations:
                    deadline=now+args.timeout
                    t=next((t for t in tracks if np.hypot(t[0]-x,t[1]-y)<22),None)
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
                    if not t[4] and t[7] is not None and time.perf_counter()>=t[7] and time.perf_counter()-t[5]<.08+max(0,-lead) and time.perf_counter()-t[7]<.025:
                        t[4]=True; suppress=time.perf_counter()+.15
                        event='would_press_predicted' if args.dry else 'press_predicted'
                        if not args.dry:
                            jobs.put((move,t[7])); event += '_queued'
                        log.writerow([suppress-.15,move-48,round(t[0],1),round(t[1],1),'',t[2],event]); print(f'Miku {event}: {move-48}',flush=True)
                tracks=[t for t in tracks if now-t[5]<.35+max(0,-lead)]; f.flush()
    finally:
        cam.stop()
        jobs.put(None)
        worker.join(timeout=1)
