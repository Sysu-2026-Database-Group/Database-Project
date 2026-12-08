"""Build the weekly speaker presentation from two source decks and seven recordings.

Run from the repository root: python presentation/制作工具/build_presentation.py
Requires python-pptx, Pillow, imageio-ffmpeg, pywin32 and desktop PowerPoint.
Temporary decks, posters and individual renders are cleaned automatically.
"""
from __future__ import annotations

from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import posixpath
import re
import subprocess
from tempfile import TemporaryDirectory
from urllib.parse import unquote
from zipfile import ZipFile

import imageio_ffmpeg
from lxml import etree
from PIL import Image, ImageDraw, ImageFont
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.util import Inches, Pt
import win32com.client

ROOT = Path(__file__).resolve().parent.parent
DEST = ROOT / '正式展示'
TARGET = DEST / '第三阶段展示_按周分工版.pptx'
CHECK = ROOT / '制作工具/检查结果.json'
NAVY, TEAL, INK, LIGHT, MUTED = '14283F', '007F80', '24364B', 'F3F6F9', '607185'
WEEKS = {
    10: dict(speaker='梁宇聪', title='存储过程与函数', color='007F80', start=4, end=6,
             topics=['销售统计与商品汇总', '补货建议量计算', '库存调整与审计流水'], next='Week11 · 黄智亮'),
    11: dict(speaker='黄智亮', title='触发器与窗口查询', color='66549A', start=7, end=19,
             topics=['库存审计与订单完成规则', '净口径与排名查询', '累计查询与三日移动平均'], next='Week12 · 林泽群'),
    12: dict(speaker='林泽群', title='递归查询与业务事务', color='AA6A22', start=20, end=22,
             topics=['递归 CTE：层级、路径与边界', '销售事务：提交、幂等与回滚', '收货事务：前置条件与留痕'], next='Week13 · 梁宇聪'),
    13: dict(speaker='梁宇聪', title='并发控制与死锁改进', color='3469A4', start=23, end=26,
             topics=['双会话写入等待', '隔离级别与数据可见性', '反序死锁与同序更新'], next='全组验收与总结'),
}
MOVIES = [
    dict(week=10, file='Week10_01_存储过程与函数.mp4', page=6, seconds=25),
    dict(week=11, file='Week11_01_库存审计.mp4', page=11, back=10, seconds=106.3,
         title='库存审计：业务操作与库存流水对照',
         points=['Web 库存操作', 'goods 当前库存', 'stock_movement 流水', '前后数量与操作来源']),
    dict(week=11, file='Week11_02_订单完成.mp4', page=12, back=10, seconds=216.43,
         title='订单完成：销售回执与数据库记录对照',
         points=['门店销售与成交回执', 'sale / sale_item', '库存与资金流水', '请求记录与来源关系']),
    dict(week=11, file='Week11_03_排名查询.mp4', page=15, back=14, seconds=184.1,
         title='排名查询：指标切换与名次对照',
         points=['固定日期区间', '净销量 / 收入 / 订单', 'RANK 保留并列', '名次与显示顺序']),
    dict(week=11, file='Week11_04_累计查询.mp4', page=17, back=16, seconds=115.97,
         title='累计查询：按日期与按商品两种模式',
         points=['同一日期区间', '按日期逐行累计', '按商品净收入排序', '核对末行累计结果']),
    dict(week=11, file='Week11_05_移动平均.mp4', page=19, back=18, seconds=87.33,
         title='移动平均：指定日期、补零与三日窗口',
         points=['指定日及前两日', '无销售日期补 0', 'ROWS 2 PRECEDING', '日值与三日均值']),
    dict(week=13, file='Week13_01_死锁与同序更新.mp4', page=26, seconds=55.5),
]
for movie in MOVIES:
    movie['path'] = ROOT / f'录屏素材/Week{movie["week"]}_{WEEKS[movie["week"]]["speaker"]}' / movie['file']

# Recreate the reviewed 30 content pages, then insert a route page and four dividers.
SOURCE_ORDER = ([('D', i) for i in range(1, 5)] + [('P', i) for i in range(4, 7)]
                + [('V', 1), ('V', 2), ('P', 7), ('P', 8), ('V', 3), ('P', 9),
                   ('V', 4), ('P', 10), ('V', 5), ('P', 11), ('P', 12)]
                + [('D', i) for i in range(9, 14)]
                + [('D', 14), ('D', 15), ('P', 19), ('P', 20), ('P', 21), ('D', 17), ('P', 23)])
