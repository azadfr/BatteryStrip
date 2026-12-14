from PIL import Image, ImageDraw, ImageFont
from pathlib import Path
import math

ROOT = Path(__file__).resolve().parent
W, H = 1600, 900

FONT_REG = '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf'
FONT_BOLD = '/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf'
FONT_CN = '/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc'
FONT_CN_BOLD = '/usr/share/fonts/truetype/noto/NotoSansCJK-Bold.ttc'

def font(path, size):
    try: return ImageFont.truetype(path, size)
    except: return ImageFont.load_default()

# Desktop background: subdued Windows-like blue gradient with soft light forms.
im = Image.new('RGB', (W, H), (13, 22, 39))
pix = im.load()
for y in range(H):
    for x in range(W):
        t = y / H
        glow = max(0, 1 - math.sqrt(((x-1020)/1050)**2 + ((y-380)/700)**2))
        pix[x,y] = (int(9 + 17*glow), int(18 + 42*glow - 4*t), int(34 + 67*glow - 9*t))
d = ImageDraw.Draw(im, 'RGBA')
# soft abstract window panels
d.rounded_rectangle((740, 145, 1440, 690), radius=36, fill=(20, 92, 145, 30), outline=(94, 174, 225, 32), width=2)
d.polygon([(780,190),(1070,190),(1070,410),(780,410)], fill=(40,125,184,28))
d.polygon([(1090,190),(1400,190),(1400,410),(1090,410)], fill=(40,125,184,20))
d.polygon([(780,430),(1070,430),(1070,650),(780,650)], fill=(40,125,184,18))
d.polygon([(1090,430),(1400,430),(1400,650),(1090,650)], fill=(40,125,184,24))

# Desktop caption
d.text((68, 66), 'Battery Strip', font=font(FONT_BOLD, 34), fill=(238,245,255,235))
d.text((70, 115), 'Windows 10 · transparent taskbar overlay preview', font=font(FONT_REG, 16), fill=(186,204,224,220))

# Settings window mockup
sx, sy, sw, sh = 82, 188, 590, 580
d.rounded_rectangle((sx+7, sy+9, sx+sw+7, sy+sh+9), radius=14, fill=(0,0,0,85))
d.rounded_rectangle((sx, sy, sx+sw, sy+sh), radius=12, fill=(245,247,250,255), outline=(255,255,255,230), width=1)
d.rounded_rectangle((sx, sy, sx+sw, sy+48), radius=12, fill=(250,251,253,255))
d.rectangle((sx, sy+34, sx+sw, sy+48), fill=(250,251,253,255))
d.text((sx+20, sy+14), '电量托盘 · 设置', font=font(FONT_CN_BOLD, 18), fill=(31,39,49,255))
d.text((sx+20, sy+66), '设备显示与任务栏顺序', font=font(FONT_CN_BOLD, 18), fill=(32,41,52,255))
d.text((sx+20, sy+96), '勾选控制显示；使用 ↑ / ↓ 调整顺序，修改立即生效。', font=font(FONT_CN, 12), fill=(100,110,122,255))
rows = [
    ('鼠标', '86%', True), ('键盘', '100%', True), ('Xbox 手柄', '≈14%', True),
    ('DS5 手柄', '68%', True), ('耳机', '42%', True), ('麦克风', '100%', True),
]
for i,(name,status,checked) in enumerate(rows):
    y = sy+132+i*48
    d.rounded_rectangle((sx+16,y,sx+sw-16,y+40), radius=6, fill=(255,255,255,255), outline=(218,224,231,255), width=1)
    # checkbox
    d.rounded_rectangle((sx+29,y+12,sx+45,y+28), radius=3, fill=(48,112,191,255), outline=(48,112,191,255))
    d.line((sx+33,y+20,sx+38,y+24), fill=(255,255,255,255), width=2)
    d.line((sx+38,y+24,sx+43,y+15), fill=(255,255,255,255), width=2)
    d.text((sx+58,y+9), name, font=font(FONT_CN, 14), fill=(39,47,57,255))
    col = (194,146,0,255) if '14' in status else ((203,117,35,255) if status=='42%' else (79,90,103,255))
    d.text((sx+310,y+10), status, font=font(FONT_BOLD, 13), fill=col)
    d.rounded_rectangle((sx+465,y+7,sx+500,y+33), radius=4, fill=(242,244,247,255), outline=(210,216,223,255))
    d.text((sx+477,y+7), '↑', font=font(FONT_BOLD, 14), fill=(75,84,94,255))
    d.rounded_rectangle((sx+508,y+7,sx+543,y+33), radius=4, fill=(242,244,247,255), outline=(210,216,223,255))
    d.text((sx+520,y+7), '↓', font=font(FONT_BOLD, 14), fill=(75,84,94,255))
