from pathlib import Path
import json
from pptx import Presentation
from pptx.util import Inches, Pt
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE, MSO_CONNECTOR
from docx import Document
from docx.shared import Inches as DI, Pt as DP, RGBColor as DC
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[1]
BASE = '第X周_组长林泽群_第三阶段展示'
NAVY='14283F'; TEAL='007F80'; GOLD='D39B3C'; INK='24364B'; MUTED='607185'; LIGHT='F3F6F9'; WHITE='FFFFFF'; RED='B34B45'
prs=Presentation(); prs.slide_width=Inches(13.333); prs.slide_height=Inches(7.5)
slides=[]

def rect(s,x,y,w,h,color,line=None):
    sh=s.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(x),Inches(y),Inches(w),Inches(h))
    sh.fill.solid(); sh.fill.fore_color.rgb=RGBColor.from_string(color)
    sh.line.fill.background() if line is None else None
    if line: sh.line.color.rgb=RGBColor.from_string(line)
    return sh

def txt(s,x,y,w,h,text,size=20,color=INK,bold=False,font='Microsoft YaHei'):
    sh=s.shapes.add_textbox(Inches(x),Inches(y),Inches(w),Inches(h)); tf=sh.text_frame
    tf.word_wrap=True; tf.margin_left=Inches(.02); tf.margin_right=Inches(.02); tf.margin_top=Inches(.03); tf.margin_bottom=0
    for i,line in enumerate(text.split('\n')):
        p=tf.paragraphs[0] if i==0 else tf.add_paragraph(); p.text=line
        p.font.name=font; p.font.size=Pt(size); p.font.bold=bold; p.font.color.rgb=RGBColor.from_string(color)
        p.space_after=Pt(8)
    return sh

def new(title,kicker,seconds,notes,sources,appendix=False):
    s=prs.slides.add_slide(prs.slide_layouts[6]); s.background.fill.solid(); s.background.fill.fore_color.rgb=RGBColor.from_string(WHITE)
    n=len(slides)+1
    rect(s,0,0,13.333,.13,TEAL if not appendix else GOLD)
    txt(s,.6,.35,11,.3,kicker,11,TEAL,True)
    txt(s,.6,.88,12.1,.65,title,30,NAVY,True)
    rect(s,.6,6.94,12.1,.012,'DDE4EC')
    txt(s,.6,7.05,10.7,.23,('答辩附录 · 按需跳转' if appendix else '拾光书店 · 第三阶段 v2.0')+'  |  '+sources[0],9,MUTED)
    txt(s,11.7,7.04,1.05,.25,f'{n:02d} / 17',10,MUTED)
    s.notes_slide.notes_text_frame.text=f'【建议时长】{seconds} 秒；'+('附录不计入6分钟。' if appendix else '主讲页。')+'\n【讲稿】\n'+notes+'\n【证据来源】\n'+'\n'.join(sources)
    slides.append(dict(n=n,title=title,seconds=seconds,notes=notes,sources=sources,appendix=appendix))
    return s

def card(s,x,y,w,h,label,body,accent=TEAL,size=19):
    rect(s,x,y,w,h,LIGHT); rect(s,x,y,.055,h,accent)
    txt(s,x+.2,y+.15,w-.4,.48,label,21,accent,True)
    txt(s,x+.2,y+.8,w-.4,h-.9,body,size)

def banner(s,text,y=6.12,color=TEAL):
    rect(s,.65,y,12.0,.57,color); txt(s,.85,y+.06,11.6,.45,text,18,WHITE,True)

def table(s,x,y,width,cols,rows,widths=None,size=17,rh=.65):
    widths=widths or [1/len(cols)]*len(cols)
    xx=x
    for i,c in enumerate(cols):
        w=width*widths[i];rect(s,xx,y,w,.55,NAVY);txt(s,xx+.12,y+.06,w-.2,.44,c,size,WHITE,True);xx+=w
    yy=y+.55
    for row in rows:
        xx=x
        for i,c in enumerate(row):
            w=width*widths[i];rect(s,xx,yy,w,rh,LIGHT if rows.index(row)%2==0 else WHITE);txt(s,xx+.12,yy+.07,w-.2,rh-.08,str(c),size);xx+=w
        yy+=rh

def picture(s,path,x,y,w,h,crop=None):
    from PIL import Image
    from io import BytesIO
    im=Image.open(path)
    if crop: im=im.crop(crop)
    iw,ih=im.size; ratio=min(w/iw,h/ih)
    ww,hh=iw*ratio,ih*ratio
    data=BytesIO(); im.save(data,format='PNG'); data.seek(0)
    s.shapes.add_picture(data,Inches(x+(w-ww)/2),Inches(y+(h-hh)/2),width=Inches(ww),height=Inches(hh))

s=new('让每一笔销售与补货，都能对账、回滚、复现','数据库系统实验课程  /  第三阶段展示',15,
      '我们是拾光书店项目组，成员为林泽群、黄智亮、梁宇聪。第二阶段已经完成数据设计和应用入口。本次重点说明第10至13周如何通过数据库编程、事务和并发控制，保证销售与补货的数据一致性。', ['presentation/数据库系统实验课程展示要求.docx','README.md'])
rect(s,.65,1.95,7.8,3.65,NAVY)
txt(s,.95,2.3,7.2,1.4,'拾光书店\n数据库编程与事务处理',32,WHITE,True)
txt(s,.95,4.22,7,1,'单门店 + 线上预订到店自提\n林泽群 · 黄智亮 · 梁宇聪',19,'C8DBE6')
card(s,8.8,1.95,3.85,3.65,'本次主线','程序对象\n高级查询\n事务与并发',TEAL,24)
banner(s,'第二阶段简要回顾 25 秒  /  第三阶段重点展开  /  主讲含演示共 6 分钟')

