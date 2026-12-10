"""Experimental Miku ring tracker. Offline detection is independent of Windows input."""
import cv2, numpy as np, time, csv, argparse, threading, queue
from collections import deque
from pathlib import Path

ANGLES=np.linspace(0,2*np.pi,96,endpoint=False)
COS=np.cos(ANGLES); SIN=np.sin(ANGLES)
def radial(mask,x,y,r,edge=None,limit=None):
    radii=np.arange(max(1,round(r)+1),min(110,round(r*2.5)))
    xs=np.rint(x+radii[:,None]*COS).astype(int)
    ys=np.rint(y+radii[:,None]*SIN).astype(int)
    valid=(xs>=0)&(xs<mask.shape[1])&(ys>=0)&(ys<mask.shape[0])
    scores=np.mean((mask[np.clip(ys,0,mask.shape[0]-1),np.clip(xs,0,mask.shape[1]-1)]>0)&valid,axis=1)
    if edge is not None:
        es=np.mean((edge[np.clip(ys,0,mask.shape[0]-1),np.clip(xs,0,mask.shape[1]-1)]>0)&valid,axis=1)
        scores=np.maximum(scores*(.65+.35*es),es*.85)
    # A thin circular band must contrast with its radial neighbours.
    contrast=scores-np.minimum(np.r_[scores[:1],scores[:-1]],np.r_[scores[1:],scores[-1:]])
    candidates=radii[(scores>.55)&(contrast>.035)&(radii<=limit if limit is not None else True)]
    if not len(candidates): return None
    i=int(np.where(radii==candidates[-1])[0][0])
    if i+1<len(scores) and scores[i]>scores[i+1]:
        return float(radii[i]+np.clip((scores[i]-.55)/(scores[i]-scores[i+1]),0,1))
    return float(radii[i])

def detect(frame,tracks=()):
    h,w=frame.shape[:2]; scale=540/h
    small=cv2.resize(frame,(round(w*scale),540)); hsv=cv2.cvtColor(small,cv2.COLOR_BGR2HSV)
    mask=cv2.inRange(hsv,(85,100,125),(110,255,255))
    edge=cv2.Canny(cv2.cvtColor(small,cv2.COLOR_BGR2GRAY),45,110)
    edge=cv2.dilate(edge,np.ones((3,3),np.uint8))
    filled=cv2.morphologyEx(mask,cv2.MORPH_CLOSE,np.ones((5,5),np.uint8))
    contours,_=cv2.findContours(filled,cv2.RETR_LIST,cv2.CHAIN_APPROX_SIMPLE)
    out=[]
    for c in contours:
        area=cv2.contourArea(c); (x,y),r=cv2.minEnclosingCircle(c)
        if not 33<r<51 or area/(np.pi*r*r)<.65: continue
        x0=max(0,int(x-r)); x1=min(mask.shape[1],int(x+r)+1)
        y0=max(0,int(y-r)); y1=min(mask.shape[0],int(y+r)+1)
        yy,xx=np.ogrid[y0:y1,x0:x1]
        if np.mean(mask[y0:y1,x0:x1][(xx-x)**2+(yy-y)**2<(r*.8)**2]>0)<.35: continue
        outer=radial(mask,x,y,r)
        if outer is None or any(np.hypot(x-a,y-b)<20 for a,b,_,_ in out): continue
        out.append((x,y,r,outer))
    for t in tracks:
        x,y,r=t[0],t[1],t[8]
        if t[4] or any(np.hypot(x-a,y-b)<22 for a,b,_,_ in out): continue
        if t[5]+.055<time.perf_counter(): continue
        # Require the cyan orb core to remain present before reusing its centre.
        xx=np.rint(x+r*.55*COS).astype(int); yy=np.rint(y+r*.55*SIN).astype(int)
        if np.mean(mask[np.clip(yy,0,mask.shape[0]-1),np.clip(xx,0,mask.shape[1]-1)]>0)<.30: continue
        outer=radial(mask,x,y,r,edge,t[2]+2)
        if outer is not None and r+1<=outer<=t[2]+2:
            out.append((x,y,r,outer))
    return out

def main(drain,home):
    import ctypes, dxcam
    p=argparse.ArgumentParser(); p.add_argument('--toggle-vk',type=int,default=117); p.add_argument('--stop-vk',type=int,default=119); p.add_argument('--timeout',type=float,default=0); p.add_argument('--gap',type=float,default=3); p.add_argument('--ping-ms',type=float,default=0); p.add_argument('--dry',action='store_true'); args=p.parse_args()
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
        time.sleep(.035)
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
                observations=detect(frame,tracks) if fresh else []
                processing_ms=(time.perf_counter()-captured)*1000
                if fresh: previous_frame=frame.copy()
                now=captured
                for x,y,r,outer in observations:
                    deadline=now+args.timeout
                    t=next((t for t in tracks if np.hypot(t[0]-x,t[1]-y)<22),None)
                    if t is None: t=[x,y,outer,0,False,now,deque(maxlen=7),None,r]; tracks.append(t)
                    else:
                        if outer>t[2]+2 or (now-t[5]<.025 and t[2]-outer>12):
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
                            speed=-np.polyfit(ts-ts[0],gaps,1,w=weights)[0]
                            if 15<speed<500 and gaps[-1]>args.gap:
                                residual=np.max(np.abs(gaps-np.polyval(np.polyfit(ts-ts[0],gaps,1,w=weights),ts-ts[0])))
                                eta=(gaps[-1]-args.gap)/speed
                                if residual<=2 and eta<=.065+max(0,lead): t[7]=ts[-1]+eta-lead
                                else: t[7]=None
                    event='track'
                    if not t[4] and t[3]>=2 and 0<=outer-r<=args.gap and t[7] is None:
                        t[7]=now+max(0,-lead)
                    log.writerow([now,move-48,round(x,1),round(y,1),round(r,2),outer,event,processing_ms,t[7],''])
                for t in tracks:
                    if not t[4] and t[7] is not None and time.perf_counter()>=t[7] and time.perf_counter()-t[5]<.055+max(0,-lead) and time.perf_counter()-t[7]<.025:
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
