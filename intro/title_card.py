"""Title card frames (PNG sequence). Usage: title_card.py <out dir> bg|alpha ["Name  &  Name"] ["dates"] ["60 years"]
Fonts: Great Vibes and Cormorant Garamond (both SIL Open Font License) in TITLE_FONTS (default /tmp/fonts/)."""
import sys, math, os
from PIL import Image, ImageDraw, ImageFont, ImageFilter
W,H=1920,1080; FPS=30; DUR=9.0
F=os.environ.get('TITLE_FONTS','/tmp/fonts/').rstrip('/')+'/'
script=ImageFont.truetype(F+'GreatVibes-Regular.ttf',260)
serif=ImageFont.truetype(F+'CormorantGaramond%5Bwght%5D.ttf',78); serif.set_variation_by_axes([500])
small=ImageFont.truetype(F+'CormorantGaramond%5Bwght%5D.ttf',54); small.set_variation_by_axes([500])
GOLD=(236,206,140); CREAM=(250,242,226)
lines=[ # text, font, color, y center, fade-in start
 (sys.argv[5] if len(sys.argv)>5 else "60 years",script,GOLD,430,0.3),
 (sys.argv[3] if len(sys.argv)>3 else "Name  &  Name",serif,CREAM,640,1.4),
 (sys.argv[4] if len(sys.argv)>4 else "DD · MM · YYYY   —   DD · MM · YYYY",small,CREAM,750,2.3),
]
def ease(t): t=max(0,min(1,t)); return t*t*(3-2*t)
out=sys.argv[1]; bg=sys.argv[2]=='bg'
n=int(DUR*FPS)
for i in range(n):
    t=i/FPS
    fo=1-ease((t-(DUR-1.0))/1.0)
    layer=Image.new('RGBA',(W,H),(0,0,0,0)); sh=Image.new('RGBA',(W,H),(0,0,0,0))
    d=ImageDraw.Draw(layer); ds=ImageDraw.Draw(sh)
    for txt,f,c,y,s in lines:
        a=ease((t-s)/1.2)*fo
        if a<=0: continue
        rise=(1-ease((t-s)/1.2))*18
        bb=d.textbbox((0,0),txt,font=f); x=(W-(bb[2]-bb[0]))/2-bb[0]; yy=y-(bb[3]+bb[1])/2+rise
        d.text((x,yy),txt,font=f,fill=c+(int(255*a),))
        ds.text((x+3,yy+4),txt,font=f,fill=(0,0,0,int(200*a)))
    # thin gold rule
    ra=ease((t-1.0)/1.4)*fo
    if ra>0:
        half=int(260*ease((t-1.0)/1.4)); d.line([(W/2-half,560),(W/2+half,560)],fill=GOLD+(int(220*ra),),width=2)
    sh=sh.filter(ImageFilter.GaussianBlur(10))
    if bg:
        base=Image.new('RGBA',(W,H),(18,14,12,255))
        # warm vignette glow
        base.alpha_composite(sh); base.alpha_composite(layer); base.convert('RGB').save(f'{out}/{i:04d}.png')
    else:
        sh.alpha_composite(layer); sh.save(f'{out}/{i:04d}.png')