s=new('第二阶段：模型、受限入口与应用流程已经打通','01  /  前置成果回顾',25,
      '第二阶段围绕共享库存建模，可售量等于在架量减已订量。规范化按函数依赖逐表判断；例如预订到期时刻是有意保留的派生值，不能笼统声称所有表都严格满足3NF。迁移通过前后查询和回归核对语义。应用提供顾客、收银、库管、店长入口，DAO采用问号占位符绑定参数，并验证非法输入和越权。下面把重点转到数据库内部。',
      ['docs/reports/report-web-v1.0.md','docs/design/design-normalization-v1.0.md','db/migration.sql','db/results/week-6/acceptance/README.md','app/dao.py'])
card(s,.65,1.9,3.85,3.55,'模型与取舍','可售量 = 在架 − 已订\n单头 + 明细 + 历史快照\n逐表分析函数依赖\n有意保留部分派生冗余',size=20)
card(s,4.75,1.9,3.85,3.55,'迁移与语义','migration.sql 增量迁移\n迁移前后查询对照\n保留成交历史口径\n约束与业务回归验证',size=20)
card(s,8.85,1.9,3.85,3.55,'应用与权限','四角色完整业务入口\n商品 → 预览 → 成交回执\nDAO 的 ? 参数绑定\n非法输入 / 越权反馈',size=20)
banner(s,'第三阶段继续沿用既有业务模型，把一致性落实到数据库执行过程')

s=new('程序对象各司其职：计算复用，写入受控','02  /  存储过程与函数',35,
      '销售统计过程提供门店总计，销售汇总表值函数提供每商品行集。这里按成交口径统计，不能和后面扣除退货的净口径混用。补货函数计算目标可售量与当前可售量的差值，低于零取零，它只给建议，不自动入库。库存调整过程在调用方事务内同步更新商品库存和库存流水。历史用例中，在架12、已订4、目标10，建议补2；统计用例是2单4件，原价45元、实收42.25元。',
      ['db/results/week-10/object-contracts.md','db/results/week-10/sql-cases.txt','db/procedure.sql','db/function.sql'])
table(s,.65,1.85,12,['对象 / 类型','职责','已有调用结果'],[
 ['usp_sales_statistics · 过程','门店总计 + 商品明细','2 单 / 4 件；实收 42.25'],
 ['fn_sales_by_goods · 表值函数','每商品销量、原价、订单数','商品 3：3 件 / 原价 30.00'],
 ['fn_replenishment_quantity · 标量函数','max(0, 目标可售量 − 可售量)','12 − 4 = 8；目标 10 → 建议 2'],
 ['usp_replenishment · 过程','授权读取补货建议，不写采购单','同参重查：库存和流水不变'],
 ['usp_adjust_stock · 过程','事务内更新库存 + 写审计流水','报损 1 件：12 → 11；只写一次'],
],widths=[.37,.34,.29],size=16,rh=.69)
banner(s,'调用结果摘自第 10 周隔离副本验收；完整对象名与参数见附录 A')

s=new('库存审计按集合校验，订单完成由过程保障','03  /  触发器与完成规则',30,
      '库存审计触发器监听库存流水插入，检查前后库存非负、差值正确，以及每个商品本批最后一条流水与当前库存一致。它使用inserted集合和ROW_NUMBER，所以一次两行也能处理；历史记录中多行正例通过，错误after返回52403。库存及流水的主保障仍是库存调整过程的同一事务。订单完成方面，项目没有已完成状态，经助教确认采用销售事务提交即完成，由过程校验、请求键和唯一索引防止非法或重复成交。',
      ['db/results/week-11/README.md','db/trigger.sql','db/tests/week-11-trigger.sql','docs/reports/report-week-11.md'])
card(s,.65,1.9,5.85,3.65,'库存审计触发器','AFTER INSERT ON stock_movement\n数量差 = stock_after − stock_before\n本批最后 after = 当前物理库存\ninserted 集合 + ROW_NUMBER()',size=20)
card(s,6.75,1.9,5.9,3.65,'订单完成规则：过程校验','事务提交成功即完成销售\n校验明细、商品、库存与报价\n请求键 + 内容哈希，防重复提交\n取货增加状态锁与唯一索引',size=20)
txt(s,.9,5.68,11.8,.35,'实测：单行 / 库存减少 / 一次两行均 PASS；非法 after 被 52403 拒绝',17,TEAL,True)
banner(s,'助教确认的实现取舍：订单完成不新增触发器；详见第 11 周报告',color=NAVY)

s=new('高级查询：先统一净口径，再解释窗口的意义','04  /  排名、累计与移动平均',35,
      '三类窗口查询采用统一净口径：销量扣退货，实收按原价比例分摊后扣退款，退货归回原销售。排名用RANK保留并列，例如4件第一、两个3件并列第二，下一名是第四。累计按日期求和，九月样例最终15件、633.30元。移动平均先补齐日历日期，再做三行窗口；9月25至27日销量1、3、0，所以均值1.33。补零保证三行代表三个日历日。',
      ['db/results/week-11/README.md','db/window_query.sql','db/function.sql'])
card(s,.65,1.88,3.85,3.9,'排名 · 看相对位置','RANK() 保留并列\n4 件 → 第 1\n3、3 件 → 并列第 2\n2 件 → 第 4\n可切换销量 / 收入 / 订单',size=20)
card(s,4.75,1.88,3.85,3.9,'累计 · 看期间贡献','SUM(...) OVER (...)\nUNBOUNDED PRECEDING\n至 CURRENT ROW\n2026 年 9 月样例：\n15 件 / 633.30 元',size=20)
card(s,8.85,1.88,3.85,3.9,'移动平均 · 平滑波动','先补齐日历，无销售填 0\nROWS 2 PRECEDING\n9/25—9/27：1、3、0\n3 日平均净销量 1.33\n平均净收入 50.13 元',size=20)
banner(s,'净口径按原成交日期归集退货，与第 10 周成交统计口径分别说明')

s=new('层级递归：锚点找根，递归成员找后代','05  /  递归 CTE',20,
      '递归查询使用独立临时教学树，因为实际商品只有图书和文创两个平级类型。锚点定位根，递归成员沿parent_id寻找子节点，并累计相对层级和ID路径。路径防重复访问，最大递归100层。实际断言中，根节点有5个后代，中间节点有1个，叶和不存在编号都返回0，但root_exists可以区分二者。',
      ['db/recursive_query.sql','db/results/week-12/sql-results/recursive-query.log','docs/reports/report-week-12.md'])
