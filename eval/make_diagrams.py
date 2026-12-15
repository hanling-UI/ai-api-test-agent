"""用 Pillow 画三张流程图/架构图（draw.io 风格），供 README 使用。"""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

SCALE = 2
FONT_PATH = r"C:\Windows\Fonts\msyh.ttc"
FONT_BOLD = r"C:\Windows\Fonts\msyhbd.ttc"

LINE = (60, 60, 60)
FILL = (238, 242, 255)      # 浅紫
FILL2 = (240, 249, 255)     # 浅蓝
FILL3 = (254, 243, 199)     # 浅橙（判断）
WHITE = (255, 255, 255)
TEXT = (25, 25, 25)


def font(size, bold=False):
    return ImageFont.truetype(FONT_BOLD if bold else FONT_PATH, size * SCALE)


import re as _re


def _tokens(text):
    """把文本切成"不可再分的词"：连续英文/数字/符号算一个词，中文按字。"""
    out, buf = [], ""
    for ch in text:
        if ch == "\n":
            if buf:
                out.append(buf); buf = ""
            out.append("\n")
            continue
        if _re.match(r"[0-9A-Za-z_\-/\.\+→←↔]", ch):
            buf += ch
        else:
            if buf:
                out.append(buf); buf = ""
            out.append(ch)
    if buf:
        out.append(buf)
    return out


def wrap(draw, text, f, max_w):
    lines, cur = [], ""
    for tok in _tokens(text):
        if tok == "\n":
            lines.append(cur); cur = ""
            continue
        if draw.textlength(cur + tok, font=f) <= max_w:
            cur += tok
        else:
            if cur:
                lines.append(cur)
            cur = tok
    if cur:
        lines.append(cur)
    return lines


def draw_text_center(draw, box, text, f, color=TEXT, line_gap=6):
    x0, y0, x1, y1 = [v * SCALE for v in box]
    max_w = (x1 - x0) - 24 * SCALE
    lines = wrap(draw, text, f, max_w)
    heights = [f.size * 1.15 for _ in lines]
    total = sum(heights) + line_gap * SCALE * (len(lines) - 1)
    y = (y0 + y1) / 2 - total / 2
    for line, h in zip(lines, heights):
        w = draw.textlength(line, font=f)
        draw.text(((x0 + x1) / 2 - w / 2, y), line, font=f, fill=color)
        y += h + line_gap * SCALE


def rrect(draw, box, radius=12, fill=FILL, outline=LINE, width=2):
    x0, y0, x1, y1 = [v * SCALE for v in box]
    draw.rounded_rectangle([x0, y0, x1, y1], radius=radius * SCALE,
                           fill=fill, outline=outline, width=width * SCALE)


def diamond(draw, box, fill=FILL3):
    x0, y0, x1, y1 = [v * SCALE for v in box]
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    pts = [(cx, y0), (x1, cy), (cx, y1), (x0, cy)]
    draw.polygon(pts, fill=fill, outline=LINE, width=2 * SCALE)


def stadium(draw, box, fill=(226, 232, 240)):
    x0, y0, x1, y1 = [v * SCALE for v in box]
    draw.rounded_rectangle([x0, y0, x1, y1], radius=(y1 - y0) / 2,
                           fill=fill, outline=LINE, width=2 * SCALE)


def arrow(draw, pts, width=2, color=LINE):
    p = [(x * SCALE, y * SCALE) for x, y in pts]
    draw.line(p, fill=color, width=width * SCALE, joint="curve")
    # 箭头
    (x1, y1), (x2, y2) = p[-2], p[-1]
    dx, dy = x2 - x1, y2 - y1
    import math
    ang = math.atan2(dy, dx)
    size = 9 * SCALE
    a1 = ang + math.radians(150)
    a2 = ang - math.radians(150)
    draw.polygon([
        (x2, y2),
        (x2 + size * math.cos(a1), y2 + size * math.sin(a1)),
        (x2 + size * math.cos(a2), y2 + size * math.sin(a2)),
    ], fill=color)


def label(draw, pos, text, size=13):
    f = font(size)
    draw.text((pos[0] * SCALE, pos[1] * SCALE), text, font=f, fill=(80, 80, 80))