FINAL_ORDER = [1, 'route', 2, 'w10', 3, 4, 'w11', *range(5, 17),
               'w12', 17, 18, 'w13', *range(19, 31)]
OLD_TO_NEW = {old: i for i, old in enumerate(FINAL_ORDER, 1) if isinstance(old, int)}
HIDDEN = {11, 12, 15, 17, 19, *range(29, 36)}
TIMES = {1: 8, 2: 12, 3: 12, 4: 3, 5: 12, 6: 30, 7: 3,
         8: 12, 9: 18, 10: 13, 13: 10, 14: 18, 16: 13, 18: 15,
         20: 3, 21: 25, 22: 25, 23: 3, 24: 25, 25: 22, 26: 60,
         27: 12, 28: 6}
assert len(FINAL_ORDER) == 35 and sum(TIMES.values()) == 360
SECTIONS = [(1, '开场与展示路线'), (4, 'Week10 · 梁宇聪 · 存储过程与函数'),
            (7, 'Week11 · 黄智亮 · 触发器与窗口查询'),
            (20, 'Week12 · 林泽群 · 递归查询与业务事务'),
            (23, 'Week13 · 梁宇聪 · 并发控制'), (27, '验收与总结'), (29, '答辩附录')]


def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for data in iter(lambda: stream.read(4 * 1024 * 1024), b''):
            h.update(data)
    return h.hexdigest()


@contextmanager
def powerpoint():
    app = win32com.client.DispatchEx('PowerPoint.Application')
    had_presentations = app.Presentations.Count > 0
    try:
        yield app
    finally:
        # PowerPoint may share its COM instance with the user's open presentation.
        if not had_presentations and app.Presentations.Count == 0:
            app.Quit()


def rect(slide, x, y, w, h, color):
    shape = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(x), Inches(y), Inches(w), Inches(h))
    shape.fill.solid()
    shape.fill.fore_color.rgb = RGBColor.from_string(color)
    shape.line.fill.background()
    return shape


def txt(slide, x, y, w, h, value, size=18, color=INK, bold=False):
    shape = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    frame = shape.text_frame
    frame.word_wrap = True
    frame.margin_left = frame.margin_right = Inches(.03)
    frame.margin_top = Inches(.025)
    for i, line in enumerate(value.split('\n')):
        p = frame.paragraphs[0] if i == 0 else frame.add_paragraph()
        p.text = line
        p.font.name = 'Microsoft YaHei'
        p.font.size = Pt(size)
        p.font.bold = bold
        p.font.color.rgb = RGBColor.from_string(color)
        p.space_after = Pt(12)
    return shape


def set_text(shape, value):
    p = shape.text_frame.paragraphs[0]
    if p.runs:
        p.runs[0].text = value
        for run in list(p.runs)[1:]:
            run.text = ''
    else:
        p.text = value
    for p in list(shape.text_frame.paragraphs)[1:]:
        p._p.getparent().remove(p._p)


def replace(slide, mapping):
    for shape in slide.shapes:
        if not shape.has_text_frame:
            continue
        updated = shape.text
        for old, new in mapping.items():
            updated = updated.replace(old, new)
        if updated != shape.text:
            set_text(shape, updated)


def mmss(seconds):
    n = round(seconds)
    return f'{n // 60}:{n % 60:02d}'