card(s,.65,1.9,5.35,3.9,'临时教学树（不写经营分类）','图书 #1\n ├ 文学 #2 → 中国文学 #4\n └ 计算机 #3 → 数据库 #5\n                     └ SQL Server #6',size=21)
card(s,6.25,1.9,6.4,3.9,'递归与边界验证','锚点：category_id = root_id\n递归：child.parent_id = 当前节点\n返回：相对层级 + 完整 ID 路径\n根 / 中间 / 叶 / 不存在：5 / 1 / 0 / 0\n防重复访问 + MAXRECURSION 100',size=20)
banner(s,'业务边界如实说明：此处演示层级遍历能力，未扩展持久商品分类模型')

s=new('事务边界：销售与收货都要求整笔一致','06  /  提交、回滚与幂等',35,
      '销售事务统一提交销售单、明细、库存及其流水、资金、相关积分和请求结果。收货要求采购单已审批且已付款，统一提交库存、入库流水、采购状态、收货人和时间以及请求结果。内部库存过程不单独提交，由外层业务过程控制边界。同一请求键同内容返回原结果。故障测试在首项库存和流水已写入后注入错误，比较前后快照确认没有半张单或半次入库；并在清理前检查事务状态。',
      ['docs/reports/report-week-12.md','db/results/week-12/README.md','db/order_transaction.sql','db/restock_transaction.sql','db/results/week-10/README.md'])
card(s,.65,1.9,5.85,3.65,'销售确认 · 一次提交','sale / sale_item\ngoods / stock_movement\nfund_flow / 相关 point_movement\n请求结果；取货还更新预订状态',size=21)
card(s,6.75,1.9,5.9,3.65,'模拟补货收货 · 一次提交','前置：已审批 + 已付款\ngoods / stock_movement\n采购状态 + received_by / received_at\n请求结果，同键重放不重复入库',size=21)
banner(s,'中途故障：写入整体撤销；入口返回后核对业务快照及事务状态')

s=new('现场演示：销售未提交时，补货为什么等待？','07  /  双会话演示 · 45 秒',45,
      '现在在专用教学实验库演示。A将P从10减到8，保持事务未提交。B给同一商品补5件，它会等待A持有的排他锁。这里执行A的提交步骤，销售完成标记写入并提交，B继续并提交。最终P等于10减2加5，也就是13，销售和补货完成标记都是1。若A改为回滚，销售扣减和完成记录撤销，B完成后P是15。真实业务入口的对应证据在下一页和附录。',
      ['db/week-13/README.md','db/week-13/write-wait-a.sql','db/week-13/write-wait-b.sql','db/results/week-13/dual-session-rcsi-off.log'])
table(s,.65,1.9,12,['会话 A · 销售','会话 B · 补货','观察结果'],[
 ['A1：P = 10 − 2，暂不提交','尚未执行','A 内看到 8，持有 P 的 X 锁'],
 ['保持事务打开','B1：P = P + 5','B 等待相同商品的写锁'],
 ['A2_COMMIT：标记销售完成并提交','B1 自动继续，补货提交','P = 13；S = 1，R = 1'],
 ['对照：A2_ROLLBACK（另一轮）','B1 继续并提交','P = 15；S = 0，R = 1'],
],widths=[.34,.30,.36],size=18,rh=.8)
banner(s,'专用简化商品 / 单据表；现场主演提交轮，回滚轮保留完整日志证据')

s=new('隔离级别改变可见性，写入仍需等待冲突锁','08  /  隔离现象与真实业务回归',35,
      '脏读实验中，未提交读看到补货后的15，但对方回滚后实际还是10。已提交读不会看到这个脏值：RCSI关闭时等待，开启时可直接读到已提交版本10。已提交读下两次读取可以是10和15，可重复读则保持已读行的共享锁，两次都是10，但仍不能排除幻读。真实销售入口还验证了两单各买6件争用10件库存，结果只有一单成交，最终剩4件。',
      ['db/results/week-13/README.md','db/results/week-13/dual-session-rcsi-on.log','db/results/week-13/business-regression.log'])
table(s,.65,1.9,12,['实验设置','实测读取 / 等待','业务解释'],[
 ['READ UNCOMMITTED','读到 15；回滚后实际 10','允许脏读，不能据此承诺库存'],
 ['READ COMMITTED，RCSI OFF / ON','等待后读 10 / 直接读版本 10','RCSI 会改变读写阻塞表现'],
 ['READ COMMITTED 两次读取','10 → 15','可能出现不可重复读'],
 ['REPEATABLE READ 两次读取','10 → 10；补货等待','保护已读数据，仍可能有幻读'],
],widths=[.34,.32,.34],size=17,rh=.73)
banner(s,'真实入口争用：库存 10，两单各买 6 → 一单成交 / 一单不足 / 最终库存 4')

s=new('死锁改进：让商品以同一顺序取锁与更新','09  /  循环等待与改进结果',35,
      '反向更新时，A先持有P再等Q，B先持有Q再等P，形成循环等待。本实验把B设为低优先级，B收到1205并回滚，只有销售完成，P、Q是8和7。重置后两边统一按商品编号先P后Q，B在P处等待且尚未占用Q，A可以完成，本例循环消失，最终P、Q是13和12。真实业务即使以Q、P传入，也验证流水按P、Q写入。这个改进消除了本例循环，不能宣称系统永远不会死锁。',
      ['db/results/week-13/README.md','db/week-13/deadlock-a.sql','db/week-13/deadlock-b.sql','db/results/week-13/business-regression.log'])
