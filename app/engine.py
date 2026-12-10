"""Nanami test tracker with opt-in clicking. Windows live capture or offline video replay."""
import argparse, csv, time
from collections import deque
from pathlib import Path
from datetime import datetime
import cv2
import numpy as np


def runs(a):
    e=np.diff(np.r_[False,a,False].astype(np.int8))
    return zip(np.flatnonzero(e==1),np.flatnonzero(e==-1))


def detect(im, origin=(0,0), previous=None, screen_width=1920):
    # Locate long thin white ruler first; red damage digits alone cannot qualify.
    white=cv2.inRange(im,(220,220,220),(255,255,255))
    red=cv2.inRange(im,(0,0,165),(100,100,255))
    joined=cv2.morphologyEx(white,cv2.MORPH_CLOSE,np.ones((1,11),np.uint8))
    lines=cv2.morphologyEx(joined,cv2.MORPH_OPEN,np.ones((1,65),np.uint8))
    n,_,stats,_=cv2.connectedComponentsWithStats(lines)
    candidates=[]
    h,w=white.shape
    for x,y,bw,bh,area in stats[1:]:
        if not 65<=bw<=320 or not 2<=bh<=8: continue
        clipped = x+origin[0]<=3 or x+bw+origin[0]>=screen_width-3
        cy=y+bh//2; lo=max(0,cy-7); hi=min(h,cy+8)
        if hi-lo<13: continue
        # Ruler has regularly spaced vertical white ticks above/below baseline.
        top=white[lo:max(lo,cy-2),x:x+bw]
        bot=white[min(hi,cy+3):hi,x:x+bw]
        if not len(top) or not len(bot): continue
        marks=(np.count_nonzero(top,axis=0)>=2)&(np.count_nonzero(bot,axis=0)>=2)
        centers=[(a+b-1)/2 for a,b in runs(marks) if 1<=b-a<=8]
        if len(centers)<(3 if clipped or previous else 4): continue
        if bw<130 and not (clipped or previous): continue
        expected=x+bw*2/3
        if clipped and previous:
            expected=x+bw-previous[2]*(1-previous[3]) if x+origin[0]<=3 else x+previous[2]*previous[3]
        rr=red[lo:hi,x:x+bw]
        cols=np.count_nonzero(rr,axis=0)>=9
        targets=[x+(a+b-1)/2 for a,b in runs(cols) if 2<=b-a<=9 and (clipped or abs(x+(a+b-1)/2-expected)<bw*.13)]
        target=min(targets,key=lambda t:abs(t-expected)) if targets else None
        if target is None and previous is None: continue
        if target is None: target=x+bw*previous[3]
        # Recover full ruler geometry from regular tick spacing when clipped.
        bx=float(x); width=float(bw)
        if clipped or (previous and bw<previous[2]*.85):
            if target is None or not targets: continue
            gaps=np.diff(centers)
            gaps=gaps[(gaps>=10)&(gaps<=40)]
            if len(gaps)<2: continue
            spacing=float(np.median(gaps))
            if np.count_nonzero(abs(gaps-spacing)<spacing*.18)<2: continue
            width=float(previous[2]) if previous and abs(previous[2]-spacing*9)<spacing*2 else spacing*9
            if not 130<=width<=340: continue
            bx=target-width*.70
            if bx>x+spacing or bx+width<x+bw-spacing: continue
        # Black slider is taller than the red marker; require dark continuity.
        strip=im[max(0,cy-15):min(h,cy+16),x:x+bw]
        dark=cv2.inRange(strip,(0,0,0),(75,75,75))
        ds=np.count_nonzero(dark,axis=0)>=min(21,len(strip))
        sliders=[x+(a+b-1)/2 for a,b in runs(ds) if 1<=b-a<=4]
        ox,oy=origin
        score=len(centers)*2+ (12 if targets else 0)-abs(bw-200)*.025
        if previous: score-=.12*(abs(x+ox-previous[0])+abs(cy+oy-previous[1]))
        candidates.append((score,(int(round(bx))+ox,cy+oy,int(round(width)),(target-bx)/width,bool(targets),[(s-bx)/width for s in sliders])))
    return max(candidates,key=lambda c:c[0])[1] if candidates else None


# RTT is informational: server-side timing semantics are unknown.
REFERENCE_PING_MS = 35.0