def save(img, path):
    img = img.resize((img.width // SCALE, img.height // SCALE), Image.LANCZOS)
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path)
    print("已生成:", path, img.size)


# ============ 图 1：项目二 核心流程 ============
def draw_flow():
    W, H = 1000, 1120
    img = Image.new("RGB", (W * SCALE, H * SCALE), WHITE)
    d = ImageDraw.Draw(img)
    f = font(15)
    fs = font(16, True)

    CX = 380
    box_w = 360

    def box(cy, text, h=64, fill=FILL, fnt=f):
        b = [CX - box_w // 2, cy - h // 2, CX + box_w // 2, cy + h // 2]
        rrect(d, b, fill=fill)
        draw_text_center(d, b, text, fnt)
        return b

    stadium(d, [CX - 130, 30, CX + 130, 82])
    draw_text_center(d, [CX - 130, 30, CX + 130, 82], "接入接口服务", fs)

    y = 150
    box(y, "解析接口定义\n（OpenAPI / Postman / cURL）", 72)
    arrow(d, [(CX, 82), (CX, y - 36)])

    y2 = 260
    box(y2, "生成用例\n6 维度 + Schema 校验 + 指纹去重", 76)
    arrow(d, [(CX, y + 36), (CX, y2 - 38)])

    y3 = 375
    box(y3, "并发执行\nasyncio + 超时 + 失败重试", 76)
    arrow(d, [(CX, y2 + 38), (CX, y3 - 38)])

    y4 = 485
    box(y4, "断言\n状态码 / 关键字段 / 耗时", 70)
    arrow(d, [(CX, y3 + 38), (CX, y4 - 35)])

    y5 = 585
    diamond(d, [CX - 90, y5 - 45, CX + 90, y5 + 45])
    draw_text_center(d, [CX - 90, y5 - 45, CX + 90, y5 + 45], "有失败？", f)
    arrow(d, [(CX, y4 + 35), (CX, y5 - 45)])

    # 否 → 右侧 出报告
    rrect(d, [700, y5 - 32, 940, y5 + 32], fill=FILL2)
    draw_text_center(d, [700, y5 - 32, 940, y5 + 32], "生成测试报告", f)
    arrow(d, [(CX + 90, y5), (700, y5)])
    label(d, (CX + 100, y5 - 26), "否")

    # 是 → 向下 归因
    y6 = 720
    box(y6, "失败归因\n规则优先：5xx→缺陷 / 401↔200→鉴权绕过 / 4xx→用例问题\n模型只解释原因", 100)
    arrow(d, [(CX, y5 + 45), (CX, y6 - 50)])
    label(d, (CX + 10, y5 + 52), "是")

    y7 = 845
    box(y7, "生成缺陷草稿", 60)
    arrow(d, [(CX, y6 + 50), (CX, y7 - 30)])

    y8 = 950
    diamond(d, [CX - 110, y8 - 50, CX + 110, y8 + 50])
    draw_text_center(d, [CX - 110, y8 - 50, CX + 110, y8 + 50], "人工确认？", f)
    arrow(d, [(CX, y7 + 30), (CX, y8 - 50)])

    # 是 → 提交
    stadium(d, [CX - 150, 1040, CX + 150, 1090])
    draw_text_center(d, [CX - 150, 1040, CX + 150, 1090], "提交缺陷 + 审计留痕", font(14, True))
    arrow(d, [(CX, y8 + 50), (CX, 1040)])
    label(d, (CX + 10, y8 + 58), "是")

    # 否 → 忽略
    rrect(d, [700, y8 - 32, 940, y8 + 32], fill=(243, 244, 246))
    draw_text_center(d, [700, y8 - 32, 940, y8 + 32], "忽略 / 改写", f)
    arrow(d, [(CX + 110, y8), (700, y8)])
    label(d, (CX + 120, y8 - 26), "否")

    save(img, Path(r"D:\项目\api-test-agent\docs\images\flow.png"))


# ============ 图 2：项目二 架构 ============
def draw_arch():
    W, H = 1240, 720
    img = Image.new("RGB", (W * SCALE, H * SCALE), WHITE)
    d = ImageDraw.Draw(img)
    f = font(14)
    fb = font(15, True)

    # 前端
    rrect(d, [430, 24, 810, 88], fill=FILL2)
    draw_text_center(d, [430, 24, 810, 88], "浏览器（原生 HTML/CSS/JS，无构建）\nfetch + SSE 实时进度", f)

    # 网关
    rrect(d, [380, 128, 860, 196], fill=FILL)
    draw_text_center(d, [380, 128, 860, 196], "FastAPI 接口层\nJWT 鉴权 · 项目级 RBAC（系统管理员 / admin / tester / viewer）", f)
    arrow(d, [(620, 88), (620, 128)])

    # 五个模块
    mods = [
        ("接入层", "OpenAPI 解析\nPostman 集合\ncURL 解析\n路径自动探测"),
        ("生成层", "6 维度用例\nJSON Schema 约束\n指纹去重"),
        ("执行层", "asyncio 并发\n超时 / 重试\n断言引擎"),
        ("归因层", "规则优先判定\n模型写解释\n误报控制"),
        ("编排层", "LangGraph 状态图\ninterrupt 人工确认\ncheckpointer"),
    ]
    x0, top, w, h, gap = 40, 250, 224, 150, 12
    # 总线：FastAPI 底部 → 水平线 → 各模块
    bus_y = 222
    d.line([(620 * SCALE, 196 * SCALE), (620 * SCALE, bus_y * SCALE)],
           fill=LINE, width=2 * SCALE)
    d.line([((x0 + w / 2) * SCALE, bus_y * SCALE),
            ((x0 + 4 * (w + gap) + w / 2) * SCALE, bus_y * SCALE)],
           fill=LINE, width=2 * SCALE)
    for i, (title, body) in enumerate(mods):
        x = x0 + i * (w + gap)
        rrect(d, [x, top, x + w, top + h], fill=WHITE, outline=LINE, width=2)
        rrect(d, [x, top, x + w, top + 34], radius=10, fill=FILL, outline=LINE, width=2)
        draw_text_center(d, [x, top, x + w, top + 34], title, fb)
        draw_text_center(d, [x, top + 34, x + w, top + h], body, f)
        d.line([((x + w / 2) * SCALE, bus_y * SCALE), ((x + w / 2) * SCALE, top * SCALE)],
               fill=LINE, width=2 * SCALE)

    # 存储 + 模型
    rrect(d, [120, 470, 560, 552], fill=FILL2)
    draw_text_center(d, [120, 470, 560, 552], "PostgreSQL（Neon）\n用户 / 项目 / 接口 / 用例 / 跑批 / 结果 / 缺陷 / 审计", f)

    rrect(d, [610, 470, 1080, 552], fill=FILL2)
    draw_text_center(d, [610, 470, 1080, 552], "大模型（OpenAI 兼容）\nqwen-flash 生成用例 · qwen-plus 写归因解释", f)

    for i in (1, 3):
        x = x0 + i * (w + gap) + w / 2
        arrow(d, [(x, top + h), (x, 470)])

    # 图例
    label(d, (40, 610), "说明：五个模块由 FastAPI 统一暴露，执行层与编排层解耦——并发归 asyncio，决策归状态图。", 13)

    save(img, Path(r"D:\项目\api-test-agent\docs\images\architecture.png"))


# ============ 图 3：项目一 检索链路 ============
def draw_rag():
    W, H = 1180, 700
    img = Image.new("RGB", (W * SCALE, H * SCALE), WHITE)
    d = ImageDraw.Draw(img)
    f = font(14)
    fb = font(15, True)

    # Query
    stadium(d, [60, 250, 250, 310])
    draw_text_center(d, [60, 250, 250, 310], "用户查询", fb)

    # 两路
    rrect(d, [330, 120, 620, 210], fill=FILL)
    draw_text_center(d, [330, 120, 620, 210], "BM25 关键词检索\n（jieba 分词 · rank_bm25 内存索引）\n擅长编号、专有名词", f)

    rrect(d, [330, 350, 620, 440], fill=FILL)
    draw_text_center(d, [330, 350, 620, 440], "向量检索\n（text-embedding-v4 · 1024 维 · 余弦，内存计算）\n擅长语义改写、同义表达", f)

    arrow(d, [(250, 280), (290, 280), (290, 165), (330, 165)])
    arrow(d, [(250, 280), (290, 280), (290, 395), (330, 395)])

    # RRF
    rrect(d, [690, 230, 900, 330], fill=FILL2)
    draw_text_center(d, [690, 230, 900, 330], "RRF 融合\nscore = Σ 1/(k + rank)\nk = 60，只看排名", f)
    arrow(d, [(620, 165), (660, 165), (660, 265), (690, 265)])
    arrow(d, [(620, 395), (660, 395), (660, 295), (690, 295)])

    # Rerank
    rrect(d, [960, 230, 1140, 330], fill=FILL3)
    draw_text_center(d, [960, 230, 1140, 330], "精排（qwen3-rerank）\nTop-50 → Top-3\n+260ms", f)
    arrow(d, [(900, 280), (960, 280)])

    # 下游
    rrect(d, [690, 430, 900, 510], fill=WHITE)
    draw_text_center(d, [690, 430, 900, 510], "截断到 2000 字符预算\n（保证对比公平）", f)
    arrow(d, [(1050, 330), (1050, 400), (800, 400), (800, 430)])

    rrect(d, [330, 560, 900, 640], fill=FILL2)
    draw_text_center(d, [330, 560, 900, 640], "拼接 Prompt → LLM 生成研究报告\n（带引用，可导出 Word / Markdown）", f)
    arrow(d, [(795, 510), (795, 560)])

    # 评测（用虚线表示"对这条链路做离线评测"）
    rrect(d, [60, 470, 600, 550], fill=(240, 253, 244))
    draw_text_center(d, [60, 470, 600, 550], "离线评测（固定语料回放）\n语义覆盖 0.712→0.764，上下文压缩 93%\n5 查询 × 3 要点，小样本仅作趋势", f)

    # 虚线：截断框左侧 → 评测框右侧
    dash = 10
    x = 690
    while x > 600:
        d.line([(x * SCALE, 505 * SCALE), ((x - 6) * SCALE, 505 * SCALE)],
               fill=(120, 120, 120), width=2 * SCALE)
        x -= dash
    arrow(d, [(612, 505), (600, 505)], color=(120, 120, 120))

    save(img, Path(r"D:\项目\gpt-researcher-hybrid-retrieval\docs\images\retrieval-pipeline.png"))


draw_flow()
draw_arch()
draw_rag()