card(s,.65,1.9,5.85,3.8,'反向顺序 → 循环等待','A：持有 P  →  等待 Q\nB：持有 Q  →  等待 P\nB 为低优先级，被选中回滚：1205\n结果 P=8、Q=7；S=1、R=0',accent=RED,size=22)
card(s,6.75,1.9,5.9,3.8,'统一顺序 → 本例正常等待','A：P → Q → 提交\nB：等待 P → Q → 提交\nB 等 P 时尚未持有 Q\n结果 P=13、Q=12；S=1、R=1',size=22)
banner(s,'真实路径也验证 goods_id 顺序；统一顺序后仍可能出现普通阻塞')

s=new('证据覆盖正例、反例、回滚与并发结果','10  /  验证范围与证据',30,
      '这些结论有按周归档的代码和原始证据。第10周验证过程和函数调用，第11周验证触发器与窗口查询，第12周验证递归、销售和收货事务，第13周补齐隔离和死锁对照。最近一次记录是12月2日的138项全量测试通过，失败、错误、跳过都是0，状态恢复和临时登录清理也通过。这是历史验收记录，本次材料制作未重新运行数据库实验；也不将它表述成跨机器验收。',
      ['db/results/week-13/README.md','db/results/week-13/summary.json','db/results/week-10/README.md','db/results/week-11/README.md','db/results/week-12/README.md'])
table(s,.65,1.9,8.25,['覆盖内容','关键结果','证据目录'],[
 ['过程 / 函数','2 单 4 件；建议补 2','week-10'],
 ['触发器 / 窗口','多行 PASS；非法 after 拒绝','week-11'],
 ['递归 / 两项事务','5/1/0/0；中途失败整体回滚','week-12'],
 ['隔离 / 死锁 / 真实争用','1205 → 同序通过；争用剩 4','week-13'],
],widths=[.28,.49,.23],size=17,rh=.78)
rect(s,9.2,1.9,3.45,3.68,NAVY);txt(s,9.5,2.3,2.9,1,'138',58,WHITE,True)
txt(s,9.5,3.52,2.9,1.65,'项全量测试通过\n2026-12-02 历史验收\n失败 / 错误 / 跳过 = 0',17,'D7E8EF')
banner(s,'验证环境：本机 SQL Server 隔离副本；本次制作未重新执行数据库测试',color=NAVY)

s=new('本阶段交付：把业务规则变成可验证的数据库行为','11  /  总结与问答',20,
      '本阶段的成果可以归纳为三点：过程和函数让计算口径一致、写入入口受控；事务让销售、库存、资金与单据整笔提交或撤销；并发实验用锁、隔离和取锁顺序解释最终结果。展示材料保留了课程要求与具体证据的对应关系。订单完成采用助教确认的过程方案，递归采用独立教学树，边界都已说明。下面进入问答。',
      ['docs/reports/report-week-11.md','docs/reports/report-week-12.md','db/results/week-13/README.md'])
card(s,.65,2,3.85,3.5,'可复用','过程与函数\n统一计算口径\n限定写入入口',size=25)
card(s,4.75,2,3.85,3.5,'可回滚','单据、库存、资金\n在同一事务中\n整体提交或撤销',size=25)
card(s,8.85,2,3.85,3.5,'可解释','等待、可见性、死锁\n对应会话和具体商品\n以日志和结果复核',size=25)
banner(s,'问答 2 分钟  /  下一组切换 1 分钟  /  后续页为答辩与故障备用')

s=new('附录 A：对象调用与统计口径','答辩备查  /  参数、权限与边界',0,
      '完整调用参数见object-contracts.md。身份参数均包含employee_phone与session_version。第10周原价与成交实收统计，和第11周归回原销售的净统计不同；不能将两组样例数字直接比较。',
      ['db/results/week-10/object-contracts.md','docs/reports/report-week-11.md'],True)
table(s,.65,1.9,12,['对象（完整名）','核心参数 / 输出'],[
 ['api.usp_sales_statistics','店长身份 + from_date, to_date → result_json'],
 ['dbo.fn_sales_by_goods','from_date, to_date → 商品销量、原价、订单数'],
 ['dbo.fn_replenishment_quantity','goods_id, target → 建议量；非法参数返回 NULL'],
 ['api.usp_replenishment','库管身份 + goods_id, target → 库存与建议 JSON'],
 ['api.usp_adjust_stock','调用方活动事务 + 商品 / delta / 类型 / 来源 → 库存及流水'],
],widths=[.44,.56],size=17,rh=.69)
banner(s,'补货建议 ≠ 已采购 / 已入库；实际入库经 receive 业务事务完成')

s=new('附录 B：排名查询的页面证据','答辩备查  /  固定样例日期',0,
      '三张截图来自第11周演示副本，区间同为2026-09-01至2026-09-30。左图按净收入，中图按净订单数，右图是游客看到的净销量视图。中图第三名有四个并列，因为RANK保留并列并跳号到第七。游客只返回净销量，请求收入或订单数会自动回退，不会报越权错误。',
      ['db/results/week-11/screenshots/03-ranking-manager-revenue.png','db/results/week-11/screenshots/04-ranking-manager-orders.png','db/results/week-11/screenshots/01-ranking-guest-quantity.png','db/results/week-11/README.md'],True)
txt(s,.65,1.62,3.8,.35,'净收入 · 店长',17,TEAL,True)
txt(s,4.75,1.62,3.8,.35,'净订单数 · 店长',17,TEAL,True)
txt(s,8.85,1.62,3.8,.35,'净销量 · 游客',17,TEAL,True)
picture(s,ROOT/'db/results/week-11/screenshots/03-ranking-manager-revenue.png',.65,2.0,3.8,3.4,(296,118,1392,1095))
picture(s,ROOT/'db/results/week-11/screenshots/04-ranking-manager-orders.png',4.75,2.0,3.8,3.4,(296,118,1392,1095))
picture(s,ROOT/'db/results/week-11/screenshots/01-ranking-guest-quantity.png',8.85,2.0,3.8,3.4,(296,118,1392,1095))
banner(s,'区间 2026-09-01—09-30；游客只返回净销量，非店长请求收入 / 订单数自动回退，不报错')

