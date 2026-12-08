"""Build the standalone SSMS recursion example and the printable recording guide."""
from pathlib import Path
import re

from docx import Document
from docx.shared import Cm, Pt, RGBColor
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

PRESENTATION = Path(__file__).resolve().parent.parent
OUT = PRESENTATION / '录制指南'
ROOT = PRESENTATION.parent


def inline(paragraph, text):
    for i, part in enumerate(re.split(r'(`[^`]*`)', text)):
        run = paragraph.add_run(part[1:-1] if part.startswith('`') else part)
        if part.startswith('`'):
            run.font.name = 'Consolas'
            run.font.size = Pt(9)


def guide_docx():
    source = OUT / 'Week12_林泽群_录屏指南.md'
    # Remove zero-width characters accidentally introduced in a display filename.
    content = re.sub('[\u200b-\u200d\ufeff]', '', source.read_text(encoding='utf-8'))
    content = content.replace('（文件夹内实际文件名见下文）', '')
    source.write_text(content, encoding='utf-8')
    doc = Document()
    section = doc.sections[0]
    section.page_width, section.page_height = Cm(21), Cm(29.7)
    section.top_margin, section.bottom_margin = Cm(1.8), Cm(1.8)
    section.left_margin, section.right_margin = Cm(2), Cm(2)
    for name in ['Normal', 'Body Text', 'List Paragraph']:
        style = doc.styles[name]
        style.font.name = 'Microsoft YaHei'
        style.font.size = Pt(10)
        style.element.rPr.rFonts.set(qn('w:eastAsia'), '微软雅黑')
        style.paragraph_format.space_after = Pt(6)
        style.paragraph_format.line_spacing = 1.18
    for name, size in [('Title', 22), ('Heading 1', 16), ('Heading 2', 13)]:
        style = doc.styles[name]
        style.font.name = 'Microsoft YaHei'
        style.font.size = Pt(size)
        style.font.color.rgb = RGBColor.from_string('14283F')
        style.element.rPr.rFonts.set(qn('w:eastAsia'), '微软雅黑')
        style.paragraph_format.keep_with_next = True
    header = section.header.paragraphs[0]
    header.text = '拾光书店 / 第三阶段展示 / 林泽群 Week12 录屏指南'
    header.runs[0].font.size = Pt(8)
    header.runs[0].font.color.rgb = RGBColor.from_string('607185')
    footer = section.footer.paragraphs[0]
    footer.alignment = 2
    footer.add_run('第 ')
    field = OxmlElement('w:fldSimple')
    field.set(qn('w:instr'), 'PAGE')
    footer._p.append(field)
    footer.add_run(' 页')
    lines = content.splitlines()
    i = 0
    in_code = False
    while i < len(lines):
        line = lines[i]
        if line.startswith('```'):
            in_code = not in_code
            i += 1
            continue
        if in_code:
            p = doc.add_paragraph()
            p.paragraph_format.space_after = Pt(1)
            p.paragraph_format.line_spacing = 1
            run = p.add_run(line)
            run.font.name, run.font.size = 'Consolas', Pt(8.5)
            run._element.get_or_add_rPr().rFonts.set(qn('w:eastAsia'), '等线')
            shade = OxmlElement('w:shd')
            shade.set(qn('w:fill'), 'F3F6F9')
            p._p.get_or_add_pPr().append(shade)
            i += 1
            continue
        if not line.strip():
            i += 1
            continue
        if line.startswith('|'):
            rows = []
            while i < len(lines) and lines[i].startswith('|'):
                cells = [x.strip() for x in lines[i].strip().strip('|').split('|')]
                if not all(re.fullmatch(r':?-+:?', c) for c in cells):
                    rows.append(cells)
                i += 1
            table = doc.add_table(rows=0, cols=len(rows[0]))
            table.style = 'Table Grid'
            table.autofit = False
            n = len(rows[0])
            weights = {3: [.19, .36, .45], 4: [.22, .15, .44, .19]}.get(n, [1 / n] * n)
            for j, row in enumerate(rows):
                cells = table.add_row().cells
                for k, value in enumerate(row):
                    cells[k].width = Cm(17 * weights[k])
                    p = cells[k].paragraphs[0]
                    p.paragraph_format.space_after = Pt(4)
                    inline(p, value)
                    for run in p.runs:
                        run.font.size = Pt(9)
                        if j == 0:
                            run.font.bold = True
                            run.font.color.rgb = RGBColor(255, 255, 255)
                    if j == 0:
                        shade = OxmlElement('w:shd')
                        shade.set(qn('w:fill'), '14283F')
                        cells[k]._tc.get_or_add_tcPr().append(shade)
                trpr = table.rows[-1]._tr.get_or_add_trPr()
                trpr.append(OxmlElement('w:cantSplit'))
                if j == 0:
                    trpr.append(OxmlElement('w:tblHeader'))
            doc.add_paragraph().paragraph_format.space_after = Pt(2)
            continue
        if line.startswith('# '):
            doc.add_heading(line[2:], level=0)
        elif line.startswith('## '):
            doc.add_heading(line[3:], level=1)
        elif line.startswith('### '):
            doc.add_heading(line[4:], level=2)
        else:
            p = doc.add_paragraph(style='List Bullet' if line.startswith('- ') else 'Normal')
            inline(p, line[2:] if line.startswith('- ') else line)
        i += 1
    target = source.with_name('Week12_林泽群_录屏指南_网页与SSMS版.docx')
    doc.save(target)
    print(target)


def recursion_ssms():
    source = (ROOT / 'db/recursive_query.sql').read_text(encoding='utf-8-sig')
    source = re.sub(r'^:On Error exit\s*\nUSE \[\$\(DatabaseName\)\];\s*\nGO\s*\n', '', source)
    assert ':On Error' not in source and '$(DatabaseName)' not in source
    prefix = ('-- 林泽群 Week12 递归录屏；源：db/recursive_query.sql。\n'
              '-- 可在 tempdb 执行，仅操作当前会话临时表；完整执行查看四类边界。\n'
              "IF OBJECT_ID('tempdb..#category') IS NOT NULL DROP TABLE #category;\nGO\n")
    target = OUT / 'SQL辅助/Week12_01_递归_SSMS.sql'
    target.parent.mkdir(exist_ok=True)
    target.write_text(prefix + source, encoding='utf-8-sig')
    print(target)


if __name__ == '__main__':
    recursion_ssms()
    guide_docx()
