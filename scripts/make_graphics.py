#!/usr/bin/env python3
"""Generate the illustrative graphics in docs/img/ (synthetic values, NO real face or session data).
Run: python3 scripts/make_graphics.py"""
import math, os, random
from PIL import Image, ImageDraw, ImageFont

OUT = os.path.join(os.path.dirname(__file__), "..", "docs", "img")
os.makedirs(OUT, exist_ok=True)
SANS = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
SANSB = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
CJK = "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc"
def F(sz, bold=False, cjk=False):
    return ImageFont.truetype(CJK if cjk else (SANSB if bold else SANS), sz)

BG=(18,22,30); WHITE=(255,255,255); GREEN=(60,220,120); YEL=(255,210,60); RED=(255,80,80)
CYAN=(80,200,255); GOLD=(240,190,90); GREY=(110,120,135); PANEL=(28,34,46)
W,H=640,480

def frame_bg(d, title="Qi Balance  |  TCM-inspired biofeedback"):
    # abstract "camera view": dark gradient + a head/shoulder silhouette (no real face)
    for y in range(H):
        c=int(30+25*y/H); d.line([(0,y),(W,y)], fill=(c,c+6,c+14))
    d.ellipse([220,110,400,310], fill=(58,66,82))          # head silhouette
    d.rounded_rectangle([140,300,480,520], 90, fill=(52,60,76))  # shoulders
    d.rectangle([0,0,W,34], fill=BG)
    d.text((78,6), title, font=F(15), fill=GOLD)
    d.rectangle([8,4,66,30], outline=WHITE); d.text((19,8),"Exit",font=F(13),fill=WHITE)

def disclaimer(d):
    d.text((12,40),"Wellness biofeedback only - not a diagnosis, not a medical device.",font=F(11),fill=WHITE)

def screen_start():
    im=Image.new("RGB",(W,H)); d=ImageDraw.Draw(im); frame_bg(d); disclaimer(d)
    d.rectangle([0,H-150,W,H],fill=BG)
    d.text((16,H-142),"Sit 50-80 cm away, face the camera, even light.",font=F(14),fill=WHITE)
    d.text((16,H-118),"20 s baseline + 40 s guided slow breathing.",font=F(14),fill=WHITE)
    d.rectangle([180,H-90,460,H-20],fill=GREEN); d.text((260,H-74),"START",font=F(32,True),fill=BG)
    im.save(OUT+"/screen-start.png")

def screen_live(name, state, title, extra=None):
    im=Image.new("RGB",(W,H)); d=ImageDraw.Draw(im); frame_bg(d); disclaimer(d)
    d.rectangle([225,120,395,305],outline=GREEN,width=2)                    # face box
    for r in ([255,135,365,160],[240,200,290,235],[330,200,380,235]):       # forehead + cheek ROIs
        d.rectangle(r,outline=CYAN)
    for p in ([200,330],[440,330]): d.ellipse([p[0]-6,p[1]-6,p[0]+6,p[1]+6],fill=GOLD)  # shoulder keypoints
    d.rectangle([0,H-110,W,H],fill=BG)
    d.text((12,H-104),title,font=F(15),fill=WHITE)
    d.text((12,H-76),"Heart 71 bpm",font=F(24,True),fill=RED)
    d.text((300,H-76),"Breath 6.1 /min",font=F(24,True),fill=CYAN)
    d.text((12,H-32),"signal: GOOD",font=F(13),fill=GREEN)
    if extra: extra(d)
    im.save(OUT+"/"+name)

def circle_extra(d):
    cx,cy=W-110,150
    d.ellipse([cx-92,cy-92,cx+92,cy+92],outline=WHITE)
    r=78; d.ellipse([cx-r,cy-r,cx+r,cy+r],outline=CYAN,width=3)
    d.text((cx-52,cy+100),"Breathe in",font=F(18),fill=CYAN)