s=new('附录 C：累计查询的页面证据','答辩备查  /  固定样例日期',0,
      '同一区间两种模式。按日期从小到大逐日累加，只展示有销售的日期，不补零，最终15件、633.30元。按商品先按净收入降序，再沿该顺序累加，最后一行同样是633.30元。两条路径总额一致，说明累计没有因为明细行数而重复计数。',
      ['db/results/week-11/screenshots/05-cumulative-date.png','db/results/week-11/screenshots/06-cumulative-product.png','db/results/week-11/README.md'],True)
txt(s,.65,1.85,5.85,.4,'按日期累计 · 2026 年 9 月',19,TEAL,True)
txt(s,6.75,1.85,5.85,.4,'按商品累计 · 净收入降序',19,TEAL,True)
picture(s,ROOT/'db/results/week-11/screenshots/05-cumulative-date.png',.65,2.35,5.85,3.45,(295,483,1395,1150))
picture(s,ROOT/'db/results/week-11/screenshots/06-cumulative-product.png',6.75,2.35,5.85,3.45,(295,483,1395,1150))
banner(s,'两种模式末行均为 15 件 / 633.30 元；日期模式只列有销售的日期，不补零')

s=new('附录 D：移动平均的页面证据','答辩备查  /  固定样例日期',0,
      '左图指定2026-09-27，窗口为09-25至09-27，窗口内当日无销售按0计入，三日平均净销量1.33、净收入50.13元。右图指定2026-11-20，窗口内完全没有销售，页面给出提示并返回三行0，说明补零发生在日期序列上，不是跳过空日期。',
      ['db/results/week-11/screenshots/07-moving-average.png','db/results/week-11/screenshots/08-moving-average-empty.png','db/results/week-11/README.md'],True)
txt(s,.65,1.85,5.85,.4,'3 日移动平均 · 指定 2026-09-27',19,TEAL,True)
txt(s,6.75,1.85,5.85,.4,'同一查询 · 2026-11-20 窗口无销售',19,TEAL,True)
picture(s,ROOT/'db/results/week-11/screenshots/07-moving-average.png',.65,2.35,5.85,3.45,(295,400,1395,1050))
picture(s,ROOT/'db/results/week-11/screenshots/08-moving-average-empty.png',6.75,2.35,5.85,3.45,(295,400,1395,1050))
banner(s,'窗口 = 指定日及其前 2 个日历日；无销售补 0，三行均值仍是三个日历日的平均')

s=new('附录 E：真实业务入口的并发回归证据','答辩备查  /  原始日志摘录',0,
      '原始日志区分简化实验表和真实goods入口。真实业务输入Q、P，实际按P、Q处理。提交轮最终13、12；销售回滚、收货提交轮最终15、13。收货同键重放只入库一次。争用用例两单各买6件，10件库存只完成一单，最终4件。锁记录中B等待goods键的U锁，A持有对应X锁。',
      ['db/results/week-13/business-regression.log','db/results/week-13/README.md'],True)
rect(s,.65,1.9,12,3.55,NAVY)
txt(s,.95,2.15,11.4,3.1,'Week 13 real sale commit:\n  ordered goods 3,4; receipt committed once; P=13, Q=12\nWeek 13 real sale rollback:\n  ordered goods 3,4; receipt committed once; P=15, Q=13\nWeek 13 sale race:\n  two requests of 6; one order / one stock movement; P=4',20,WHITE,font='Consolas')
banner(s,'真实锁记录：A 在 goods 键持有 X；B 对同一键的 U 请求为 WAIT')

s=new('附录 F：评分要求与材料位置逐项对应','答辩备查  /  完整性核对',0,
      '主讲展示代表性流程，附录和指南补齐全部要求。评分重心是设计依据、实现逻辑、验证过程。6分钟不逐条运行所有脚本；如需详细参数、正反例或清理方法，按指南证据索引定位。',
      ['presentation/数据库系统实验课程展示要求.docx','db/results/week-10/README.md','db/results/week-11/README.md','db/results/week-12/README.md','db/results/week-13/README.md'],True)
table(s,.65,1.88,12,['课程要求','主讲页 / 附录','原始证据'],[
 ['销售统计、库存调整、两类函数','03 / 13','week-10；procedure.sql / function.sql'],
 ['库存审计、完成规则、多行验证','04 / 仓库日志','week-11；trigger.sql / sale-entry.sql'],
 ['排名、累计、移动平均、递归','05—06 / 14—16','week-11、12；window / recursive_query.sql'],
 ['销售、补货的提交及回滚','07—08 / 17','week-10、12、13；两项 transaction.sql'],
 ['双会话、隔离、死锁与改进','08—10 / 17','week-13；双会话日志 + 真实业务回归'],
],widths=[.36,.20,.44],size=17,rh=.7)
banner(s,'内容完整性 65%  /  演示与证据 20%  /  表达与问答 15%')

assert sum(x['seconds'] for x in slides)==360
prs.save(OUT/(BASE+'.pptx'))
(OUT/'slides_manifest.json').write_text(json.dumps(slides,ensure_ascii=False,indent=2),encoding='utf-8')

guide='''# 拾光书店 · 第三阶段展示指南

## 1. 使用范围与交付文件

本指南配套《第X周_组长林泽群_第三阶段展示.pptx》。PPT共18页：第1—12页为6分钟主讲（包含45秒现场演示），第13—18页为答辩与故障备用。第二阶段只用第2页、25秒简要回顾。第10—13周的数据库编程、查询、事务和并发为重点。

制作依据为仓库中实际存在的 `presentation/数据库系统实验课程展示要求.docx`。用户所述“数据库系统实验课程展示第三阶段要求.docx”未在目录中找到；现有要求文档包含完整的第三阶段条款。若另有单独修订版，提交前应以该修订版复核。

课程规定每组9分钟：讲解与演示6分钟、问答2分钟、切换1分钟。展示前一天提交，文件名中的“第X周”须替换成实际场次周次；组长姓名依据项目README填写为林泽群。全部组员参与准备并到场。本指南是展示操作材料，不另写重复实验报告。

PPT备注包含逐页讲稿和证据来源；建议用PowerPoint的“演讲者视图”排练。PDF便于预览和备用，但不包含演讲者备注。全部测试数字均引自仓库已有验收记录，本次制作未重新运行数据库实验。

## 2. 演讲逻辑与时间分配

建议开场直接提出问题：线上预订与线下销售共享库存，销售和补货并发发生时，怎样保证每一笔单据、库存和资金都一致？按“成果概览—关键设计—运行验证—总结”展开。

| 页 | 内容 | 秒数 | 累计 |
| --- | --- | ---: | --- |
'''
elapsed=0
for m in slides[:12]:
    elapsed+=m['seconds'];guide+=f"| {m['n']:02d} | {m['title']} | {m['seconds']} | {elapsed//60}:{elapsed%60:02d} |\n"