class Tracker:
    def __init__(self, lead_ms=0.0, tolerance=0.01):
        self.lead = lead_ms / 1000.0
        self.tolerance = tolerance
        self.reset()
    def reset(self):
        self.bar=None; self.last_bar=-1e9; self.last_obs=-1e9; self.p=None; self.v=0.; self.count=0; self.fired=False; self.t=None; self.targets=deque(maxlen=5); self.prev_error=None
    def step(self,im,t):
        self.step_start=time.perf_counter()
        old=self.bar; mode='full'; found=None
        if old and t-self.last_bar<.10:
            x,y,w,*_=old; a=max(0,x-100); b=max(0,y-90); c=min(im.shape[1],x+w+100); d=min(im.shape[0],y+90)
            found=detect(im[b:d,a:c],(a,b),old,im.shape[1]); mode='local'
        if found is None:
            mode='full'; found=detect(im,previous=None,screen_width=im.shape[1])
        if found:
            if old and (abs(found[0]-old[0])>100 or abs(found[1]-old[1])>90 or t-self.last_bar>.10): self.reset()
            self.bar=found; self.last_bar=t
        elif t-self.last_bar>.10:
            self.reset(); return mode,'search',None,None,False
        dt=max(.001,t-self.t) if self.t is not None else .004
        self.t=t; pred=None if self.p is None else self.p+self.v*dt
        measurement=None; status='occluded'
        if found and found[5]:
            options=found[5]
            if pred is None: measurement=min(options)
            else:
                m=min(options,key=lambda z:abs(z-pred))
                if abs(m-pred)<max(.045,dt*3) and m>=self.p-.035: measurement=m
            if measurement is not None:
                if self.p is None: self.p=measurement; self.v=0
                else:
                    residual=measurement-pred
                    self.p=pred+.75*residual
                    self.v=float(np.clip(self.v+.12*residual/dt,0,5))
                self.last_obs=t; self.count+=1; status='tracking'
        if measurement is None and pred is not None:
            if t-self.last_obs<=.10: self.p=pred
            else: self.p=None; self.v=0; self.count=0
        future=None if self.p is None else float(np.clip(self.p+self.v*self.lead,0,1))
        ready=False
        if found and found[4] and .64<=found[3]<=.74:
            self.targets.append(found[3])
            target=float(np.median(self.targets))
            if measurement is not None and future is not None:
                # Aim near the centre, not merely the first edge of the tolerance band.
                # Compensate only bounded processing time, not assumed network RTT.
                projected=future+self.v*min(.004,max(0.,time.perf_counter()-self.step_start))
                error=projected-target
                crossed=self.prev_error is not None and self.prev_error<0<=error
                near=abs(error)<=min(self.tolerance,.0035)
                safe=abs(measurement-found[3])<=self.tolerance and abs(error)<=self.tolerance
                ready=bool(self.count>=3 and self.v>0 and not self.fired and safe and (near or crossed))
                self.prev_error=error
        if ready: self.fired=True
        return mode,status,measurement,future,ready


