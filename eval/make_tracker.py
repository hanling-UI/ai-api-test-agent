"""投递追踪表（按投递顺序 + 官网链接 + 链接校验状态）。"""
from pathlib import Path

from openpyxl import Workbook
from openpyxl.formatting.rule import FormulaRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

OUT = Path(r"D:\项目\投递追踪表-v2.xlsx")
FONT = "微软雅黑"
HEAD_FILL = PatternFill("solid", fgColor="1F4E79")
HEAD_FONT = Font(name=FONT, size=10, bold=True, color="FFFFFF")
BODY_FONT = Font(name=FONT, size=9.5)
THIN = Side(style="thin", color="BFBFBF")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
CENTER = Alignment(horizontal="center", vertical="center", wrap_text=True)
LEFT = Alignment(horizontal="left", vertical="center", wrap_text=True)

# 按推荐投递顺序：第 1 批保底 → 第 2 批主投 → 第 3 批冲刺
# (批次, 公司, 岗位关键词, 档位, 官网链接, 校验, 渠道, 简历版本)
PLAN = [
    ("第1批", "面壁智能", "Agent / 大模型应用 / 后端", "B", "https://www.modelbest.cn/", "⚠️官网→加入我们", "官网", "04-引擎"),
    ("第1批", "潞晨科技", "AI Infra / 后端 / 应用", "B", "https://www.luchentech.com/", "⚠️官网→加入我们", "官网", "04-引擎"),
    ("第1批", "硅基流动", "应用开发 / 平台后端", "B", "https://www.siliconflow.cn/", "⚠️官网→加入我们", "官网", "02-平台"),
    ("第1批", "出门问问", "Agent / 后端 / 应用", "B", "https://www.mobvoi.com/careers", "✅ 招聘页可达", "官网", "04-引擎"),
    ("第1批", "第四范式", "AI 应用 / 后端开发", "B", "https://www.4paradigm.com/", "⚠️官网→加入我们", "官网", "02-平台"),
    ("第1批", "中软国际", "Python 后端 / AI 应用", "C", "https://www.chinasofti.com/", "⚠️官网→加入我们", "BOSS为主", "03-社区"),

    ("第2批", "知乎", "AI 应用 / 后端开发实习", "A", "https://app.mokahr.com/apply/zhihu/78336", "✅ 招聘系统可达", "官网", "03-社区"),
    ("第2批", "货拉拉", "后端 / AI 应用实习", "A", "https://join.huolala.cn/intern/jobs", "✅ 实习岗位页可达", "官网", "03-社区"),
    ("第2批", "58同城", "后端开发 / AI 应用", "B", "https://hr.58.com/", "✅ 招聘页可达", "官网", "03-社区"),
    ("第2批", "搜狐", "AI 应用 / 后端", "B", "https://hr.sohu.com/", "✅ 招聘页可达", "官网", "02-平台"),
    ("第2批", "作业帮", "AI 应用 / 后端 / Agent", "A", "https://job.zuoyebang.com/", "✅ 招聘页可达", "官网", "03-社区"),
    ("第2批", "好未来", "RAG / AI 应用 / 后端", "A", "https://job.100tal.com/", "✅ 招聘页可达", "官网", "02-平台"),
    ("第2批", "用友", "AI 应用 / Python 后端", "B", "https://career.yonyou.com/", "✅ 招聘页可达", "官网", "03-社区"),
    ("第2批", "度小满", "AI 应用 / 后端实习", "B", "https://www.duxiaoman.com/", "⚠️官网→加入我们", "BOSS为主", "02-平台"),

    ("第3批", "小红书", "Agent 开发实习（安全方向优先）", "A", "https://job.xiaohongshu.com/campus", "✅ 校招页可达", "官网", "01-安全"),
    ("第3批", "快手", "AI 应用 / 大模型应用实习", "A", "https://zhaopin.kuaishou.cn/", "✅ 招聘页可达", "官网", "03-社区"),
    ("第3批", "百度", "大模型应用 / AI 应用实习", "A", "https://talent.baidu.com/jobs/list?recruitType=INTERN", "✅ 实习列表可达", "官网", "02-平台"),
]

wb = Workbook()
ws = wb.active
ws.title = "投递记录"

headers = ["序号", "批次", "公司", "岗位关键词（站内搜这些）", "档位",
           "官网链接", "链接校验", "渠道", "简历版本",
           "投递日期", "状态", "下次跟进", "薪资(元/天)", "备注 / 面试反馈"]
widths = [6, 8, 14, 32, 6, 46, 18, 10, 11, 12, 10, 12, 12, 30]