guide+='''
建议分工（仅为排练建议，不代表实际开发贡献）：讲解人甲负责第1—4页；讲解人乙负责第5—7页；讲解人丙负责第8—12页及SSMS操作；其他人协助定位证据与回答问题。主讲人也可一人贯穿，成员按已掌握内容参与问答。第三阶段个人开发分工未有完整签收依据，现场只陈述本人实际完成的工作。

若超时：第2页压到15秒；第6页压到15秒；第11页只讲最近一次138项历史验收。第8页现场操作超过45秒，立即切回PPT，展示第17页原始证据并解释结果。现场失败应如实说明，不将历史日志冒充实时输出。

## 3. 展示前准备

1. 提前一天完成实机排练，确认SQL Server实例名、SSMS连接、PPT字体和投影可读性。预留主讲页；附录不用连续讲。
2. 固定统计日期：排名与累计为2026-09-01—09-30，移动平均为2026-09-27。默认“最近30天”可能无样例数据。
3. 主演示使用全新的专用实验库，名称以 `ShiguangBookstoreWeek13Lab` 开头。简化实验库只需setup.sql创建两张教学表，不必部署整套Web模型；实际业务调用的证据另行展示。
4. 在同一个实验库打开SSMS窗口A、B，另备观察窗口C。确认A、B的SPID不同，界面同时可见或能快速切换。建议调大编辑器与结果字体到18—20。
5. 备用证据：第14—16页三类窗口查询截图、第17页真实并发日志；另提前打开 `db/results/week-13/dual-session-rcsi-off.log` 和 `business-regression.log`。
6. 若额外展示Web，使用演示副本及已有本地账号，先执行项目已有doctor检查。不要在课上新建正式账号、重新初始化经营库或等待完整测试。

## 4. 主演示操作：锁等待与销售提交（45秒）

### 4.1 课前一次性初始化

在SSMS连接本机实例，以有建库权限的连接在master执行下面语句；若同名库已存在，使用另一个新名称，避免覆盖数据。

```sql
CREATE DATABASE [ShiguangBookstoreWeek13LabPresentation20261205];
```

把A、B、C的数据库下拉框都切换到这个新库。A只执行一次 `db/week-13/setup.sql`。A和B分别执行 `db/week-13/session.sql`，记录SPID、SQL Server版本、隔离级别、RCSI。该新库的RCSI值以实际查询为准；写写冲突在两种RCSI配置下都需锁协调。

session.sql默认锁超时15秒，课堂切换可能来不及。执行session.sql后，在A、B各执行以下语句延长为60秒（只影响当前会话）：

```sql
SET LOCK_TIMEOUT 60000;
SELECT @@SPID AS session_id, @@TRANCOUNT AS open_transactions;
```

课前确认A、B的开放事务均为0，再在A执行 `db/week-13/reset.sql`，看到P=10、Q=8。准备A脚本 `write-wait-a.sql`、B脚本 `write-wait-b.sql`，只执行当前STEP对应的片段。A的COMMIT分支与ROLLBACK分支互斥，绝不能把整个A脚本一次执行。

### 4.2 现场逐步操作

| 时间 | 操作 | 预期和解说 |
| --- | --- | --- |
| 0—8秒 | A执行A1片段（BEGIN TRAN、P减2、SELECT） | A内看到P=8；事务尚未提交，持有P的X锁。 |
| 8—18秒 | B执行完整B1片段 | 补5件请求等待；强调等的是同一商品键上的写锁。 |
| 18—28秒 | A执行A2_COMMIT片段 | 销售完成标记写入后COMMIT；B随之继续并提交。 |
| 28—40秒 | 空闲窗口执行下方核对查询 | P=13、Q=8；S=1、R=1；A、B各自事务计数为0。 |
| 40—45秒 | 回到第8页 | 解释10−2+5=13；回滚轮为15，完整日志在备用页。 |

```sql
SELECT product, quantity FROM dbo.week13_stock ORDER BY product;
SELECT document, completed FROM dbo.week13_document ORDER BY document;
SELECT @@TRANCOUNT AS open_transactions, XACT_STATE() AS transaction_state;
```

第三条查询只能报告当前连接状态，所以A、B均须各自核对。简化表中的S/R分别代表销售/补货完成，不是项目真实销售表结构。真实入口的库存、单据、流水及请求结果通过附录E和原始日志证明。

需要现场锁证据时：B等待期间，在具备相应DMV权限的C窗口打开 `db/week-13/observe.sql`，按文件说明填入A/B的SPID，观察KEY上的X锁及WAIT。主讲45秒内可只展示等待现象，完整锁快照用于问答。

### 4.3 回滚轮、恢复与异常处理

课前及答辩可复现回滚轮：确认两会话空闲、事务计数均为0；执行reset.sql；A1 → B1等待 → A2_ROLLBACK → B1继续。最终P=15、Q=8；S=0、R=1。该轮展示A扣减和销售完成记录均被撤销，B补货仍提交。

若锁超时、取消查询或网络中断，先在A、B各运行 `IF @@TRANCOUNT > 0 ROLLBACK;`，确认都没有开放事务，再重置。不要在仍被阻塞的窗口执行reset，也不要把等待误判为死锁。若60秒内无法恢复，使用PPT日志备用，并说明现场故障。

演示结束：A、B各执行 `db/week-13/session-cleanup.sql`；确认都空闲后，在空闲窗口执行reset.sql以恢复样例，或执行cleanup.sql删除本次教学表。新建的专用空库可以保留；本指南不要求删除数据库。

## 5. 两项真实业务事务：解释与证据

销售路径：`usp_sale_quote`先报价，`usp_sale_create`进入既有销售事务，内部由`usp_sale_commit`统一写销售单、明细、库存、库存流水、资金及相关积分、幂等请求；预订取货还更新预订状态。`usp_adjust_stock`必须在调用方活动事务内执行，不独立提交。

收货路径：已审批且已付款的采购单，经`usp_operation_write`的`receive`分支入库；库存、入库流水、采购状态、received_by、received_at和请求结果同事务提交。付款是收货前置操作，不能说收货事务又支付一次货款。

| 核验项 | 具体结果 | 证据 |
| --- | --- | --- |
| 销售正常提交 / 同键重放 | 同键同内容返回原回执，只新增一单一次扣库 | week-10/README.md；week-12/README.md；order_transaction.sql |
| 销售失败回滚 | 资金写入注入失败返回52999；事务状态为0，业务快照一致 | week-10/README.md 的W10-O01—O04；regression-checks.txt |
| 多商品收货失败回滚 | 首项库存及流水写入后注入失败，库存、采购及相关流水快照一致 | week-12/README.md；sql-results/full-tests.log |
| 销售与收货并发 | 真实goods路径提交轮P=13、Q=12；销售回滚轮P=15、Q=13 | week-13/business-regression.log |
| 竞争库存 | 两单各买6件争用10件：一单成功、一单不足，最终4件 | week-13/business-regression.log |

表中的week-*路径均位于`db/results/`下。真实业务脚本 `db/order_transaction.sql` 与 `db/restock_transaction.sql` 有测试库名称保护，必须在按运行器构造的正确测试副本、有效测试身份和前置单据下执行，不应直接复制到上述仅有两张教学表的实验库。脚本最后的PASS输出须结合测试核对结果使用，不能只凭打印文本认定业务状态正确。

## 6. 口径与讲解注意点

- 第二阶段规范化：不要说“全部表都满足3NF”。第六周分析明确记录sale、reservation、point_movement、fund_flow等保留冗余或派生值的取舍；例如created_at决定expires_at但仍存到期时刻，并以CHECK维护。
- 统计口径：第10周过程/表值函数展示原价与成交实收，退款另计；第11周排名、累计、移动平均使用净口径。退货按原销售归集，晚于统计区间的退货也会冲减原销售。两套样例不直接横向对比。
- 补货函数只计算建议：在架12、已订4，可售8，目标10，所以建议2。目标8或7建议0；未知商品、空值或负目标函数返回NULL。它不自动建采购单，更不自动入库。
- 触发器监听stock_movement的INSERT；“单条修改”用例是先修改goods再插入流水。不要称其为UPDATE触发器。多行处理使用inserted集合，按商品取本批末行。
- 库存主保障是受限过程入口与事务。触发器无法拦截直接UPDATE goods，dbo/sysadmin仍可绕过入口。历史链式连续性由verify/regression对账，不由该触发器全面保证。
- 订单完成：销售状态为已付、部分退款、已全退，没有已完成状态。项目记录黄智亮与助教确认，无需新增订单完成触发器。展示的是完成规则在过程中的等价落实，不把它冒称为触发器。
- 递归采用临时教学树，不宣称经营系统已支持层级商品分类。根不存在和根为叶子都可能返回0个后代，用root_exists区分。
- RCSI影响READ COMMITTED的读取行为；开启时读已提交版本通常不等写锁，但写写冲突仍可能阻塞。REPEATABLE READ保护已读行，仍可能出现幻读。
- 死锁B被选中是本实验设了低优先级，不是数据库总会牺牲B。统一goods_id顺序消除了本例循环，仍可能因其他资源产生死锁。
- 138项是2026-12-02已有验收结果；没有本次重跑、跨电脑、人工SSMS复验的新证据，不作相应完成声明。

## 7. 常见问答（建议每题15—25秒）

| 问题 | 回答要点 |
| --- | --- |
| 为什么业务规则放在数据库过程？ | 让不同应用入口复用相同规则；受限角色无法直接DML；事务同时维护单据、库存与流水。应用仍负责交互和错误展示。 |
| 过程与函数如何分工？ | 函数返回标量或行集，便于查询组合；过程承载身份校验、写入和事务。fn_sales_by_goods是行集，fn_replenishment_quantity是单值。 |
| 为什么没有订单完成触发器？ | 当前模型无已完成状态，销售创建提交即完成；项目记录助教确认采用过程校验，避免增加重复状态。正反例、去重、回滚证据已保留。 |
| 多行触发器为什么只看末条after？ | 同商品两行10→11和11→12时，当前库存只应等于末条12；逐行拿after和当前库存比会误拒第一条。 |
| RANK与ROW_NUMBER有什么不同？ | RANK保留并列并跳号；ROW_NUMBER给每行唯一序号，用goods_id稳定显示顺序，不改变业务名次。 |
| 移动平均为什么先补零？ | ROWS数的是行。补成每天一行后，2 PRECEDING才代表前两个日历日；样例(1+3+0)/3=1.33。 |
| 一次失败为什么不会留下半笔入库？ | 库存、流水、状态和请求都在同一外层事务；中途注入失败，清理前检查快照与事务状态，证明整体撤销。 |
| 重复请求与并发库存争用有什么不同？ | 同键重放防止一笔请求写两次；不同键的独立订单仍需锁、库存复核等机制防超售。10件争用两笔6件只成功一笔。 |
| 阻塞与死锁如何区别？ | 阻塞是等待持锁事务释放；死锁是循环等待。DMV锁快照与1205共同解释本例，不能把普通等待叫死锁。 |
| 为什么不一直用REPEATABLE READ或更高隔离？ | 更强隔离增加锁保留和阻塞，应围绕业务不变量取舍；RCSI解决部分读取阻塞，不能替代写入库存校验。 |
| 递归怎么避免环或无限运行？ | ID路径检查已访问祖先；限制level并设置MAXRECURSION 100。当前为无环临时教学树，已测根、中间、叶和不存在编号。 |
| 参数化在哪里，如何确认越权拒绝？ | app/dao.py的_one及业务方法使用cursor.execute(sql, parameters)与?绑定；SQL Server再核对岗位和会话，真实受限连接测试验证拒绝。 |

## 8. 课程要求与证据索引

| 要求 | PPT位置 | 核心源码 | 原始结果 / 说明 |
| --- | --- | --- | --- |
| 第二阶段简述 | 2 | migration.sql；app/dao.py；ER/er-diagram-web-v1.0.drawio | docs/reports/report-web-v1.0.md；docs/design/design-normalization-v1.0.md |
| 销售统计、库存调整、补货量、销售表值汇总 | 3、13 | db/procedure.sql；db/function.sql | db/results/week-10/object-contracts.md；sql-cases.txt |
| 库存审计、完成规则、多行验证 | 4 | db/trigger.sql；db/sale-entry.sql；db/tests/week-11-trigger.sql | db/results/week-11/sql-results/50-week11-trigger-cases.log；docs/reports/report-week-11.md |
| 排名、累计、移动平均 | 5、14—16 | db/window_query.sql；db/function.sql | db/results/week-11/README.md；screenshots/；sql-results/47—49的log |
| 层级递归 | 6 | db/recursive_query.sql | db/results/week-12/sql-results/recursive-query.log |
| 销售 / 补货提交和回滚 | 7、8、17 | db/order_transaction.sql；db/restock_transaction.sql；db/operations-entry.sql | db/results/week-10/regression-checks.txt；week-12/README.md；week-13/business-regression.log |
| 写锁等待、隔离现象 | 8、9 | db/week-13/write-wait-*.sql；dirty-read-*.sql；repeatable-read-*.sql | db/results/week-13/dual-session-rcsi-off.log；dual-session-rcsi-on.log |
| 死锁与改进结果 | 10、17 | db/week-13/deadlock-*.sql | db/results/week-13/README.md；business-regression.log |
| 覆盖与验证边界 | 11、18 | scripts/project_runner.py；tests/ | db/results/week-13/summary.json；README.md |

## 9. 逐页讲稿与追问定位

以下讲稿与PPT备注保持一致。先按建议时长口述排练，现场不必照读完整对象名。附录仅在需要时跳转。

'''
for m in slides:
    guide+=f"### 第{m['n']}页 · {m['title']}\n\n"
    guide+=('答辩附录，不计入6分钟。' if m['appendix'] else f"建议{m['seconds']}秒。")+'\n\n'+m['notes']+'\n\n'
    guide+='证据：'+'；'.join('`'+p+'`' for p in m['sources'])+'。\n\n'