def base_deck(work):
    prs = Presentation()
    prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)
    ff = imageio_ffmpeg.get_ffmpeg_exe()
    for movie in [x for x in MOVIES if x['week'] == 11]:
        poster = work / (movie['file'] + '.png')
        subprocess.run([ff, '-loglevel', 'error', '-y', '-ss', str(movie['seconds'] / 2),
                        '-i', str(movie['path']), '-frames:v', '1', str(poster)],
                       check=True, capture_output=True)
        slide = prs.slides.add_slide(prs.slide_layouts[6])
        rect(slide, 0, 0, 13.333, .13, WEEKS[11]['color'])
        txt(slide, .6, .35, 11, .3, 'Week11 · 黄智亮 / 完整录屏', 11, WEEKS[11]['color'], True)
        txt(slide, .6, .88, 12.1, .65, movie['title'], 28, NAVY, True)
        shape = slide.shapes.add_movie(str(movie['path']), Inches(.65), Inches(1.8),
                                       Inches(9.35), Inches(5.259375),
                                       poster_frame_image=str(poster), mime_type='video/mp4')
        shape.name = movie['file'][:-4]
        rect(slide, 10.25, 1.8, 2.43, 3.72, LIGHT)
        txt(slide, 10.42, 1.98, 2.1, .48, '观察要点', 21, WEEKS[11]['color'], True)
        txt(slide, 10.42, 2.65, 2.1, 2.7, '\n'.join(movie['points']), 16)
        txt(slide, 10.27, 5.62, 2.4, .65, '点击画面播放\n原片 ' + mmss(movie['seconds']), 16, WEEKS[11]['color'], True)
        txt(slide, .65, 7.16, 10.7, .23, 'Week11 完整录屏 / 原音轨 / 按需播放', 10, MUTED)
        txt(slide, 11.7, 7.16, 1, .23, '00 / 35', 10, MUTED)
        slide.notes_slide.notes_text_frame.text = (
            '【媒体】' + movie['file'] + '，' + mmss(movie['seconds']) + '。\n'
            '【观察】' + '；'.join(movie['points']) + '。\n'
            '【播放】从本周讲解页按钮进入，点击视频播放，结束后返回。\n'
            '【口径】保留原片与原音轨。视频中的日期、单号和金额以当次画面为准；'
            '多行非法反例、同键重放和失败回滚须结合原测试证据，不从普通成功镜头推断。')
    video_deck = work / 'movies.pptx'
    prs.save(video_deck)
    sources = {'D': ROOT / '历史源稿/第三阶段_梁宇聪双录屏源稿.pptx',
               'P': ROOT / '历史源稿/第三阶段_Week11展开源稿.pptx', 'V': video_deck}
    with powerpoint() as app:
        doc = app.Presentations.Add(False)
        try:
            doc.PageSetup.SlideWidth, doc.PageSetup.SlideHeight = 960, 540
            for i, (source, number) in enumerate(SOURCE_ORDER, 1):
                assert doc.Slides.InsertFromFile(str(sources[source]), doc.Slides.Count, number, number) == 1
                print(f'Content {i}/30', flush=True)
            target = work / 'content.pptx'
            doc.SaveAs(str(target), 24)
        finally:
            doc.Close()
    return target


def new_slide(prs):
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    slide.background.fill.solid()
    slide.background.fill.fore_color.rgb = RGBColor(255, 255, 255)
    return slide


def make_route(prs):
    slide = new_slide(prs)
    rect(slide, 0, 0, 13.333, .13, TEAL)
    txt(slide, .6, .35, 11, .3, '展示路线 / 按周交接 / 林泽群开场', 11, TEAL, True)
    txt(slide, .6, .88, 12.1, .65, '四周四个主题，按负责人依次讲解', 30, NAVY, True)
    for j, (week, info) in enumerate(WEEKS.items()):
        y = 1.85 + j * 1.05
        rect(slide, .65, y, 12.02, .9, LIGHT)
        rect(slide, .65, y, 1.85, .9, info['color'])
        txt(slide, .86, y + .16, 1.5, .48, f'Week {week}', 23, 'FFFFFF', True)
        txt(slide, 2.78, y + .14, 2.0, .48, info['speaker'], 24, info['color'], True)
        txt(slide, 4.9, y + .18, 5.5, .48, info['title'], 22, NAVY, True)
        txt(slide, 10.85, y + .22, 1.6, .4, f'{info["start"]:02d}—{info["end"]:02d} 页', 16, MUTED)
    rect(slide, .65, 6.3, 12.02, .5, NAVY)
    txt(slide, .85, 6.36, 11.6, .35, '点击周次进入章节 · 主讲结束按交接页换人 · 完整录屏与答辩材料按需展开', 16, 'FFFFFF', True)
    txt(slide, 11.7, 7.04, 1, .25, '00 / 35', 10, MUTED)
    slide.notes_slide.notes_text_frame.text = (
        '【讲稿】第三阶段按四周展开：梁宇聪讲第10周过程与函数，黄智亮讲第11周触发器与窗口查询，'
        '林泽群讲第12周递归与事务，再由梁宇聪讲第13周并发与死锁。\n'
        '【依据】docs/reports/team-division-v2.0.md 中的周负责人；主讲按本轮材料安排标注，不代表新增个人签收。')
    return slide