for i, (h, w) in enumerate(zip(headers, widths), 1):
    c = ws.cell(row=1, column=i, value=h)
    c.fill, c.font, c.alignment, c.border = HEAD_FILL, HEAD_FONT, CENTER, BORDER
    ws.column_dimensions[get_column_letter(i)].width = w
ws.row_dimensions[1].height = 30

FIRST, LAST = 2, 91
for r in range(FIRST, LAST + 1):
    idx = r - FIRST
    if idx < len(PLAN):
        batch, comp, kw, tier, url, chk, chan, ver = PLAN[idx]
        vals = [idx + 1, batch, comp, kw, tier, url, chk, chan, ver, None, "待投", None, None, None]
    else:
        vals = [idx + 1, None, None, None, None, None, None, None, None, None, None, None, None, None]

    for c_i, v in enumerate(vals, 1):
        c = ws.cell(row=r, column=c_i, value=v)
        c.font, c.border = BODY_FONT, BORDER
        c.alignment = LEFT if c_i in (3, 4, 6, 7, 14) else CENTER
    if idx < len(PLAN):
        cell = ws.cell(row=r, column=6)
        cell.hyperlink = PLAN[idx][4]
        cell.font = Font(name=FONT, size=9, color="0563C1", underline="single")
    ws.cell(row=r, column=10).number_format = "yyyy-mm-dd"
    ws.cell(row=r, column=12, value=f'=IF(J{r}="","",J{r}+7)').number_format = "yyyy-mm-dd"
    ws.row_dimensions[r].height = 24

# 下拉选项
def dv(col, options):
    d = DataValidation(type="list", formula1=f'"{",".join(options)}"', allow_blank=True, showDropDown=False)
    ws.add_data_validation(d)
    d.add(f"{col}{FIRST}:{col}{LAST}")

dv("B", ["第1批", "第2批", "第3批"])
dv("E", ["A", "B", "C"])
dv("H", ["官网", "实习僧", "BOSS", "牛客", "校内群", "内推", "其他"])
dv("I", ["01-安全", "02-平台", "03-社区", "04-引擎", "05-交互"])
dv("K", ["待投", "已投", "已读", "约面", "一面", "二面", "HR面", "Offer", "感谢信", "无回音"])

# 状态颜色
area = f"K{FIRST}:K{LAST}"
ws.conditional_formatting.add(area, FormulaRule(
    formula=[f'$K{FIRST}="Offer"'], fill=PatternFill("solid", fgColor="C6EFCE"),
    font=Font(color="006100", bold=True)))
ws.conditional_formatting.add(area, FormulaRule(
    formula=[f'OR($K{FIRST}="约面",$K{FIRST}="一面",$K{FIRST}="二面",$K{FIRST}="HR面")'],
    fill=PatternFill("solid", fgColor="FFEB9C")))
ws.conditional_formatting.add(area, FormulaRule(
    formula=[f'OR($K{FIRST}="感谢信",$K{FIRST}="无回音")'],
    fill=PatternFill("solid", fgColor="E7E6E6"), font=Font(color="808080")))

ws.freeze_panes = "D2"
ws.auto_filter.ref = f"A1:N{LAST}"

# ================= 数据看板 =================
dash = wb.create_sheet("数据看板")
dash.column_dimensions["A"].width = 22
dash.column_dimensions["B"].width = 12
dash.column_dimensions["C"].width = 50

t = dash.cell(row=1, column=1, value="投递数据看板（公式自动统计，别手改 B 列）")
t.font = Font(name=FONT, size=13, bold=True, color="1F4E79")
dash.merge_cells("A1:C1")

R = "'投递记录'!"
items = [
    ("总投递量", f"=COUNTA({R}C2:C{LAST})", "所有已排行的公司数"),
    ("第1批已投（保底）", f"=COUNTIFS({R}B2:B{LAST},\"第1批\",{R}K2:K{LAST},\"<>待投\")", "先投这批练手"),
    ("第2批已投（主投）", f"=COUNTIFS({R}B2:B{LAST},\"第2批\",{R}K2:K{LAST},\"<>待投\")", "主力池"),
    ("第3批已投（冲刺）", f"=COUNTIFS({R}B2:B{LAST},\"第3批\",{R}K2:K{LAST},\"<>待投\")", "最后投"),
    ("A 档已投", f"=COUNTIFS({R}E2:E{LAST},\"A\",{R}K2:K{LAST},\"<>待投\")", "最该投入的一档"),
    ("已投出（无回音中）", f"=COUNTIF({R}K2:K{LAST},\"已投\")", ""),
    ("拿到面试", f"=COUNTIF({R}K2:K{LAST},\"约面\")+COUNTIF({R}K2:K{LAST},\"一面\")+COUNTIF({R}K2:K{LAST},\"二面\")+COUNTIF({R}K2:K{LAST},\"HR面\")", "约面及以后都算"),
    ("Offer", f"=COUNTIF({R}K2:K{LAST},\"Offer\")", ""),
    ("感谢信 / 无回音", f"=COUNTIF({R}K2:K{LAST},\"感谢信\")+COUNTIF({R}K2:K{LAST},\"无回音\")", "被拒也是数据"),
    ("简历→面试转化率", "RATE1", "低于 10% 先改简历"),
    ("面试→Offer 转化率", "RATE2", "低于 20% 先练面试"),
]