guide+='''## 10. 提交前最后核对

- 将文件名中的第X周替换为实际展示周；封面组员姓名按实际团队核对。
- 确认PPT主讲页1—12总计6分钟，45秒演示已计入；问答另留2分钟。
- 运行一次提交轮和一次回滚轮，确认清理后可恢复到P=10、Q=8、S=0、R=0。
- 原始日志与截图均已预先打开；切回PPT第17页作为故障备用。
- 对“订单完成过程替代触发器”“临时教学递归树”“历史验收未在本次重跑”保持一致表述。
- 全体组员知道自己负责的讲解、操作与问答范围；个人贡献只按实际工作陈述。
'''
(OUT/'第三阶段展示指南.md').write_text(guide,encoding='utf-8')

# Word companion, with native headings, tables and code paragraphs.
doc=Document(); sec=doc.sections[0];sec.top_margin=DI(.7);sec.bottom_margin=DI(.65);sec.left_margin=DI(.75);sec.right_margin=DI(.75)
normal=doc.styles['Normal'];normal.font.name='Microsoft YaHei';normal.font.size=DP(10)
normal._element.rPr.rFonts.set(qn('w:eastAsia'),'Microsoft YaHei')
normal.paragraph_format.space_after=DP(6)
for st in ['Title','Heading 1','Heading 2','Heading 3']:
    doc.styles[st].font.name='Microsoft YaHei';doc.styles[st]._element.rPr.rFonts.set(qn('w:eastAsia'),'Microsoft YaHei')
    doc.styles[st].font.color.rgb=DC.from_string(NAVY)
