"""Update the current deck in place with the supplied Week12 recordings.

Provides Week12 evidence layouts, posters and embedded
embedded original videos. Requires desktop PowerPoint for rendering.
"""
from pathlib import Path
import hashlib
import json
import posixpath
import re
import shutil
import subprocess
from zipfile import ZipFile

import imageio_ffmpeg
from lxml import etree
from PIL import Image, ImageDraw, ImageFont
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.util import Inches, Pt
import win32com.client

ROOT = Path(__file__).resolve().parents[1]
DEST = ROOT / '正式展示'
TARGET = DEST / '第三阶段展示_按周分工版.pptx'
WORK = ROOT.parent / '.runner/week12-ppt-update'
NAVY, INK, LIGHT, MUTED, GOLD = '14283F', '24364B', 'F3F6F9', '607185', 'AA6A22'
MOVIES = [
    dict(file='递归结果.mp4', duration=119.95, poster=82,
         title='递归查询：四类起点、相对层级与路径',
         points='00:00—00:30 结果总览\n01:00—01:59 层级与路径\n根 / 中间 / 叶 / 不存在\n后代数：5 / 1 / 0 / 0', back='recursive'),
    dict(file='销售确认.mp4', duration=238.98, poster=224,
         title='销售事务：网页成交、同键重放与失败回滚',
         points='00:00—01:55 网页与对账\n02:00—02:55 同键重放\n03:00—03:58 故障回滚\n实收 23 元；错误 52999', back='sale'),
    dict(file='供应商收货.mp4', duration=277.43, poster=190,
         title='采购收货：网页入库、重复请求与整单回滚',
         points='00:00—01:40 网页与对账\n01:45—02:20 同键重放\n02:25—03:30 故障回滚\n03:40 后为后续正常收货', back='receive'),
]
for movie in MOVIES:
    movie['path'] = ROOT / '录屏素材/Week12_林泽群' / movie['file']


def text(slide, x, y, w, h, value, size=20, color=INK, bold=False):
    sh = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = sh.text_frame
    tf.word_wrap = True
    tf.margin_left = tf.margin_right = Inches(.04)
    tf.margin_top = tf.margin_bottom = Inches(.025)
    for i, line in enumerate(value.split('\n')):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.text = line
        p.font.name = 'Microsoft YaHei'
        p.font.size = Pt(size)
        p.font.bold = bold
        p.font.color.rgb = RGBColor.from_string(color)
        p.space_after = Pt(10)
    return sh


def rect(slide, x, y, w, h, color):
    sh = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(x), Inches(y), Inches(w), Inches(h))
    sh.fill.solid()
    sh.fill.fore_color.rgb = RGBColor.from_string(color)
    sh.line.fill.background()
    return sh


def set_text(sh, value):
    p = sh.text_frame.paragraphs[0]
    if p.runs:
        p.runs[0].text = value
        for r in list(p.runs)[1:]:
            r.text = ''
    else:
        p.text = value
    for p in list(sh.text_frame.paragraphs)[1:]:
        p._p.getparent().remove(p._p)


def base(prs, title, label='Week12 / 林泽群 / 实录证据'):
    s = prs.slides.add_slide(prs.slide_layouts[6])
    s.background.fill.solid()
    s.background.fill.fore_color.rgb = RGBColor(255, 255, 255)
    rect(s, 0, 0, 13.333, .13, GOLD)
    text(s, .6, .35, 8.5, .35, label, 11, GOLD, True)
    text(s, .6, .88, 12.1, .7, title, 28, NAVY, True)
    text(s, .6, 7.05, 10.7, .23, 'Week12 / 林泽群 / 2026-12-08—09 手工录屏；以视频当次结果为准', 10, MUTED)
    text(s, 11.7, 7.04, 1.05, .25, '00 / 33', 10, MUTED)
    return s


def button(slide, target, label, x, y, w=2.8, color=GOLD):
    sh = rect(slide, x, y, w, .42, color)
    sh.text_frame.margin_top = Inches(.025)
    p = sh.text_frame.paragraphs[0]
    p.text = label
    p.font.name = 'Microsoft YaHei'
    p.font.size = Pt(12)
    p.font.bold = True
    p.font.color.rgb = RGBColor(255, 255, 255)
    sh.click_action.target_slide = target


def capture(movie, seconds, name):
    p = WORK / name
    subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), '-loglevel', 'error', '-y',
                    '-ss', str(seconds), '-i', str(movie['path']), '-frames:v', '1', str(p)],
                   check=True, capture_output=True)
    return p