row = 3
for name, formula, note in items:
    c1 = dash.cell(row=row, column=1, value=name)
    c1.font, c1.border, c1.alignment = Font(name=FONT, size=10, bold=True), BORDER, LEFT
    c2 = dash.cell(row=row, column=2, value=formula)
    c2.font, c2.border, c2.alignment = BODY_FONT, BORDER, CENTER
    c3 = dash.cell(row=row, column=3, value=note)
    c3.font, c3.border, c3.alignment = Font(name=FONT, size=9, color="595959"), BORDER, LEFT
    row += 1

# 行号：3总 4第1批 5第2批 6第3批 7A档 8已投 9面试 10Offer 11拒 12率1 13率2
dash["B12"] = "=IFERROR(B9/B8,0)"
dash["B13"] = "=IFERROR(B10/B9,0)"
for addr in ("B12", "B13"):
    dash[addr].number_format = "0.0%"
    dash[addr].font = BODY_FONT
    dash[addr].alignment = CENTER
    dash[addr].border = BORDER

row += 1
h = dash.cell(row=row, column=1, value="每周复盘三问")
h.font = Font(name=FONT, size=11, bold=True, color="C00000")
row += 1
for line in [
    "1. 这周投了几家？（少于 5 家是自己的问题，不是简历的问题）",
    "2. 已投出的回了几个？（低于 10%，先改「可实习时长」和第一条项目 bullet）",
    "3. 面试挂在哪一步？（项目答不细→背知识清单；算法→刷题；沟通→找同学模拟）",
]:
    c = dash.cell(row=row, column=1, value=line)
    c.font = Font(name=FONT, size=10)
    dash.merge_cells(start_row=row, start_column=1, end_row=row, end_column=3)
    row += 1

# ================= 使用说明 =================
info = wb.create_sheet("使用说明")
info.column_dimensions["A"].width = 16
info.column_dimensions["B"].width = 86
tt = info.cell(row=1, column=1, value="怎么用这张表")
tt.font = Font(name=FONT, size=13, bold=True, color="1F4E79")

blocks = [
    ("投递顺序", "第1批（保底 6 家）→ 第2批（主投 8 家）→ 第3批（冲刺 3 家）。不要把最想去的放第一批，第一次面试一定紧张，用保底批消耗掉。"),
    ("链接校验", "✅ = 我实测能打开；⚠️ = 只有官网首页能开，进去后找「加入我们 / 人才招聘 / 校园招聘」再搜岗位关键词。"),
    ("档位", "A：能独立做模块 + 有 mentor + 可待 4 个月以上；B：有真实系统但做边角；C：外包驻场/纯手工测试，慎投。"),
    ("岗位关键词", "D 列写了站内该搜什么词（如「AI 应用」「Agent」「后端开发」），别在招聘页乱翻。"),
    ("状态流转", "待投 → 已投 → 已读 → 约面 → 一面 → 二面 → HR面 → Offer；被拒记「感谢信」，7 天没动静记「无回音」。"),
    ("下次跟进", "自动 = 投递日期 + 7 天。到期没回音就记「无回音」，不要再等。"),
    ("简历版本", "01-安全 / 02-平台 / 03-社区 / 04-引擎 / 05-交互，投哪个记哪个，方便复盘哪版转化率最高。"),
    ("投递纪律", "同一家公司一年最多投 2 次、间隔 ≥3 个月；同一家公司同时最多 2 个岗位，且不要同一天投。"),
    ("为什么先投小公司", "小公司面试节奏快、反馈真实，能低成本试出项目讲解的漏洞；手感上来再投大厂，避免在目标公司留差评。"),
]
row = 3
for k, v in blocks:
    c1 = info.cell(row=row, column=1, value=k)
    c1.font = Font(name=FONT, size=10, bold=True)
    c1.alignment = Alignment(vertical="top")
    c1.border = BORDER
    c2 = info.cell(row=row, column=2, value=v)
    c2.font = Font(name=FONT, size=9.5)
    c2.alignment = Alignment(wrap_text=True, vertical="top")
    c2.border = BORDER
    info.row_dimensions[row].height = 34
    row += 1

wb.save(OUT)
print("已生成:", OUT)