def make_divider(prs, week):
    info = WEEKS[week]
    slide = new_slide(prs)
    rect(slide, 0, 0, 13.333, 7.5, NAVY)
    rect(slide, 0, 0, .2, 7.5, info['color'])
    txt(slide, .85, .55, 11.5, .4, '拾光书店 / 第三阶段 / 周次交接', 13, 'C8DBE6', True)
    txt(slide, .85, 1.38, 6.4, 1.0, f'Week {week}', 56, 'FFFFFF', True)
    txt(slide, .85, 2.62, 7.4, .8, info['title'], 32, 'FFFFFF', True)
    rect(slide, .88, 3.85, 5.7, .82, info['color'])
    txt(slide, 1.08, 3.99, 5.25, .5, '主讲人：' + info['speaker'], 26, 'FFFFFF', True)
    txt(slide, 8.45, 1.65, 3.95, .45, '本周讲什么', 22, 'FFFFFF', True)
    for i, topic in enumerate(info['topics']):
        txt(slide, 8.45, 2.45 + i * .82, 3.95, .68, f'{i+1:02d}  {topic}', 20, 'D7E8EF')
    txt(slide, .9, 5.3, 11.5, .55,
        '本周录屏待林泽群补录：递归查询 / 销售事务 / 补货收货事务'
        if week == 12 else '本周内容及录屏由同一主讲人完成，按本周页面顺序展开', 16, 'C8DBE6')
    txt(slide, .9, 6.74, 10.3, .4, '本节结束后交接至 ' + info['next'], 17, 'C8DBE6')
    txt(slide, 11.7, 7.04, 1, .25, '00 / 35', 10, 'C8DBE6')
    slide.notes_slide.notes_text_frame.text = (
        f'【交接】现在进入 Week{week}，由{info["speaker"]}主讲{info["title"]}。'
        f'本周结束后交接至{info["next"]}。\n【范围】' + '；'.join(info['topics']) + '。')
    return slide


def button(prs, source, target, label, x=9.25, y=.33, w=3.4, h=.36, color=TEAL):
    slide = prs.slides[source - 1]
    shape = rect(slide, x, y, w, h, color)
    shape.name = f'导航_{source}_至_{target}'
    frame = shape.text_frame
    frame.margin_top, frame.margin_left = Inches(.025), Inches(.1)
    p = frame.paragraphs[0]
    p.text = label
    p.font.name, p.font.size = 'Microsoft YaHei', Pt(12)
    p.font.bold = True
    p.font.color.rgb = RGBColor(255, 255, 255)
    shape.click_action.target_slide = prs.slides[target - 1]
    return shape


def week_for_page(page):
    for week, info in WEEKS.items():
        if info['start'] <= page <= info['end']:
            return week
    return {29: 10, 30: 11, 31: 11, 32: 11, 33: 11, 34: 13}.get(page)