# options
opt_y = sy+440
d.text((sx+20,opt_y), '行为与刷新', font=font(FONT_CN_BOLD, 16), fill=(32,41,52,255))
options = ['气泡跟随鼠标  □', '气泡附带补充说明  □', '鼠标上次读数时间  □', '键盘上次读数时间  □', '低于 15% 黄字描边  ☑', '手柄仅在连接时显示  □', '开机自启（双入口）  □']
for i,txt in enumerate(options):
    xx = sx+22+(i%2)*270
    yy = opt_y+32+(i//2)*25
    d.text((xx,yy), txt, font=font(FONT_CN, 12), fill=(70,80,91,255))
d.text((sx+20, sy+554), '刷新间隔   60 秒', font=font(FONT_CN, 13), fill=(59,69,80,255))

# Taskbar
bar_y = H-48
d.rectangle((0,bar_y,W,H), fill=(20,24,31,245))
d.rectangle((0,bar_y,W,bar_y+1), fill=(78,86,98,160))
# Start button
d.rectangle((0,bar_y,52,H), fill=(25,29,37,255))
for r in range(2):
    for c in range(2):
        x0=18+c*8; y0=bar_y+13+r*8
        d.rectangle((x0,y0,x0+6,y0+6), fill=(215,228,242,255))
# search field
d.rounded_rectangle((66,bar_y+7,280,bar_y+41), radius=5, fill=(41,47,57,255))
d.text((84,bar_y+15),'在这里输入进行搜索',font=font(FONT_CN,12),fill=(177,187,199,255))
# taskbar app icons
for i,c in enumerate([(75,145,213),(225,157,69),(100,183,144),(169,136,211)]):
    x=322+i*52
    d.rounded_rectangle((x,bar_y+12,x+25,bar_y+36), radius=5, fill=(*c,255))

# Battery strip positioned immediately left of the notification area.
# Icons at 18px and labels at 14px; all six are independent slots.
items = [
    ('mouse','86%',(255,255,255,255)), ('keyboard','100%',(255,255,255,255)),
    ('xbox','14%',(255,196,0,255)), ('ds5','68%',(255,255,255,255)),
    ('headset','42%',(255,159,67,255)), ('microphone','100%',(255,255,255,255)),
]

def draw_icon(draw, kind, x, y):
    white=(245,248,252,255); width=2
    if kind=='mouse':
        draw.rounded_rectangle((x+4,y,x+14,y+18),radius=5,outline=white,width=width)
        draw.line((x+9,y+2,x+9,y+7),fill=white,width=width)
    elif kind=='keyboard':
        draw.rounded_rectangle((x,y+4,x+18,y+15),radius=2,outline=white,width=width)
        for r in range(2):
            for c in range(4):
                px=x+4+c*3.2; py=y+7+r*3.2
                draw.ellipse((px,py,px+1.3,py+1.3),fill=white)
    elif kind in ('xbox','ds5'):
        draw.arc((x,y+2,x+18,y+18),190,350,fill=white,width=width)
        draw.arc((x+1,y+2,x+17,y+18),10,170,fill=white,width=width)
        draw.line((x+3,y+10,x+7,y+10),fill=white,width=width)
        draw.line((x+5,y+8,x+5,y+12),fill=white,width=width)
        draw.ellipse((x+12,y+7,x+14,y+9),outline=white,width=1)
        draw.ellipse((x+14,y+10,x+16,y+12),outline=white,width=1)
    elif kind=='headset':
        draw.arc((x+1,y,x+17,y+17),180,360,fill=white,width=width)
        draw.rounded_rectangle((x,y+8,x+4,y+16),radius=1,outline=white,width=width)
        draw.rounded_rectangle((x+14,y+8,x+18,y+16),radius=1,outline=white,width=width)
    elif kind=='microphone':
        draw.rounded_rectangle((x+6,y,x+12,y+11),radius=3,outline=white,width=width)
        draw.arc((x+3,y+4,x+15,y+16),0,180,fill=white,width=width)
        draw.line((x+9,y+16,x+9,y+18),fill=white,width=width)

# approximate text width in 14px bold, with 4px icon gap and 15px item gap
x=985
y=bar_y+15
positions=[]
for kind,text,color in items:
    draw_icon(d,kind,x,y)
    tx=x+18+4
    d.text((tx,bar_y+15),text,font=font(FONT_BOLD,13),fill=color,stroke_width=1 if text=='14%' else 0,stroke_fill=color)
    tw=d.textbbox((tx,bar_y+15),text,font=font(FONT_BOLD,13))[2]-tx
    positions.append((kind,x,tx,tw))
    x=tx+tw+15

# notification area and clock
# A little gap after last slot is deliberately kept before tray icons.
d.text((1450,bar_y+16),'⌃  ◉  ◖',font=font(FONT_REG,14),fill=(224,231,239,255))
d.text((1514,bar_y+8),'13:45',font=font(FONT_REG,12),fill=(238,242,247,255))
d.text((1514,bar_y+24),'2026/12/14',font=font(FONT_REG,9),fill=(197,205,215,255))

# Hover bubble pinned to the DS5 slot center, not to the pointer.
ds = next(p for p in positions if p[0]=='ds5')
_, ix, tx, tw = ds
bubble_text='DS5 手柄 · 68%'
bf=font(FONT_CN,13)
bbox=d.textbbox((0,0),bubble_text,font=bf)
bw=(bbox[2]-bbox[0])+24; bh=34
bx=int(tx+tw/2-bw/2); by=bar_y-bh-8
d.rounded_rectangle((bx,by,bx+bw,by+bh),radius=7,fill=(24,27,32,242),outline=(96,104,115,210),width=1)
d.text((bx+12,by+9),bubble_text,font=bf,fill=(255,255,255,255))

im.save(ROOT/'preview.png')

# Close-up strip preview on transparent background
close = Image.new('RGBA',(720,46),(0,0,0,0))
cd=ImageDraw.Draw(close)
x=5; y=14
for kind,text,color in items:
    draw_icon(cd,kind,x,y)
    tx=x+22
    cd.text((tx,13),text,font=font(FONT_BOLD,13),fill=color,stroke_width=1 if text=='14%' else 0,stroke_fill=color)
    tw=cd.textbbox((tx,13),text,font=font(FONT_BOLD,13))[2]-tx
    x=tx+tw+15
close.save(ROOT/'preview-strip.png')

# App icon (ICO)
icon=Image.new('RGBA',(256,256),(0,0,0,0))
idraw=ImageDraw.Draw(icon)
idraw.rounded_rectangle((25,35,231,221),radius=40,fill=(39,48,61,255),outline=(235,241,249,255),width=10)
idraw.rounded_rectangle((70,80,190,180),radius=18,fill=(255,196,0,255))
idraw.rectangle((190,112,215,148),fill=(235,241,249,255))
icon.save(ROOT/'assets'/'app.ico',sizes=[(16,16),(32,32),(48,48),(64,64),(128,128),(256,256)])