def voice_extra(d):
    d.rectangle([0,60,W,180],fill=BG)
    d.text((W//2-190,78),"Say  'ahhhhh'  now",font=F(40,True),fill=GREEN)
    d.text((W//2-190,130),"hold one steady note",font=F(20),fill=WHITE)

def screen_results():
    im=Image.new("RGB",(W,H),BG); d=ImageDraw.Draw(im)
    d.text((16,10),"Qi Balance  -  results  (illustrative values)",font=F(18,True),fill=GOLD)
    d.text((16,40),"Wellness biofeedback only - not a diagnosis.",font=F(12),fill=GREY)
    # score dial
    cx,cy,R=120,170,80
    d.arc([cx-R,cy-R,cx+R,cy+R],135,405,fill=(50,58,72),width=14)
    d.arc([cx-R,cy-R,cx+R,cy+R],135,135+int(270*0.72),fill=GREEN,width=14)
    d.text((cx,cy-8),"72",font=F(46,True),fill=WHITE,anchor="mm")
    d.text((cx,cy+34),"Qi Balance / 100",font=F(12),fill=GREY,anchor="mm")
    rows=[("Heart rate","74 -> 69 bpm",RED),("Breathing","15.1 -> 6.2 /min",CYAN),("HRV proxy (RMSSD)","41 ms (rough)",GOLD),
          ("Voice (ahhh)","pitch CV 0.09 - steady",GREEN),("Stillness","motion 0.04 face-widths",GREEN)]
    for i,(a,b,c) in enumerate(rows):
        y=70+i*30; d.text((250,y),a,font=F(14),fill=GREY); d.text((430,y),b,font=F(14,True),fill=c)
    d.rounded_rectangle([16,280,W-16,350],8,fill=PANEL)
    d.text((28,288),"Observation (MiniCPM-V-4.7-1B, wellness only):",font=F(12),fill=GOLD)
    d.text((28,308),"Even, relaxed complexion in the sampled frame. No diagnosis.",font=F(13),fill=WHITE)
    d.rounded_rectangle([16,360,W-16,450],8,fill=PANEL)
    d.text((28,368),"Narration (MiniCPM5, spoken by VoxCPM2):",font=F(12),fill=GOLD)
    d.text((28,390),"你的呼吸渐渐慢下来，心神安定，气息平和。",font=F(15,cjk=True),fill=WHITE)
    d.text((28,416),"Slower breathing, a calmer pulse: a settled, even rhythm.",font=F(13),fill=WHITE)
    im.save(OUT+"/screen-results.png")

def signals():
    random.seed(4); w,h=1100,520
    im=Image.new("RGB",(w,h),BG); d=ImageDraw.Draw(im)
    d.text((20,12),"Signal pipeline - synthetic example (not real data)",font=F(20,True),fill=GOLD)
    def trace(y0,hh,label,col,fn,note):
        d.rounded_rectangle([20,y0,w-20,y0+hh],8,fill=PANEL)
        d.text((34,y0+8),label,font=F(14,True),fill=col); d.text((w-34,y0+8),note,font=F(12),fill=GREY,anchor="ra")
        pts=[(40+i*(w-80)/600, y0+hh/2+8+fn(i/600)*hh*0.32) for i in range(601)]
        d.line(pts,fill=col,width=2)
    trace(50,140,"raw green channel (30 fps)",GREEN,lambda t:0.35*math.sin(2*math.pi*1.2*60*t/10)+0.6*math.sin(2*math.pi*0.2*t*6)+random.uniform(-.35,.35),"drift + noise")
    trace(200,140,"POS + band-pass 0.7-3 Hz -> pulse",RED,lambda t:math.sin(2*math.pi*1.2*60*t/10)+random.uniform(-.1,.1),"FFT peak = bpm")
    trace(350,140,"shoulder motion, band-pass 0.08-0.6 Hz -> breathing",CYAN,lambda t:math.sin(2*math.pi*0.1*60*t/10)+random.uniform(-.05,.05),"FFT peak = breaths/min")
    im.save(OUT+"/signals.png")

def score_bars():
    w,h=900,360; im=Image.new("RGB",(w,h),BG); d=ImageDraw.Draw(im)
    d.text((20,12),"Qi Balance score = weighted sum of four 0-1 components (weights 35 / 35 / 15 / 15)",font=F(17,True),fill=GOLD)
    for i,(n,wt,c) in enumerate([("relax (HR drop)",35,RED),("breath (near 6/min)",35,CYAN),("voice steadiness",15,GREEN),("stillness",15,YEL)]):
        y=70+i*62; d.text((20,y+6),n,font=F(15),fill=WHITE)
        d.rounded_rectangle([260,y,260+int(wt*16),y+40],6,fill=c); d.text((270,y+8),"weight %d"%wt,font=F(16,True),fill=BG)
    d.text((20,330),"Missing components are dropped; the rest are renormalised. Code: board/rppg.py qi_score()",font=F(13),fill=GREY)
    im.save(OUT+"/score-weights.png")

def hero():
    w,h=1280,420; im=Image.new("RGB",(w,h)); d=ImageDraw.Draw(im)
    for y in range(h):
        d.line([(0,y),(w,y)],fill=(int(14+16*y/h),int(20+18*y/h),int(34+26*y/h)))
    cx,cy=1010,210
    for r,c in ((170,(36,52,74)),(135,(44,66,92)),(100,(56,84,116))): d.ellipse([cx-r,cy-r,cx+r,cy+r],outline=c,width=3)
    d.ellipse([cx-70,cy-70,cx+70,cy+70],outline=CYAN,width=5)
    d.text((cx,cy),"气",font=F(96,cjk=True),fill=GOLD,anchor="mm")
    d.text((70,90),"Qi Balance",font=F(78,True),fill=WHITE); d.text((70,190),"气平衡",font=F(48,cjk=True),fill=GOLD)
    d.text((70,262),"TCM-inspired wellness biofeedback on a PineaCam (MaixCAM2)",font=F(25),fill=(200,210,225))
    d.text((70,308),"camera pulse  +  breathing  +  voice  ->  a transparent 0-100 score",font=F(21),fill=CYAN)
    d.text((70,360),"Wellness only - not a diagnosis, not a medical device",font=F(17),fill=GREY)
    im.save(OUT+"/hero.png")

screen_start()
screen_live("screen-baseline.png",0,"Baseline: sit still, breathe normally  14s")
screen_live("screen-breathing.png",1,"Guided slow breathing (6/min)  31s",circle_extra)
screen_live("screen-voice.png",2,"Voice step: say a long 'ahhh'  4s",voice_extra)
screen_results(); signals(); score_bars(); hero()
print(sorted(os.listdir(OUT)))

