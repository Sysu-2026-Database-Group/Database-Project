"""Preserve the current 35-page weekly deck and insert the five Week12 pages."""
import hashlib
import json
from pathlib import Path
import re
import shutil
from zipfile import ZipFile

from PIL import Image, ImageDraw, ImageFont
from pptx import Presentation
from pptx.util import Inches
import win32com.client
import update_week12_presentation as u


def main():
    u.WORK.mkdir(parents=True, exist_ok=True)
    backup=u.WORK/'第三阶段展示_修改前.pptx'
    prs=Presentation(u.TARGET)
    if len(prs.slides)==40 and backup.exists():prs=Presentation(backup)
    if len(prs.slides)!=35:raise RuntimeError('Expected current 35-page deck or its original backup.')
    if not backup.exists():shutil.copy2(u.TARGET,backup)
    old=list(prs.slides)
    # Reuse the Week12 evidence layouts, leaving the existing weekly deck intact.
    sale,receive,videos=u.build_evidence_pages(prs)
    for sh in old[19].shapes:
        if sh.has_text_frame and '本周录屏待' in sh.text:
            u.set_text(sh,'三段实录已补齐：递归结果 / 销售确认 / 供应商收货')
    for sh in old[21].shapes:
        if sh.has_text_frame and sh.text=='模拟补货收货 · 一次提交':u.set_text(sh,'采购收货 · 一次提交')
    for idx in (20,21):
        tf=old[idx].notes_slide.notes_text_frame
        tf.text=re.sub(r'【待补录】[^\n]*','',tf.text)
        tf.text+='\n【已补齐】三段完整原片已嵌入；通过讲解页按钮进入。数据库实验未在本轮重跑。'
    old[20].notes_slide.notes_text_frame.text+='\n【实录】递归结果：5/1/0/0；路径/1/3/5/6/层级3。临时教学树未接入网页商品分类；可从视频01:00附近播放结果。'
    order=[*old[:22],sale,receive,*videos,*old[22:]]
    nodes={s.slide_id:n for s,n in zip(prs.slides,list(prs.slides._sldIdLst))}
    ordered_nodes=[nodes[s.slide_id] for s in order]
    for n in list(prs.slides._sldIdLst):prs.slides._sldIdLst.remove(n)
    for node in ordered_nodes:prs.slides._sldIdLst.append(node)
    for i,s in enumerate(prs.slides,1):
        for sh in s.shapes:
            if not sh.has_text_frame:continue
            if re.fullmatch(r'\d{2}\s*/\s*\d+',sh.text.strip()):u.set_text(sh,f'{i:02d} / 40')
            v=sh.text
            for a,b in [('第29—35页','第34—40页'),('第 34 页','第 39 页'),('第34页','第39页'),
                        ('23—26 页','28—31 页'),('presentation/数据库系统实验课程展示要求.docx','presentation/参考资料/数据库系统实验课程展示要求.docx')]:
                v=v.replace(a,b)
            if v!=sh.text:u.set_text(sh,v)
        tf=s.notes_slide.notes_text_frame
        tf.text=tf.text.replace('第 34 页','第 39 页')
    refs=['05—06 / 34','08—12 / 35','13—21 / 36—38','22—27 / 39','29—31 / 39']
    for sh,v in zip([sh for sh in old[34].shapes if sh.has_text_frame and Inches(4.9)<sh.left<Inches(6) and Inches(2.4)<sh.top<Inches(5.6)],refs):u.set_text(sh,v)
    u.button(old[20],videos[0],'播放递归原片 · 2:00',9.2,.35,3.45)
    u.button(sale,videos[1],'播放销售原片 · 3:59',9.2,.35,3.45)
    u.button(receive,videos[2],'播放收货原片 · 4:37',9.2,.35,3.45)
    for s,back in zip(videos,[old[20],sale,receive]):u.button(s,back,'返回实录讲解',10.3,6.55,2.35)
    u.button(old[21],sale,'销售实录 →',.85,5.65,2.5)
    u.button(old[21],receive,'收货实录 →',6.95,5.65,2.5)
    u.button(receive,old[22],'交接 → Week13 梁宇聪',9.1,6.85,3.55)
    sale._element.set('show','0');receive._element.set('show','0')
    prs.core_properties.comments='Week12三段实录已补齐；原有35页、七段视频和周次分工保留。本轮未重新执行数据库测试。'
    stage=u.WORK/'week12-staged.pptx';prs.save(stage)
    print('Staged 40 slides; original seven videos preserved.',flush=True)
    app=win32com.client.DispatchEx('PowerPoint.Application');had=app.Presentations.Count>0
    doc=None;media=[];rendered=u.WORK/'rendered';rendered.mkdir(exist_ok=True)
    final=u.WORK/'week12-final.pptx'
    try:
        doc=app.Presentations.Open(str(stage.resolve()),False,False,False)
        # Existing sections reference stable slide IDs and already follow the reorder.
        for i in range(1,41):
            s=doc.Slides(i);s.Export(str((rendered/f'{i:02d}.png').resolve()),'PNG',1600,900)
            for j in range(1,s.Shapes.Count+1):
                sh=s.Shapes(j)
                if sh.Type==16:media.append(dict(page=i,length_ms=sh.MediaFormat.Length))
            print('Rendered',i,flush=True)
        doc.SaveAs(str(final.resolve()),24)
    finally:
        if doc is not None:doc.Close()
        if not had and app.Presentations.Count==0:app.Quit()
    expected={hashlib.sha256(m['path'].read_bytes()).hexdigest():m['file'] for m in u.MOVIES}
    # Verify that the seven old media files survive unchanged as well.
    def media_hashes(p):
        with ZipFile(p) as z:
            return {hashlib.sha256(z.read(n)).hexdigest() for n in z.namelist()
                    if n.startswith('ppt/media/') and n.endswith(('.mp4','.bin'))}
    old_hashes=media_hashes(backup);actual=media_hashes(final)
    assert len(old_hashes)==7 and actual==old_hashes|set(expected)
    with ZipFile(final) as z:assert z.testzip() is None
    r=Presentation(final)
    assert len(r.slides)==40 and len(media)==10 and all(m['length_ms']>0 for m in media)
    for i,s in enumerate(r.slides,1):assert any(sh.has_text_frame and sh.text==f'{i:02d} / 40' for sh in s.shapes)
    # All internal package targets must resolve, including slide navigation.
    import posixpath
    from urllib.parse import unquote
    from lxml import etree
    with ZipFile(final) as z:
        names=set(z.namelist())
        for n in names:
            if not n.endswith('.rels'):continue
            folder=posixpath.dirname(posixpath.dirname(n))
            for rel in etree.fromstring(z.read(n)):
                if rel.get('TargetMode')=='External':continue
                target=posixpath.normpath(posixpath.join(folder,unquote(rel.get('Target')))).lstrip('/')
                assert target in names,(n,target)
    shutil.copy2(final,u.TARGET)
    canvas=Image.new('RGB',(1920,8*245),'#E8EDF3');draw=ImageDraw.Draw(canvas)
    font=ImageFont.truetype('C:/Windows/Fonts/msyh.ttc',15)
    for i in range(1,41):
        x,y=(i-1)%5*384,(i-1)//5*245
        im=Image.open(rendered/f'{i:02d}.png');im.thumbnail((376,212));canvas.paste(im,(x+4,y+26))
        draw.text((x+8,y+4),f'{i:02d}'+(' · Week12展开' if 23<=i<=27 else ''),font=font,fill='#14283F')
    canvas.save(u.DEST/'第三阶段展示_逐页预览.png')
    report=dict(slides=40,original_slides=35,new_slides=5,videos=10,powerpoint_media=media,
                original_seven_media_preserved=True,week12_original_video_sha256=expected,
                checks=['PowerPoint打开与逐页渲染通过','ZIP完整性通过','内部关系通过','页码通过','原片字节一致'],
                database_tests_rerun=False)
    (u.ROOT/'制作工具/Week12补录检查结果.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    print('PASS: 40 slides, ten embedded originals.',flush=True)


if __name__=='__main__':main()