def main(control=None):
    ap=argparse.ArgumentParser(); ap.add_argument('--video'); ap.add_argument('--click',action='store_true'); ap.add_argument('--dry-run',action='store_true'); ap.add_argument('--preview',action='store_true'); ap.add_argument('--ping-ms',type=float,default=REFERENCE_PING_MS); ap.add_argument('--lead-ms',type=float,default=0.0); ap.add_argument('--tolerance',type=float,default=0.01); ap.add_argument("--toggle-vk",type=int,default=0x75); ap.add_argument("--stop-vk",type=int,default=0x77); args=ap.parse_args()
    if args.toggle_vk == args.stop_vk: ap.error("Hotkeys must be distinct")
    if not 0<=args.ping_ms<=500 or not -20<=args.lead_ms<=20 or not .002<=args.tolerance<=.03: ap.error('Invalid timing settings')
    print(f'Reference RTT: {args.ping_ms:g} ms | prediction lead: {args.lead_ms:g} ms | tolerance: {args.tolerance*100:g}% (RTT is not added to click delay)',flush=True)
    if args.video and args.click: ap.error('--click cannot be used with video replay')
    args.click=not (args.video or args.dry_run)
    print('MODE: AUTOMATIC CLICKING (configured key to arm)' if args.click else 'MODE: DETECTION ONLY',flush=True)
    cv2.setNumThreads(2)
    last_click=-1e9
    if args.click:
        import ctypes
        from ctypes import wintypes
        user32=ctypes.windll.user32
        user32.GetForegroundWindow.restype=wintypes.HWND
        def focused():
            hwnd=user32.GetForegroundWindow()
            title=ctypes.create_unicode_buffer(512)
            user32.GetWindowTextW(hwnd,title,len(title))
            return title.value.strip().lower() == 'roblox'
        def click():
            user32.mouse_event(2,0,0,0,0)
            user32.mouse_event(4,0,0,0,0)

    tracker=Tracker(args.lead_ms,args.tolerance); enabled=not args.click; quit=False; reset=False; mark=False
    def toggle():
        nonlocal enabled; enabled=not enabled; print('Tracking:',enabled)
    def stop():
        nonlocal quit; quit=True
    def clear():
        nonlocal reset; reset=True
    def label():
        nonlocal mark; mark=True
    cam=None; cap=None; keyboard=None; keys={}
    if args.preview:
        cv2.namedWindow("Nanami V5.2 preview",cv2.WINDOW_NORMAL)
        cv2.imshow("Nanami V5.2 preview",np.zeros((360,640,3),np.uint8))
        cv2.waitKey(1)
    if args.video:
        cap=cv2.VideoCapture(args.video); fps=cap.get(cv2.CAP_PROP_FPS)
        if not cap.isOpened() or fps<=0: raise RuntimeError('Cannot read video')
    else:
        import dxcam, ctypes
        print("Starting DXcam...",flush=True)
        cam=dxcam.create(output_color="BGR"); cam.start(target_fps=240,video_mode=True)
        print("Capture started; press configured key to arm automatic clicking",flush=True)
    path=Path(__file__).with_name('nanami_v52_'+datetime.now().strftime('%Y%m%d_%H%M%S')+'.csv')
    print('Log:',path,'\nConfigured hotkeys: toggle / stop')
    i=0; last_preview=0; start=time.perf_counter(); last_report=start; last_i=0
    from verifier import Verifier
    verifier=Verifier(path.with_name(path.stem+"_outcomes.csv")) if args.click else None
    try:
        with path.open('w',newline='',encoding='utf8') as f:
            writer=csv.writer(f); writer.writerow(['frame','time_s','capture_ms','processing_ms','mode','status','bar_x','bar_y','bar_width','target_relative','target_visible','slider_measured_relative','slider_filtered_relative','velocity_bar_s','predicted_relative','would_click','manual_success_marker','click_sent','click_reason','click_time_s'])
            while not quit:
                if control:
                    for command in control():
                        if command == "stop": stop()
                        elif command == "toggle": toggle()
                if not args.video:
                    for key,fn in [(args.toggle_vk,toggle),(args.stop_vk,stop)]:
                        down=bool(ctypes.windll.user32.GetAsyncKeyState(key)&0x8000)
                        if down and not keys.get(key,False): fn()
                        keys[key]=down
                if quit: break
                if args.preview and cv2.waitKey(1)&255==ord('q'): break
                if not enabled:
                    if verifier: verifier.suspend(time.perf_counter()-start)
                    tracker.reset(); time.sleep(.02); continue
                if reset: tracker.reset(); reset=False
                a=time.perf_counter()
                if cap:
                    ok,im=cap.read()
                    if not ok: break
                    t=i/fps
                else:
                    im=cam.get_latest_frame(); t=time.perf_counter()-start
                    if im is None:
                        if time.perf_counter()-last_report>2:
                            print("Waiting for capture frames...",flush=True); last_report=time.perf_counter()
                        time.sleep(.005); continue
                b=time.perf_counter(); mode,status,m,p,ready=tracker.step(im,t); c=time.perf_counter()
                sent=0; reason=''; click_time=None
                if ready:
                    if not args.click: reason='dry_run'
                    elif not focused(): reason='not_focused'
                    elif ctypes.windll.user32.GetAsyncKeyState(1)&0x8000: reason='left_held'
                    elif c-last_click<.25: reason='rate_limit'
                    else:
                        click(); last_click=time.perf_counter(); click_time=last_click-start; sent=1; reason='sent'
                        print(f'CLICK {click_time:.3f}s',flush=True)
                if ready and args.click and not sent: tracker.fired=False
                if verifier: verifier.observe(im,t,tracker.last_bar==t,bool(sent),focused())
                bar=tracker.bar; fields=list(bar[:5]) if bar else [None]*5
                writer.writerow([i,round(t,6),round((b-a)*1000,3),round((c-b)*1000,3),mode,status,*fields,m,tracker.p,tracker.v,p,int(ready),int(mark),sent,reason,click_time]); mark=False; i+=1
                if i%120==0: f.flush()
                if c-last_report>=2:
                    print(f'{(i-last_i)/(c-last_report):.1f} scans/s | {status} | {1000*(c-b):.1f} ms'); last_report=c; last_i=i
                if args.preview and c-last_preview>.1:
                    view=im.copy(); last_preview=c
                    if bar:
                        x,y,w,target,*_=bar
                        cv2.rectangle(view,(x,y-17),(x+w,y+17),(0,255,0),1)
                        for val,color in [(target,(0,0,255)),(m,(255,0,255)),(p,(0,255,255))]:
                            if val is not None:
                                xx=int(x+w*val); cv2.line(view,(xx,y-20),(xx,y+20),color,2)
                    cv2.imshow('Nanami V5.2 preview',cv2.resize(view,(640,360)))
                    if cv2.waitKey(1)&255==ord('q'): break
    except KeyboardInterrupt:
        print("Stopped by Ctrl+C")
    finally:
        if verifier: verifier.close(time.perf_counter()-start)
        if cam: cam.stop()
        if cap: cap.release()
        if keyboard: keyboard.unhook_all_hotkeys()
        cv2.destroyAllWindows(); print('Saved:',path)

if __name__=='__main__': main()