def update_content(base, work):
    prs = Presentation(base)
    old_slides = list(prs.slides)
    extras = {'route': make_route(prs)}
    extras.update({f'w{w}': make_divider(prs, w) for w in WEEKS})
    by_slide_id = {x.id: x for x in list(prs.slides._sldIdLst)}
    order = [old_slides[x - 1] if isinstance(x, int) else extras[x] for x in FINAL_ORDER]
    ordered_nodes = [by_slide_id[slide.slide_id] for slide in order]
    for item in list(prs.slides._sldIdLst):
        prs.slides._sldIdLst.remove(item)
    for node in ordered_nodes:
        prs.slides._sldIdLst.append(node)

    for page, slide in enumerate(prs.slides, 1):
        slide._element.set('show', '0' if page in HIDDEN else '1')
        week = week_for_page(page)
        info = WEEKS.get(week)
        divider = page in {4, 7, 20, 23}
        for shape in slide.shapes:
            if shape.name.startswith('导航_'):
                shape._element.getparent().remove(shape._element)
                continue
            if shape.has_text_frame and shape.left > Inches(11) and shape.top > Inches(6.9):
                if re.fullmatch(r'\d{2}\s*/\s*\d+', shape.text.strip()):
                    set_text(shape, f'{page:02d} / 35')
            if info and not divider:
                if shape.top == 0 and shape.height < Inches(.2):
                    shape.fill.solid()
                    shape.fill.fore_color.rgb = RGBColor.from_string(info['color'])
                if (shape.has_text_frame and shape.text.strip() and shape.left < Inches(1)
                        and Inches(.30) < shape.top < Inches(.6)):
                    kind = '答辩备查' if page >= 29 else ('完整录屏' if page in HIDDEN else '主题讲解')
                    set_text(shape, f'Week{week} / 主讲：{info["speaker"]} / {kind}')
                    for run in shape.text_frame.paragraphs[0].runs:
                        run.font.color.rgb = RGBColor.from_string(info['color'])
                if (shape.has_text_frame and shape.text.strip() and shape.left < Inches(1)
                        and shape.top > Inches(6.9)):
                    set_text(shape, f'Week{week} / {info["speaker"]} / {info["title"]}')
                    shape.width = Inches(8.2)
        notes = slide.notes_slide.notes_text_frame
        notes.text = re.sub(r'【建议时长】[^\n]*\n?', '', notes.text)
        notes.text = notes.text.replace('presentation/数据库系统实验课程展示要求.docx',
                                        'presentation/参考资料/数据库系统实验课程展示要求.docx')
        notes.text = (f'【当前路线】{TIMES[page]} 秒；含章节交接在内共 360 秒。\n' if page in TIMES
                      else '【用途】完整录屏或答辩备查，不计入默认 6 分钟路线。\n') + notes.text
        notes.text = (f'【周次与主讲】Week{week}，{info["speaker"]}。\n' if info
                      else '【环节】开场、路线、验收或总结；由林泽群衔接。\n') + notes.text

    replace(prs.slides[0], {
        '数据库系统实验课程  /  第三阶段展示': '数据库系统实验课程 / 第三阶段展示 / Week10—13',
        '程序对象\n高级查询\n事务与并发': 'Week10 过程与函数\nWeek11 触发器与窗口\nWeek12 递归与事务\nWeek13 并发与死锁',
        '第二阶段简要回顾 25 秒  /  第三阶段重点展开  /  主讲含演示共 6 分钟':
        '按周交接主讲 / 默认课堂路线 6 分钟 / 完整录屏按需播放'})
    # Fit the now four-line topic list in the original cover card.
    for shape in prs.slides[0].shapes:
        if shape.has_text_frame and 'Week10 过程与函数' in shape.text:
            for p in shape.text_frame.paragraphs:
                for run in p.runs:
                    run.font.size = Pt(18)
    replace(prs.slides[2], {'01  /  前置成果回顾': '开场回顾 / 林泽群 / 第二阶段成果'})
    replace(prs.slides[25], {'第 17 页': '第 34 页', '第17页': '第34页'})
    notes = prs.slides[5].notes_slide.notes_text_frame
    notes.text = notes.text.replace('week10演示.mp4', 'Week10_01_存储过程与函数.mp4')
    prs.slides[25].notes_slide.notes_text_frame.text += '\n【媒体】Week13_01_死锁与同序更新.mp4；真实业务证据见第 34 页。'
    prs.slides[20].notes_slide.notes_text_frame.text += '\n【待补录】Week12_01_递归查询.mp4；录制指南见 presentation/录制指南/。'
    prs.slides[21].notes_slide.notes_text_frame.text += '\n【待补录】Week12_02_销售事务.mp4、Week12_03_补货收货事务.mp4；提交、幂等与失败回滚须保留实际证据。'

    for page, title in [(29, '附录 A：Week10 对象调用与统计口径'),
                        (30, '附录 B：Week11 触发器多行操作输出'),
                        (31, '附录 C：Week11 排名查询页面证据'),
                        (32, '附录 D：Week11 累计查询页面证据'),
                        (33, '附录 E：Week11 移动平均页面证据'),
                        (34, '附录 F：Week13 真实业务并发回归'),
                        (35, '附录 G：四周要求与材料位置对应')]:
        for shape in prs.slides[page - 1].shapes:
            if shape.has_text_frame and shape.text.startswith('附录 '):
                set_text(shape, title)
    references = ['05—06 / 29', '08—12 / 30', '13—21 / 31—33', '22 / 34', '24—26 / 34']
    shapes = [s for s in prs.slides[34].shapes if s.has_text_frame and s.text.strip()
              and Inches(4.9) < s.left < Inches(6) and Inches(2.4) < s.top < Inches(5.6)]
    assert len(shapes) == 5
    for shape, value in zip(shapes, references):
        set_text(shape, value)

    # Week11 movies and explicit returns remain inside that speaker's chapter.
    for movie in [m for m in MOVIES if m['week'] == 11]:
        x, w = (7, 2.7) if movie['page'] == 11 else ((9.95, 2.7) if movie['page'] == 12 else (9.25, 3.4))
        label = movie['file'].split('_', 2)[-1][:-4]
        button(prs, movie['back'], movie['page'], '播放' + label + ' · ' + mmss(movie['seconds']),
               x=x, w=w, color=WEEKS[11]['color'])
        button(prs, movie['page'], movie['back'], f'返回第 {movie["back"]} 页',
               x=10.27, y=6.47, w=2.4, h=.42, color=WEEKS[11]['color'])
        prs.slides[movie['back'] - 1].notes_slide.notes_text_frame.text += (
            f'\n【完整录屏】页顶按钮进入第 {movie["page"]} 页，播放后返回。')
    button(prs, 28, 29, '答辩附录 A—G · 第29—35页', x=8.5, w=4.15)
    for page in range(29, 36):
        button(prs, page, 28, '返回主讲总结', x=10.25, w=2.4)
    for j, (week, info) in enumerate(WEEKS.items()):
        button(prs, 2, info['start'], f'Week {week}', x=.65, y=1.85+j*1.05, w=1.85, h=.9, color=info['color'])
        button(prs, info['start'], 2, '返回四周总览', x=9.8, y=.55, w=2.6, h=.4, color=info['color'])
        button(prs, info['start'], info['start']+1, '进入本周内容', x=.9, y=6.05, w=2.6, h=.45, color=info['color'])
    # Handoffs are visible on the last ordinary page of each chapter.
    for source, target, text in [(6, 7, '交接 → Week11 黄智亮'), (18, 20, '交接 → Week12 林泽群'),
                                 (22, 23, '交接 → Week13 梁宇聪'), (26, 27, '交接 → 验收与总结')]:
        button(prs, source, target, text, x=9.25, y=7.02, w=2.35, h=.33,
               color=WEEKS[week_for_page(source)]['color'])
        prs.slides[source - 1].notes_slide.notes_text_frame.text += '\n【主讲交接】' + text + '。'
    prs.core_properties.title = '拾光书店 · 第三阶段展示 · Week10—13 按周分工版'
    prs.core_properties.subject = 'Week10 梁宇聪 / Week11 黄智亮 / Week12 林泽群 / Week13 梁宇聪'
    prs.core_properties.comments = '周负责人依据项目分工表；Week12 录屏待补，不代签个人验收。'
    target = work / 'weekly.pptx'
    prs.save(target)
    return target