lines=guide.splitlines();i=0;code=False
while i<len(lines):
    line=lines[i]
    if line.startswith('```'): code=not code;i+=1;continue
    if line.startswith('|'):
        chunk=[]
        while i<len(lines) and lines[i].startswith('|'):
            cells=[c.strip().replace('`','') for c in lines[i].strip('|').split('|')]
            if not all(set(c)<=set('-: ') for c in cells):chunk.append(cells)
            i+=1
        t=doc.add_table(rows=1,cols=len(chunk[0]));t.style='Light Shading Accent 1'
        for j,c in enumerate(chunk[0]):t.rows[0].cells[j].text=c
        for rr in chunk[1:]:
            cc=t.add_row().cells
            for j,c in enumerate(rr):cc[j].text=c
        for row in t.rows:
            for cell in row.cells:
                for p in cell.paragraphs:
                    for r in p.runs:r.font.size=DP(8.5)
        continue
    if line.startswith('# '):doc.add_heading(line[2:],0)
    elif line.startswith('### '):doc.add_heading(line[4:],2)
    elif line.startswith('## '):doc.add_heading(line[3:],1)
    elif line.strip():
        p=doc.add_paragraph(line.replace('`',''))
        if code:
            p.paragraph_format.space_after=DP(1)
            for r in p.runs:r.font.name='Consolas';r.font.size=DP(8)
    i+=1
footer=sec.footer.paragraphs[0];footer.text='拾光书店 · 第三阶段展示指南  |  '
field=OxmlElement('w:fldSimple');field.set(qn('w:instr'),'PAGE');footer._p.append(field)
doc.save(OUT/'第三阶段展示指南.docx')
print('Generated PPTX, DOCX, Markdown and slide manifest in',OUT)
