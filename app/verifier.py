import numpy as np
import csv, json

class Verifier:
    def __init__(self,path):
        self.file=open(path,'w',newline='',encoding='utf8'); self.writer=csv.writer(self.file)
        self.writer.writerow(['attempt_id','start_s','end_s','clicked','outcome','streak'])
        self.pending=None; self.last_frame=None; self.last_bar=None; self.candidate=None; self.latched=False; self.serial=0
        self.stats=dict(critical=0,black_flash=0,failed=0,uncertain=0,streak=0,best=0,timing_failure=0,missed_input=0,streak_failure=0)
    def finish(self,t,outcome):
        if self.pending is None: return
        a=self.pending; s=self.stats
        if outcome=='critical' and s['streak']>=6: outcome='streak_failure'
        if outcome in ('critical','black_flash'):
            s[outcome]+=1; s['streak']+=1; s['best']=max(s['best'],s['streak'])
        elif outcome=='uncertain':
            s['uncertain']+=1; s['streak']=0 # conservative: progression no longer known
        else:
            s['failed']+=1; s[outcome]+=1; s['streak']=0
        self.writer.writerow([a['id'],round(a['start'],3),round(t,3),int(a['clicked']),outcome,s['streak']]); self.file.flush()
        print('VERIFY '+json.dumps(s),flush=True); self.pending=None
    def observe(self,im,t,visible,clicked,focused=True):
        if not focused:
            self.suspend(t); return
        gap=self.last_frame is not None and t-self.last_frame>.045
        self.last_frame=t
        if visible:
            if self.last_bar is None or t-self.last_bar>.20: self.candidate=t; self.latched=False
            self.last_bar=t
        elif self.last_bar is not None and t-self.last_bar>.20:
            self.latched=False; self.candidate=None
        if (clicked or (visible and not self.latched and self.candidate is not None and t-self.candidate>=.025)) and not self.latched:
            if self.pending is not None: self.resolve(t,early=True)
            self.serial+=1; self.pending=dict(id=self.serial,start=self.candidate if self.candidate is not None else t,clicked=False,click_time=None,last_seen=t,black=False,red=False,gap=False); self.latched=True
        a=self.pending
        if a is None: return
        if visible: a['last_seen']=t
        if clicked: a['clicked']=True; a['click_time']=t
        a['gap'] |= gap
        p=im[im.shape[0]//10:im.shape[0]*9//10:32,im.shape[1]//10:im.shape[1]*9//10:32].astype(np.int16)
        b,g,r=p[:,:,0],p[:,:,1],p[:,:,2]
        dark=np.mean(np.max(p,axis=2)<35)>.85
        red=np.mean((r>45)&(r>g*2+15)&(r>b*2+15))>.70
        a['black'] |= bool(dark); a['red'] |= bool(red and a['black'])
        if t-max(a['last_seen'],a['click_time'] or a['start'])>=.75: self.resolve(t)
        elif t-a['start']>10: self.finish(t,'uncertain')
    def resolve(self,t,early=False):
        a=self.pending
        if a is None: return
        outcome='black_flash' if a['red'] else 'uncertain' if a['gap'] or early else 'critical' if a['black'] else 'timing_failure' if a['clicked'] else 'missed_input'
        self.finish(t,outcome)
    def suspend(self,t):
        if self.pending is None and self.last_frame is None and not self.stats['streak']: return
        self.finish(t,'uncertain'); self.last_bar=self.last_frame=self.candidate=None; self.latched=False; self.stats['streak']=0
        print('VERIFY '+json.dumps(self.stats),flush=True)
    def close(self,t):
        self.finish(t,'uncertain'); self.file.close()