def sections_and_render(path, work):
    rendered = work / 'rendered'
    rendered.mkdir()
    metadata = []
    section_data = []
    with powerpoint() as app:
        doc = app.Presentations.Open(str(path), False, False, False)
        try:
            while doc.SectionProperties.Count:
                doc.SectionProperties.Delete(1, False)
            for first, name in SECTIONS:
                doc.SectionProperties.AddBeforeSlide(first, name)
            for i in range(1, doc.SectionProperties.Count+1):
                section_data.append(dict(name=doc.SectionProperties.Name(i),
                                         start=doc.SectionProperties.FirstSlide(i),
                                         count=doc.SectionProperties.SlidesCount(i)))
            for page in range(1, doc.Slides.Count+1):
                slide = doc.Slides(page)
                slide.Export(str(rendered / f'{page:02d}.png'), 'PNG', 1600, 900)
                for j in range(1, slide.Shapes.Count+1):
                    shape = slide.Shapes(j)
                    if shape.Type == 16:
                        metadata.append(dict(page=page, name=shape.Name, length_ms=shape.MediaFormat.Length))
                print(f'Rendered {page}/35', flush=True)
            sectioned = work / 'sectioned.pptx'
            doc.SaveAs(str(sectioned), 24)
        finally:
            doc.Close()
    # Normalize ZIP compression without resaving through python-pptx, retaining native sections.
    import zipfile
    with ZipFile(sectioned) as source, ZipFile(TARGET, 'w', compression=zipfile.ZIP_DEFLATED) as dest:
        for info in source.infolist():
            dest.writestr(info.filename, source.read(info.filename))
    assert [x['page'] for x in metadata] == [x['page'] for x in MOVIES]
    assert all(x['length_ms'] > 0 for x in metadata)
    canvas = Image.new('RGB', (1920, 7*245), '#E8EDF3')
    draw = ImageDraw.Draw(canvas)
    font = ImageFont.truetype('C:/Windows/Fonts/msyh.ttc', 15)
    for page in range(1, 36):
        x, y = (page-1) % 5 * 384, (page-1) // 5 * 245
        image = Image.open(rendered / f'{page:02d}.png').convert('RGB')
        image.thumbnail((376, 212))
        canvas.paste(image, (x+4, y+26))
        week = week_for_page(page)
        label = f'{page:02d}  ' + (f'W{week} {WEEKS[week]["speaker"]}' if week else '开场 / 汇总')
        if page in HIDDEN:
            label += ' · 备查'
        draw.text((x+6, y+4), label, font=font, fill='#14283F')
    canvas.save(DEST / '第三阶段展示_逐页预览.png')
    return metadata, section_data