def build_evidence_pages(prs):
    sale = base(prs, '销售实录：成交扣一次，重复不扣，失败不留记录')
    rows = [('网页成交', '笔记本 #12 × 1，非会员，实收 23 元；库存 9 → 8。'),
            ('同键重放', '两次返回原销售结果；重放前后笔记本库存保持 8。'),
            ('中途失败', '资金写入触发 52999；事务计数 / 状态为 0 / 0。'),
            ('数据比较', '比较十类业务表内容；查看一致标志及临时资源清理结果。')]
    for j, (a,b) in enumerate(rows):
        y=1.85+j*1.08
        rect(sale,.65,y,6.35,.94,LIGHT)
        text(sale,.82,y+.09,1.5,.6,a,18,GOLD,True)
        text(sale,2.32,y+.09,4.45,.78,b,17)
    frame=capture(MOVIES[1],224,'sales-failure.png')
    im=Image.open(frame);im.crop((335,610,1910,965)).save(WORK/'sales-result.png')
    sale.shapes.add_picture(str(WORK/'sales-result.png'), Inches(7.2), Inches(2.1), width=Inches(5.45))
    text(sale,7.2,3.65,5.4,1.65,'实录定位\n约 00:45 成交回执；01:45 对账\n约 02:45 重放；03:45 故障结果',18)
    text(sale,.8,6.38,11.8,.45,'比较基准是每轮开始时的数据；失败实验保留此前已经成功的销售。',18,GOLD,True)
    sale.notes_slide.notes_text_frame.text='【讲稿】本轮录屏从库存9开始，网页成交后为8，金额23元；不要沿用准备阶段10→9。原单号以00:45回执为准（尾号3）。同键重放返回原结果；新请求在资金写入触发52999后比较十类业务表。\n【证据】销售确认.mp4，约01:45成交记录，02:45重复请求，03:45错误号/事务状态/数据比较。截图来自原视频03:44。'

    receive = base(prs, '收货实录：区分单据与实验轮次，再判断是否回滚')
    for j,(a,b) in enumerate([
        ('正常收货 #16','网页展示钢笔 × 1；对账显示库存 12 → 13，购入流水 +1。'),
        ('同键重放 #13','重放已有成功请求，返回采购 ID 13；前后内容比较保持一致。'),
        ('故障回滚 #15','两商品各 1 件；第二项触发 52998，事务计数 / 状态为 0 / 0。'),
        ('后续正常收货','末段 #15 正常收货后库存 9 / 14，属于后续新操作。')]):
        y=1.85+j*1.08
        rect(receive,.65,y,6.55,.94,LIGHT)
        text(receive,.82,y+.09,1.85,.7,a,17,GOLD,True)
        text(receive,2.8,y+.09,4.15,.78,b,16)
    frame=capture(MOVIES[2],190,'receive-failure.png')
    im=Image.open(frame);im.crop((335,610,1910,965)).save(WORK/'receive-result.png')
    receive.shapes.add_picture(str(WORK/'receive-result.png'), Inches(7.4), Inches(2.1), width=Inches(5.25))
    text(receive,7.4,3.6,5.15,1.85,'故障轮的基准\n笔记本 8、钢笔 12：失败后不变。\n第一项曾写入，整单失败一起撤销；既有付款保留。',18)
    text(receive,.8,6.38,11.8,.45,'#16、#13、#15 是不同采购单；视频末段的新收货不能用作故障回滚后的即时结果。',16,GOLD,True)
    receive.notes_slide.notes_text_frame.text='【证据范围】视频不是同一张采购单贯穿三项实验：00:17网页/purchases/16，01:26对账16；02:01重放result_json id=13；02:36和03:10故障参数15、52998。02:36失败后库存8/12、状态已审批、received_by/at为空。约03:45之后展示后续正常收货，04:20采购15已收货，库存9/14；它不是回滚失败。\n【讲稿】用不同单据分别验证正常、幂等与失败回滚。不得按先前准备参数P2=14描述本录屏。\n【边界】本页按抽查画面整理，未重新连接数据库执行实验。'

    videos=[]
    for m in MOVIES:
        s=base(prs,m['title'],'Week12 / 林泽群 / 完整原片 · 按需播放')
        poster=capture(m,m['poster'],m['file']+'.png')
        s.shapes.add_movie(str(m['path']), Inches(.65), Inches(1.8), Inches(9.35), Inches(5.259375),
                           poster_frame_image=str(poster),mime_type='video/mp4')
        rect(s,10.25,1.8,2.43,4.25,LIGHT)
        text(s,10.42,1.97,2.08,.5,'观察与定位',21,GOLD,True)
        text(s,10.42,2.65,2.08,3.2,m['points'],16)
        text(s,10.3,6.1,2.35,.5,f'点击视频播放 · {int(round(m["duration"]))//60}:{int(round(m["duration"]))%60:02d}',14,GOLD,True)
        s._element.set('show','0')
        s.notes_slide.notes_text_frame.text=f'【原片】{m["file"]}，{m["duration"]}秒，保留原视频和音轨，内嵌不依赖外部路径。\n【定位】{m["points"]}\n【使用】本页隐藏，通过讲解页按钮进入；播放完点击返回。原片中单据和实验轮次切换按实录页说明。'
        videos.append(s)

    return sale, receive, videos
