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