def verify(metadata, section_data):
    expected = {digest(m['path']): m for m in MOVIES}
    actual = {}
    with ZipFile(TARGET) as archive:
        assert archive.testzip() is None
        names = set(archive.namelist())
        for name in names:
            if name.startswith('ppt/media/') and name.endswith('.mp4'):
                actual[hashlib.sha256(archive.read(name)).hexdigest()] = name
            if name.endswith('.rels'):
                folder = posixpath.dirname(posixpath.dirname(name))
                for rel in etree.fromstring(archive.read(name)):
                    if rel.get('TargetMode') == 'External':
                        assert not any(t in rel.get('Type', '') for t in ['video', 'media'])
                        continue
                    target = posixpath.normpath(posixpath.join(folder, unquote(rel.get('Target')))).lstrip('/')
                    assert target in names, (name, target)
        assert set(actual) == set(expected)
        # All four native PowerPoint sections must be retained in the final file.
        xml = archive.read('ppt/presentation.xml').decode('utf-8')
        assert 'sectionLst' in xml and all(name in xml for _, name in SECTIONS)
    prs = Presentation(TARGET)
    assert len(prs.slides) == 35
    assert [i for i, slide in enumerate(prs.slides, 1) if slide._element.get('show') == '0'] == sorted(HIDDEN)
    for page, slide in enumerate(prs.slides, 1):
        text = '\n'.join(s.text for s in slide.shapes if s.has_text_frame)
        week = week_for_page(page)
        if week:
            assert ('Week'+str(week) in text or 'Week '+str(week) in text) and WEEKS[week]['speaker'] in text
        assert f'{page:02d} / 35' in text
    result = dict(presentation=str(TARGET.relative_to(ROOT)), slides=35, default_slides=len(TIMES),
                  default_seconds=sum(TIMES.values()), hidden_slides=sorted(HIDDEN), sections=section_data,
                  weeks={str(k): v for k, v in WEEKS.items()},
                  videos=[dict(file=str(m['path'].relative_to(ROOT)), page=m['page'],
                               sha256=sha, embedded_part=actual[sha]) for sha, m in expected.items()],
                  powerpoint_media=metadata,
                  checks=dict(zip_crc='PASS', package_targets='PASS', original_video_bytes='PASS',
                              native_sections='PASS', weekly_labels='PASS', external_movie_links=0))
    CHECK.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    print(f'PASS: 35 pages, 7 embedded originals, 7 sections; {TARGET.stat().st_size} bytes', flush=True)


def main():
    DEST.mkdir(exist_ok=True)
    with TemporaryDirectory(prefix='presentation-weekly-') as directory:
        work = Path(directory)
        base = base_deck(work)
        weekly = update_content(base, work)
        metadata, sections = sections_and_render(weekly, work)
        verify(metadata, sections)


if __name__ == '__main__':
    main()
