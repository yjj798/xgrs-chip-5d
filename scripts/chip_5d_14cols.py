# -*- coding: utf-8 -*-
"""
表头可排序的筹码矩阵：每股一行，近5日+当天共6个交易日，每页50只。
保留：价格/距5日线/集中度/存量获利/近2-5日流入占比/概念；其余字段已移除。
"""
import csv
import html
import json
import math
import os
import re
import sqlite3
from collections import defaultdict
from pathlib import Path

BASE = Path(os.environ.get("XGRS_BASE", str(Path(__file__).resolve().parents[1])))
CHIP_JSON = Path(os.environ.get("CHIP_JSON", str(BASE / "reports" / "chip_6d_data.json")))
POOL_CSV = Path(os.environ.get("POOL_CSV", str(BASE / "data" / "股票池.csv")))
DB = Path(os.environ.get("POOL_DB", str(BASE / "data" / "pool_quant.db")))
DATA_ROOT = Path(os.environ.get("DATA_ROOT", str(BASE / "data")))
OUT = Path(os.environ.get("OUT_HTML", str(BASE / "reports" / "五日筹码_表头排序_6日_50只一页.html")))
PAGE_SIZE = 50
WARN_CAP = 20.0
# ===== 概念归并词表（2026-12-01）=====
# 规则从上到下按优先级匹配，标签命中任一关键词即归入该桶；新词只需补关键词，不用改统计代码。
# 依据：data/ 下 21 个交易日 2765 条涨停记录、10417 次标签、2184 个唯一标签（1131 个只出现 1 次）。
THEME_RULES = (
    ("华为链", ("华为", "鸿蒙", "昇腾", "鲲鹏")),
    ("机器人", ("机器人", "减速器", "灵巧手", "机器视觉", "人形", "具身智能", "物理AI",
               "电子皮肤", "关节模组", "传感器", "柔性传感")),
    ("半导体", ("芯片", "半导体", "封装", "封测", "光刻", "集成电路", "晶圆", "存储", "IGBT",
               "SiC", "电子化学品", "HDI", "磷化铟", "陶瓷纤维", "中芯国际")),
    ("光模块CPO", ("CPO", "共封装光学", "光模块", "光通信")),
    ("算力服务器", ("算力", "AIDC", "东数西算", "液冷", "服务器", "数据中心", "超算", "PCB",
                   "智算", "连接器")),
    ("智驾", ("无人驾驶", "自动驾驶", "智能驾驶", "车路协同", "毫米波雷达", "车联网", "激光雷达")),
    ("新能源车", ("新能源汽车", "比亚迪", "特斯拉", "宁德时代", "智能座舱", "汽车零部件",
                 "汽车电子", "整车", "充电桩", "快充", "换电", "轻量化")),
    ("储能电池", ("储能", "电池", "锂", "氢能", "燃料电池")),
    ("电力设备", ("光伏", "绿电", "绿色电力", "风电", "电网", "虚拟电厂", "核电", "电力",
                 "特高压", "输电")),
    ("商业航天", ("商业航天", "航天", "卫星")),
    ("低空经济", ("低空", "无人机", "eVTOL", "飞行汽车")),
    ("消费电子", ("消费电子", "智能穿戴", "AI眼镜", "耳机", "苹果概念", "小米概念", "面板",
                 "OLED", "MiniLED", "折叠屏", "果链", "AI PC", "虚拟现实", "LED", "玻璃基板")),
    ("数字基建信创", ("数字经济", "数据要素", "数据资产", "工业互联网", "物联网", "云计算",
                     "信创", "网络安全", "数据安全", "区块链", "元宇宙", "数字孪生",
                     "智慧城市", "智慧政务", "国资云")),
    ("通信", ("5G", "6G", "通信", "基站", "光纤")),
    ("军工", ("军工", "军民融合", "国防", "航空发动机", "航母", "船舶", "海工")),
    ("高端制造", ("高端装备", "工业母机", "机床", "机械", "工程机械", "仪器", "自动化", "装备")),
    ("建筑建材", ("建筑", "建材", "水泥", "装修", "工程", "交运", "港口", "航运", "物流", "高速")),
    ("医药", ("创新药", "医药", "医疗器械", "脑机接口", "疫苗", "CXO", "CRO", "中药", "减肥药", "流感",
             "医疗服务", "中成药", "体外诊断")),
    ("消费", ("零售", "跨境电商", "家电", "智能家居", "养老", "食品", "白酒", "旅游", "免税",
             "纺织", "服装", "养殖", "水产", "生猪", "饲料", "农业", "种业", "预制菜", "海参",
             "大健康", "大消费", "老窖")),
    ("金融", ("券商", "互联网金融", "金融科技", "银行", "保险", "支付")),
    ("资源周期", ("有色", "稀土", "煤炭", "钢铁", "化工", "天然气", "石油", "黄金", "铜", "铝",
                 "磷矿", "锂矿", "甲醇", "化学", "化肥", "农药", "材料", "民爆")),
    ("传媒游戏", ("游戏", "传媒", "影视", "短剧", "漫剧", "出版", "IP运营", "AI玩具", "营销",
                 "影游", "谷子")),
    ("AI应用", ("人工智能", "AI应用", "大模型", "DeepSeek", "AIGC", "ChatGPT", "生成式", "端侧AI",
                "AI手机", "多模态", "智能体", "AI语料", "AI视频")),
)

# 属性标签：说的是"这只票是什么"，不是"资金在炒什么"，一律不进风口统计
ATTRIBUTE_KEYWORDS = (
    "专精特新", "融资融券", "次新", "新股", "摘帽", "股权转让", "并购重组", "重组",
    "国企改革", "央企", "国资", "混改", "一带一路", "西部大开发", "粤港澳", "海峡两岸",
    "京津冀", "长三角", "自贸区", "乡村振兴", "共同富裕", "新型城镇化", "创投", "高送转",
    "人民币贬值", "参股", "破净", "低价股", "壳资源", "举牌", "标普", "富时", "MSCI",
    "中字头", "地方国资", "国企", "字辈", "谐音", "东方系", "超跌",
)

# 事件标签：业绩/资本运作，单列，不参与风口排名
EVENT_KEYWORDS = (
    "三季报", "中报", "年报", "一季报", "业绩", "预增", "预盈", "扭亏", "减亏", "高增",
    "增亏", "回购", "定增", "增持", "减持", "中标", "涨价", "分红", "股权激励",
    "协议转让", "在手订单", "要约收购", "控制权变更", "挂牌", "签署", "合同",
    "换届", "风险警示", "撤销", "复牌", "实控人", "变更",
)

_THEME_RANK = {name: i for i, (name, _) in enumerate(THEME_RULES)}


def _kw_hit(text: str, kw: str) -> bool:
    """中文按子串匹配；纯 ASCII 关键词忽略大小写；ST 只在开头算。"""
    if kw == "ST":
        return text.upper().startswith("ST")
    if all(ord(c) < 128 for c in kw):
        return kw.upper() in text.upper()
    return kw in text


def classify_label(raw):
    """单条标签 -> (桶名, 类型)；类型 theme / attr / event / None。"""
    t = str(raw or "").strip()
    if not t:
        return (None, None)
    for name, kws in THEME_RULES:
        for kw in kws:
            if _kw_hit(t, kw):
                return (name, "theme")
    for kw in ATTRIBUTE_KEYWORDS:
        if _kw_hit(t, kw):
            return (None, "attr")
    for kw in EVENT_KEYWORDS:
        if _kw_hit(t, kw):
            return (None, "event")
    return (None, None)


def primary_bucket(tags):
    """多标签取"优先级最高"的主题桶，保证一只票只进一个桶、不重复计数。"""
    best, best_rank = "", len(THEME_RULES) + 1
    for t in tags or []:
        name, kind = classify_label(t)
        if kind == "theme":
            rank = _THEME_RANK[name]
            if rank < best_rank:
                best, best_rank = name, rank
    return best


def board_level(raw):
    """几天几板 -> 板数（首板=1）。"""
    s = str(raw or "")
    m = re.search(r"(\d+)\s*板", s)
    if m:
        return int(m.group(1))
    if "首板" in s:
        return 1
    nums = re.findall(r"\d+", s)
    return int(nums[-1]) if nums else 0


def primary_concept(raw: object) -> str:
    parts = [p.strip() for p in re.split(r"[·,，]", str(raw or "")) if p.strip()]
    starred = [p.lstrip("★ ").strip() for p in parts if p.startswith("★")]
    if starred:
        return starred[0]
    return parts[0] if parts else "其他"


def bucket_from_concept(raw):
    """把「概念」列整串（可能多段）归并到主题桶；取优先级最高的那段。

    「华为链」是供应链伞形标签（池里 97 只挂"华为概念"，但多数同时挂在更具体的行业标签上），
    所以在弱证据场景先跳过它，只有确实没别的主题时才落华为链。
    """
    parts = [p.strip().lstrip("★ ").strip() for p in re.split(r"[·,，]", str(raw or "")) if p.strip()]
    for defer in (("华为链", "机器人"), ("华为链",), ()):
        best, best_rank = "", len(THEME_RULES) + 1
        for p in parts:
            name, kind = classify_label(p)
            if kind == "theme" and name not in defer:
                rank = _THEME_RANK[name]
                if rank < best_rank:
                    best, best_rank = name, rank
        if best:
            return best
    return ""


def fmt_pct(x, nd=1):
    return "—" if x is None else f"{x:.{nd}f}%"


SORT_JS = (
    '<script>(function(){var g=document.getElementById("conceptGrid");if(!g)return;'
    'var head=g.parentElement.querySelector(".concept-head");if(!head)return;'
    'var btns=head.querySelectorAll(".csort");'
    'function resort(k){var rows=[].slice.call(g.querySelectorAll(".crow"));'
    'rows.sort(function(a,b){var af=a.hasAttribute("data-fixed"),bf=b.hasAttribute("data-fixed");'
    'if(af!==bf)return af?1:-1;'
    'var av=Number(a.getAttribute("data-"+k))||0,bv=Number(b.getAttribute("data-"+k))||0;'
    'if(bv!==av)return bv-av;'
    'return (Number(b.getAttribute("data-tot"))||0)-(Number(a.getAttribute("data-tot"))||0);});'
    'rows.forEach(function(r){g.appendChild(r);});}'
    'btns.forEach(function(b){b.addEventListener("click",function(e){e.preventDefault();e.stopPropagation();'
    'btns.forEach(function(x){x.classList.toggle("on",x===b);});resort(b.getAttribute("data-sort"));});});'
    '})();</script>'
)


def _bar_html(dates, counts, max_n):
    bars = []
    for i, (d, n) in enumerate(zip(dates, counts)):
        prev = counts[i - 1] if i > 0 else None
        cls = "flat" if prev is None or n == prev else ("up" if n > prev else "down")
        if i == len(dates) - 1:
            cls += " now"
        h = max(1, round(26 * math.log1p(n) / math.log1p(max_n)))
        chg = "" if prev is None else f"，较前一日{n - prev:+d}"
        bars.append(
            f'<span class="cb {cls}" title="{d} 涨停 {n} 只{chg}">'
            f'<em>{n}</em><i style="height:{h}px"></i><u>{d[8:]}</u></span>'
        )
    return "".join(bars)


def scan_limitup(dates, pool_raw):
    """扫窗口内涨停原始文件，产出：桶→日期→股票集合、每桶最高板、计数、股票→最近一次所属桶。

    股票→桶 这张表是「顶部面板」和「表格概念列」共用的唯一词表，保证点哪个板块就能筛出哪些票。
    """
    daily = defaultdict(lambda: defaultdict(set))
    maxboard = defaultdict(int)
    stats = defaultdict(int)
    code_bucket = {}

    for d in dates:
        path = DATA_ROOT / d / f"01_stocks_raw_{d}.json"
        if not path.exists():
            continue
        data = json.loads(path.read_text(encoding="utf-8"))
        seen = set()
        for x in data.get("stocks", []):
            if not x.get("is_limit_up"):
                continue
            code = str(x.get("code") or "")
            if code in seen:
                continue
            seen.add(code)
            stats["rows"] += 1
            tags = [str(t).strip() for t in (x.get("all_tags") or []) if str(t).strip()]
            kinds = {classify_label(t)[1] for t in tags} if tags else set()
            bucket = primary_bucket(tags)
            if not bucket:
                bucket = bucket_from_concept(pool_raw.get(code))
            if bucket:
                stats["tagged"] += 1
                code_bucket[code] = bucket
            elif "attr" in kinds:
                stats["attr"] += 1
                continue
            elif "event" in kinds:
                stats["event"] += 1
                continue
            else:
                stats["other"] += 1
                bucket = "其他"
            daily[bucket][d].add(code)
            lv = board_level(x.get("high_days_raw"))
            if lv > maxboard[bucket]:
                maxboard[bucket] = lv

    return daily, maxboard, stats, code_bucket


COOL_TINT = "hsl(208,38%,68%)"


def bucket_palette(totals):
    """按近6日合计给每个板块定一个颜色：家数越多越暖（冷蓝 → 琥珀 → 红），同一名字两处同色。"""
    vals = [v for v in totals.values() if v]
    if not vals:
        return {}
    lo, hi = min(vals), max(vals)
    span = math.log1p(hi) - math.log1p(lo)
    out = {}
    for name, tot in totals.items():
        t = 0.0 if span <= 0 else (math.log1p(max(tot, 0)) - math.log1p(lo)) / span
        hue = 208 - 208 * t          # 208 冷蓝 → 0 红
        sat = 38 + 34 * t
        lig = 68 - 9 * t
        out[name] = f"hsl({hue:.0f},{sat:.0f}%,{lig:.0f}%)"
    return out


def build_concept_chart(dates, scanned, palette=None, top_n=6):
    """近6日涨停股按归并主题统计：一只票只进一个桶；柱高全局对数归一；默认按动量排序。"""
    daily, maxboard, stats, _ = scanned
    palette = palette or {}
    n = len(dates)
    counts = {k: [len(v.get(d, ())) for d in dates] for k, v in daily.items()}

    def momentum(c):
        return sum(c[-3:]) - sum(c[:3]) if n >= 6 else sum(c[n // 2:]) - sum(c[:n // 2])

    themes = [(k, c) for k, c in counts.items() if k != "其他"]
    themes.sort(key=lambda kv: (0 if sum(kv[1][-3:]) >= 3 else 1,
                                -momentum(kv[1]), -kv[1][-1], -sum(kv[1]), kv[0]))
    max_n = max((max(c) for _, c in themes), default=1) or 1

    rows = []
    for name, c in themes[:top_n]:
        mom = momentum(c)
        d = c[-1] - (c[-2] if len(c) > 1 else 0)
        cls = "up" if d > 0 else ("down" if d < 0 else "flat")
        arrow = "—" if d == 0 else ("▲" if d > 0 else "▼") + str(abs(d))
        safe = html.escape(name, quote=True)
        tint = palette.get(name, "")
        rows.append(
            f'<div class="crow" data-mom="{mom}" data-tot="{sum(c)}">'
            f'<span class="cl concept-link" data-concept="{safe}" style="color:{tint}" title="点击只看该板块：{safe}">'
            f'{safe}</span>'
            f'<span class="cdelta {cls}" title="较前一交易日 {d:+d} 家">{arrow}</span>'
            f'<span class="cbs">{_bar_html(dates, c, max_n)}</span>'
            f'<b class="cmax" title="6日内最高连板">{maxboard[name] or 1}板</b>'
            f'<b class="ctotal" title="6日合计">{sum(c)}</b></div>'
        )

    hot = [n for n, c in themes[:top_n] if momentum(c) >= 2][:2]
    cold = [n for n, c in themes[:top_n] if momentum(c) <= -2][-2:]
    wind = ('<div class="cwind">今日风向：'
            f'<span class="cwup">↑ {("、".join(hot) or "无")}</span>'
            f'<span class="cwdn">↓ {("、".join(cold) or "无")}</span>'
            '（按近3日动量）</div>')

    cov = stats["tagged"] / stats["rows"] * 100 if stats["rows"] else 0
    foot = (f'属性剔除 {stats["attr"]} 只 · 事件剔除 {stats["event"]} 只 · '
            f'未归类 {stats["other"]} 只')
    return (
        '<details class="concept-panel">'
        '<summary class="concept-head" title="点击展开 / 收起">'
        '<span class="ctitle">概念风口 · 前6板块</span>'
        f'<span class="ccount">归因 {stats["tagged"]}/{stats["rows"]}（{cov:.1f}%）· {len(themes)} 个桶</span>'
        '<span class="csort on" data-sort="mom">动量</span>'
        '<span class="csort" data-sort="tot">总量</span>'
        '<span class="chev">▸</span></summary>'
        + wind +
        '<div class="concept-grid" id="conceptGrid">' + "".join(rows) + '</div>'
        f'<div class="cfoot">{foot}。▲▼ = 较前一交易日的家数变化；柱高按全局对数归一（1—3 家也看得见）；'
        '风向按近3日 vs 前3日动量（±2 家）；板块名颜色 = 近6日家数热度（冷蓝→琥珀→红，越暖越强）。</div>'
        + SORT_JS +
        '</details>'
    )


def profit_ratio(dist, bins, close):
    total = sum(dist)
    if total <= 0 or close is None:
        return None
    got = sum(w for p, w in zip(bins, dist) if p <= close)
    return max(0.0, min(100.0, got / total * 100.0))


def stability_coef(dist, bins):
    if not dist:
        return None
    sm = []
    for i in range(len(dist)):
        seg = dist[max(0, i - 1):i + 2]
        sm.append(sum(seg) / len(seg))
    peaks = []
    for i in range(1, len(sm) - 1):
        if sm[i] >= sm[i - 1] and sm[i] >= sm[i + 1] and sm[i] > 0:
            peaks.append((sm[i], i))
    if not peaks:
        return None
    peaks.sort(reverse=True)
    p1 = peaks[0]
    p2 = None
    for p in peaks[1:]:
        if abs(p[1] - p1[1]) >= 5:
            p2 = p
            break
    if p2 is None or p2[0] <= 0:
        return 9.99
    return min(9.99, p1[0] / p2[0])


def pct_position(closes):
    if not closes:
        return None
    vals = closes[-60:]
    lo, hi = min(vals), max(vals)
    if hi <= lo:
        return 50.0
    return max(0.0, min(100.0, (vals[-1] - lo) / (hi - lo) * 100.0))


def triangle_weights(low, high, avg, centers):
    if high <= low:
        idx = min(range(len(centers)), key=lambda i: abs(centers[i] - low))
        w = [0.0] * len(centers)
        w[idx] = 1.0
        return w
    avg = min(max(avg, low), high)
    raw = []
    for p in centers:
        if p < low or p > high:
            raw.append(0.0)
        elif p <= avg:
            raw.append(max(0.0, (p - low) / max(avg - low, 1e-9)))
        else:
            raw.append(max(0.0, (high - p) / max(high - avg, 1e-9)))
    total = sum(raw)
    if total <= 0:
        idx = min(range(len(centers)), key=lambda i: abs(centers[i] - avg))
        w = [0.0] * len(centers)
        w[idx] = 1.0
        return w
    return [x / total for x in raw]


def streak_up(rows):
    """最近连续收涨天数，最多5日（6个交易日只有5次比较）。"""
    n = 0
    for i in range(len(rows) - 1, 0, -1):
        a, b = rows[i].get("close"), rows[i - 1].get("close")
        if a is not None and b is not None and a > b:
            n += 1
        else:
            break
    return n


def streak_flow(rows):
    """最近连续新进筹码量增加天数，最多5日。"""
    n = 0
    for i in range(len(rows) - 1, 0, -1):
        a, b = rows[i].get("new_vol"), rows[i - 1].get("new_vol")
        if a is not None and b is not None and a > b:
            n += 1
        else:
            break
    return n


def main():
    chip = json.loads(CHIP_JSON.read_text(encoding="utf-8"))
    dates = chip["dates"]
    last_key = dates[-1].replace("-", "")
    present = {s["code"]: s for s in chip["stocks"]}
    date_keys = [d.replace("-", "") for d in dates]

    pool_codes = []
    pool_raw = {}
    pool_concepts = {}
    board_by_code = {}
    with POOL_CSV.open(encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            code = (row.get("代码") or "").strip()
            if code:
                pool_codes.append(code)
                pool_raw[code] = row.get("概念") or ""
                pool_concepts[code] = primary_concept(row.get("概念"))
                board_by_code[code] = (row.get("板块") or "").strip()

    # 统一词表：桶名只用一套（与顶部面板同源）。优先级＝窗口内最近一次涨停的涨停原因；
    # 没涨停过的票退回池内「概念」列归并，但标记为弱证据（页面灰字），一眼能区分。
    scanned = scan_limitup(dates, pool_raw)
    code_bucket = scanned[3]
    tag_bucket = {c: (bucket_from_concept(pool_raw.get(c)) or "") for c in pool_codes}
    pool_buckets = {c: (code_bucket.get(c) or tag_bucket.get(c) or "") for c in pool_codes}
    pool_src = {c: ("limit" if code_bucket.get(c) else ("tag" if tag_bucket.get(c) else "")) for c in pool_codes}

    # 板块配色：近6日涨停家数越多越暖；面板与表格列共用同一份，点哪个名字颜色都对得上
    daily_map = scanned[0]
    bucket_totals = {k: sum(len(v.get(d, ())) for d in dates) for k, v in daily_map.items() if k != "其他"}
    palette = bucket_palette(bucket_totals)
    # 只在概念标签里出现、近6日没涨停过的桶，给它最冷的一档，避免名字没色
    for b in set(pool_buckets.values()):
        if b and b not in palette:
            palette[b] = COOL_TINT

    con = sqlite3.connect(str(DB))
    con.row_factory = sqlite3.Row
    names = {r["code"]: (r["name"] or "", r["board"] or "") for r in con.execute("select code,name,board from pool_quotes")}
    latest = {}
    hist = {}
    placeholders = ",".join("?" for _ in pool_codes)
    for r in con.execute(
        f"select code,name,is_st,trade_date,close,high,low,volume,amount,circ_mv,circ_mv_est,turnover_est "
        f"from quote_clean where code in ({placeholders}) order by code,trade_date", pool_codes
    ):
        q = dict(r)
        hist.setdefault(q["code"], []).append(q)
        if q["trade_date"] == last_key:
            latest[q["code"]] = q
    con.close()

    stocks = []
    for code in pool_codes:
        qlist = hist.get(code, [])
        q = latest.get(code)
        if not q:
            continue
        close = q["close"]
        if close is None or close > 8.0001:
            continue
        bd = board_by_code.get(code) or names.get(code, ("", ""))[1] or ""
        if bd not in ("主板", "创业板"):
            continue
        nm = (q["name"] or names.get(code, ("", ""))[0] or code)
        if re.search(r"ST", nm, re.I) or q.get("is_st"):
            continue

        # 行情派生指标
        closes = [x["close"] for x in qlist if x["close"] is not None]
        cap_raw = q.get("circ_mv") or q.get("circ_mv_est")
        cap_yi = cap_raw / 1e8 if cap_raw else None
        ma5 = sum(closes[-5:]) / 5 if len(closes) >= 5 else None
        ma20 = sum(closes[-20:]) / 20 if len(closes) >= 20 else None
        dev5 = (close / ma5 - 1) * 100 if ma5 else None
        pos = pct_position(closes)
        above20 = close > ma20 if ma20 else None

        s = present.get(code)
        if s is None or len(s.get("days", [])) < 6:
            stocks.append(dict(
                code=code, name=nm, board=bd, price=close,
                concept=pool_concepts.get(code, ""),
                bucket=pool_buckets.get(code, ""),
                bucket_src=pool_src.get(code, ""),
                bucket_color=palette.get(pool_buckets.get(code, ""), ""),
                bucket_tot=bucket_totals.get(pool_buckets.get(code, ""), 0),
                cap=cap_yi, ma5=ma5, ma20=ma20, dev5=dev5, pos=pos, above20=above20,
                missing=True, signal="数据不足",
                winner=None, new_profit=None, prev_new_profit=None, stability=None,
                concentration=None, conc_prev=None, conc_narrow=None, turnover=None,
                avg_turn=None, vs5=None, cum_new=0, cum_amt=0,
                inflow_pct={}, profit_cum={},
                consec_profit=0, consec_inflow=0,
                rows=[dict(date=dates[i], missing=True) for i in range(6)], spark=[0] * 6,
            ))
            continue

        ds = s["days"][:6]
        bins = s["bins"]
        dists = s["dists"][:6]

        # 每日：昨获、迁移方向
        qmap = {x["trade_date"]: x for x in qlist}
        rows = []
        for i, d in enumerate(ds):
            prev_profit = None
            new_profit = None
            if i > 0:
                prev_profit = profit_ratio(dists[i - 1], bins, d["close"])
                stay = max(0.0, 1.0 - min(1.0, d["moved"] / 100.0))
                new_w = [max(0.0, dists[i][j] - dists[i - 1][j] * stay) for j in range(len(bins))]
                new_profit = profit_ratio(new_w, bins, d["close"])
            else:
                # 首日：用当日三角新增权重反推前一日存量分布，补全“昨获”
                q0 = qmap.get(date_keys[0])
                if q0 and q0.get("low") and q0.get("high") and q0.get("volume"):
                    h, l = q0["high"], q0["low"]
                    v, amt = q0["volume"], (q0.get("amount") or 0)
                    avg = amt / (v * 100.0) if amt > 0 else (q0["close"] + h + l) / 3.0
                    new0 = triangle_weights(l, h, avg, bins)
                    moved0 = min(1.0, max(0.0, d["moved"] / 100.0))
                    stay0 = 1.0 - moved0
                    if stay0 > 0:
                        old0 = [max(0.0, dists[0][j] - new0[j] * moved0) / stay0 for j in range(len(bins))]
                        prev_profit = profit_ratio(old0, bins, d["close"])
                    new_profit = profit_ratio(new0, bins, d["close"])

            # 当日收盘在60日区间的位置
            day_closes = [x["close"] for x in qlist if x["trade_date"] <= date_keys[i] and x["close"] is not None]
            day_pos = pct_position(day_closes)
            avg_delta = None
            if i > 0 and ds[i - 1].get("avg_cost") and d.get("avg_cost"):
                avg_delta = d["avg_cost"] - ds[i - 1]["avg_cost"]
            if day_pos is not None and day_pos <= 35 and (
                (d.get("vs5") or 0) >= 1.2 or (avg_delta is not None and avg_delta < 0) or (d.get("profit") or 0) < 30
            ):
                move = "低位吸筹"
            elif day_pos is not None and day_pos >= 65 and (d.get("profit") or 0) >= 50 and (
                (d.get("vs5") or 0) >= 1.2 or (avg_delta is not None and avg_delta > 0)
            ):
                move = "高位派发"
            else:
                move = "横盘"

            flow_share = d.get("moved")
            if flow_share is not None:
                flow_share = round(float(flow_share), 2)

            rows.append(dict(
                date=dates[i], close=d["close"], new_vol=d["new_vol_wan"], new_amt=d["new_amt_yi"],
                moved=d["moved"], vs5=d["vs5"], avg_cost=d["avg_cost"], profit=d["profit"],
                conc=d["concentration_90"], signal=d["signal"], flow_share=flow_share,
                prev_profit=prev_profit, new_profit=new_profit, move=move, day_pos=day_pos,
                missing=False,
            ))

        latest_d = ds[-1]
        winner = latest_d.get("profit")
        new_profit_latest = rows[-1]["new_profit"]
        prev_new_profit = rows[-2]["new_profit"] if len(rows) >= 2 else None
        stability = stability_coef(dists[-1], bins)
        concentration = latest_d.get("concentration_90")
        conc_prev = ds[-2].get("concentration_90") if len(ds) >= 2 else None
        conc_narrow = (concentration < conc_prev) if (concentration is not None and conc_prev is not None) else None
        turnover = latest_d.get("moved")
        vs5 = latest_d.get("vs5")
        avg_turn = sum(x["moved"] for x in ds[:-1]) / 5 if len(ds) >= 6 else None

        # 规则打标已移除
        stocks.append(dict(
            code=s["code"], name=s["name"], board=bd, price=s["latest_close"],
            concept=pool_concepts.get(code, ""),
            bucket=pool_buckets.get(code, ""),
            bucket_src=pool_src.get(code, ""),
            bucket_color=palette.get(pool_buckets.get(code, ""), ""),
            bucket_tot=bucket_totals.get(pool_buckets.get(code, ""), 0),
            cap=cap_yi, ma5=ma5, ma20=ma20, dev5=dev5, pos=pos, above20=above20,
            missing=False, signal=s["latest_signal"],
            winner=winner, new_profit=new_profit_latest,
            stability=stability, concentration=concentration, conc_prev=conc_prev, conc_narrow=conc_narrow,
            turnover=turnover, avg_turn=avg_turn, vs5=vs5,
            consec_profit=streak_up(rows), consec_inflow=streak_flow(rows),
            cum_new=sum(x["new_vol"] or 0 for x in rows),
            cum_amt=sum(x["new_amt"] or 0 for x in rows),
            rows=rows, spark=[x["new_vol"] or 0 for x in rows],
            inflow_pct={}, profit_cum={},
        ))

    # 默认排序：距5日线由远到近（按绝对值）
    stocks.sort(key=lambda x: (-(abs(x["dev5"]) if x["dev5"] is not None else -999), x["code"]))

    # 近1-5日流入占比与获利总和排名：流入累计新进筹码量/流通股本；获利累加每日获利比例
    for n in (1, 2, 3, 4, 5):
        for x in stocks:
            if x["missing"] or len(x["rows"]) < n:
                continue
            tail = x["rows"][-n:]
            if any(r.get("missing") for r in tail):
                continue
            if x.get("cap") and x.get("price"):
                cum = sum(r.get("new_vol") or 0 for r in tail)
                float_yi = x["cap"] / x["price"]
                pct = cum / (float_yi * 1e4) * 100 if float_yi > 0 else None
                if pct is not None:
                    x["inflow_pct"][str(n)] = round(pct, 2)
            if all(r.get("profit") is not None for r in tail):
                x["profit_cum"][str(n)] = round(sum(r["profit"] for r in tail), 2)

    offenders = [x["code"] for x in stocks if x.get("board") not in ("主板", "创业板")]
    if offenders:
        raise SystemExit(f"板块约束失败（应仅主板与创业板）：{offenders[:10]}")

    # 6日总计与右侧六个每日单元使用同一口径；任一天缺值则不显示总计。
    for x in stocks:
        rows6 = x.get("rows", [])
        complete = len(rows6) == 6 and all(not r.get("missing") for r in rows6)
        x["flow_6d_total"] = round(sum(r["flow_share"] for r in rows6), 2) if complete and all(r.get("flow_share") is not None for r in rows6) else None
        x["profit_6d_total"] = round(sum(r["profit"] for r in rows6), 2) if complete and all(r.get("profit") is not None for r in rows6) else None

    concept_panel = build_concept_chart(dates, scanned, palette)

    missing_count = sum(1 for x in stocks if x["missing"])
    streak2 = sum(1 for x in stocks if not x["missing"] and x["consec_profit"] >= 2)
    flow2 = sum(1 for x in stocks if not x["missing"] and x["consec_inflow"] >= 2)
    payload = dict(dates=dates, total=len(stocks), page_size=PAGE_SIZE,
                   generated_at=chip.get("generated_at"), stocks=stocks)
    data_json = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))

    head_dates = "".join(f'<th class="date-group" colspan="2">{d[5:]}</th>' for d in dates)
    day_headers = "".join(f'<th class="day-filter"><button type="button" class="metric-toggle" data-metric="dayflow{i}" aria-expanded="false" aria-label="{d[5:]}流入占比排序与筛选">流入% ▾</button></th><th class="day-filter"><button type="button" class="metric-toggle" data-metric="dayprofit{i}" aria-expanded="false" aria-label="{d[5:]}获利比例排序与筛选">获利% ▾</button></th>' for i, d in enumerate(dates))

    html = """<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>牛逼选股</title>
<meta name="application-name" content="牛逼选股">
<meta property="og:site_name" content="牛逼选股">
<meta property="og:title" content="牛逼选股">
<meta property="og:image" content="https://t.legaga.top/logo.png">
<style>
:root {
  --bg:#0d1016; --panel:#141922; --panel2:#111722; --line:#2a3341; --text:#d9e0ea;
  --muted:#8591a3; --weak:#5d6878; --accent:#8fb3ff; --gold:#d9a85f; --sel:#c94a4a; --selbg:#220c0e; --selborder:#8a3535;
  --green:#6fbf8f; --red:#d97b7b; --amber:#d6ad63;
}
* { box-sizing:border-box; }
body { margin:0; min-height:100vh; position:relative; padding-bottom:160px; background:var(--bg); color:var(--text); font:12.5px/1.4 -apple-system,BlinkMacSystemFont,"Segoe UI","Microsoft YaHei",sans-serif; }
header { padding:14px 22px 10px; border-bottom:1px solid var(--line); display:flex; justify-content:center; align-items:center; }
h1.brand { margin:0; line-height:0; }
h1.brand img { display:block; height:56px; width:auto; max-width:min(70vw, 440px); }
.toolbar { padding:8px 22px; display:flex; gap:7px; align-items:center; flex-wrap:wrap; border-bottom:1px solid var(--line); background:var(--bg); }
.concept-panel { margin:10px 22px 0; background:var(--panel); border:1px solid var(--line); border-radius:7px; padding:0 12px; }
.concept-head { display:flex; gap:10px; align-items:center; padding:10px 0; cursor:pointer; list-style:none; user-select:none; }
.concept-head::-webkit-details-marker { display:none; }
.concept-head .ctitle { font-size:13px; font-weight:650; color:var(--text); }
.concept-head .ccount { color:var(--weak); font-size:10px; }
.concept-head .chev { margin-left:auto; color:var(--weak); font-size:12px; transition:transform .15s; }
.concept-head:hover .ctitle { color:var(--accent); }
.concept-panel[open] .chev { transform:rotate(90deg); }
.concept-grid { display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); gap:0; margin:0 0 10px; border-top:1px solid var(--line); border-left:1px solid var(--line); }
.crow { display:flex; align-items:center; gap:8px; min-width:0; font-size:10px; height:54px; padding:0 12px; border-right:1px solid var(--line); border-bottom:1px solid var(--line); background:#131923; }
.crow:hover { background:#182131; }
.crow .cl { width:94px; color:var(--muted); white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
.crow .cl.concept-link:hover { color:var(--accent); text-decoration:underline; }
.crow .cl.concept-link.on { color:var(--accent); font-weight:650; text-decoration:underline; }
.concept-link { cursor:pointer; }
.concept-cell .cc.concept-link:hover { color:var(--accent); text-decoration:underline; }
.concept-cell .cc.concept-link.on { color:var(--accent); font-weight:650; }
.concept-clear { background:#1c2635; color:var(--accent); border:1px solid #4b6288; border-radius:4px; padding:4px 8px; cursor:pointer; font-size:11px; }
.concept-clear:hover { background:#243145; }
.concept-clear b { color:var(--text); font-weight:600; }
.crow .cbs { flex:0 0 160px; display:flex; align-items:flex-end; gap:8px; height:50px; }
.crow .cb { width:20px; height:48px; display:flex; flex-direction:column; align-items:center; justify-content:flex-end; }
.crow .cb em { font-style:normal; font-size:8.5px; color:var(--muted); line-height:1; margin-bottom:2px; font-weight:650; }
.crow .cb i { display:block; width:11px; min-height:1px; background:#4a5f7d; border-radius:2px 2px 0 0; }
.crow .cb.up i { background:#d9534f; }
.crow .cb.down i { background:#2f9e73; }
.crow .cb.now i { outline:1px solid #b8863b; outline-offset:1px; }
.crow .cb u { margin-top:2px; font-size:7.5px; line-height:1; color:var(--weak); text-decoration:none; }
.crow .cb.now u { color:var(--gold); }
.crow .ctotal { margin-left:auto; width:30px; text-align:right; color:var(--gold); font-weight:650; }
.crow .cmax { width:34px; text-align:right; color:var(--muted); font-weight:650; }
.crow .cdelta { width:42px; text-align:right; font-weight:650; color:var(--muted); }
.crow .cdelta.up { color:var(--red); }
.crow .cdelta.down { color:var(--green); }
.cwind { color:var(--muted); font-size:10.5px; padding:6px 12px 2px; display:flex; gap:12px; flex-wrap:wrap; }
.cwind .cwup { color:var(--red); font-weight:650; }
.cwind .cwdn { color:var(--green); font-weight:650; }
.concept-head .csort { background:#1c2635; color:var(--muted); border:1px solid var(--line); border-radius:4px; padding:2px 8px; font-size:10px; cursor:pointer; }
.concept-head .csort.on { color:var(--accent); border-color:#4b6288; }
.cfoot { color:var(--weak); font-size:10px; padding:2px 12px 10px; }
input,select { background:#10151d; color:var(--text); border:1px solid var(--line); border-radius:5px; padding:6px 8px; outline:none; font-size:11.5px; }
input { width:174px; }
input:focus,select:focus { border-color:#4b6288; }
.count { color:var(--weak); font-size:11px; margin-left:auto; white-space:nowrap; }
.selection-stats { flex-basis:100%; color:var(--muted); font-size:11px; display:flex; flex-wrap:wrap; gap:9px; }
.selection-stats b { color:var(--text); }
.selection-stats button { background:var(--selbg); color:var(--sel); border:1px solid var(--selborder); border-radius:4px; cursor:pointer; font:inherit; }
thead select.active { border-color:var(--selborder); color:var(--sel); background:var(--selbg); }
thead .price-sort { cursor:pointer; user-select:none; }
thead .price-sort:hover, thead .price-sort:focus-visible { color:var(--text); background:#172030; outline:1px solid var(--accent); }
.pager { display:flex; gap:4px; align-items:center; }
.pager button { background:#10151d; color:var(--text); border:1px solid var(--line); border-radius:4px; padding:4px 7px; cursor:pointer; font-size:11px; }
.pager button:hover:not(:disabled) { background:#1a2230; }
.pager button:disabled { color:#3c4654; cursor:default; }
.pager button.on { border-color:#4b6288; background:#1c2635; color:var(--accent); }
.table-wrap { margin:0 22px; overflow-x:auto; overflow-y:visible; max-height:none; }
table { border-collapse:separate; border-spacing:0; table-layout:fixed; width:100%; min-width:1544px; }
th,td { border-right:1px solid var(--line); border-bottom:1px solid var(--line); }
thead th { position:static; background:var(--panel2); color:var(--muted); font-weight:500; font-size:10px; padding:3px 2px; }
thead .row3 th { position:static; }
thead select { min-width:0; }
.sort-head { padding:1px 0; }
thead th[rowspan="2"] { vertical-align:middle; }
thead select[data-filter="conc"] { width:90%; max-width:90%; padding:2px 0; font-size:9px; }
thead .conc { width:108px; }
thead .date-group { text-align:center; }
.sort-head { background:none; border:0; color:var(--muted); font:inherit; cursor:pointer; white-space:nowrap; }
.sort-head.active { color:var(--sel); }
.day-filter { width:70px; text-align:center; }
.day-filter select { display:block; width:90%; max-width:90%; margin:2px auto 0; font-size:9px; padding:1px 0; }
thead .grp { text-align:center; border-bottom:1px solid var(--line); color:var(--text); font-size:11.5px; }
thead .date { text-align:center; font-size:10.5px; width:115px; }
thead .stock-h { width:94px; text-align:left; padding-left:3px; }
.market-toggle { display:block; width:88%; margin-top:3px; padding:3px 2px; background:#1c2635; color:var(--text); border:1px solid #4b6288; border-radius:5px; font:9px/1.2 inherit; cursor:pointer; white-space:nowrap; }
.market-toggle:hover,.market-toggle:focus-visible { background:#263650; outline:1px solid var(--accent); }
.market-menu[hidden] { display:none; }
.market-menu { position:fixed; z-index:100; min-width:104px; padding:4px; background:#172130; border:1px solid #4b6288; border-radius:7px; box-shadow:0 10px 30px #0008; }
.market-menu button { display:block; width:100%; padding:7px 9px; text-align:left; background:transparent; border:0; border-radius:4px; color:var(--text); font-size:11px; cursor:pointer; }
.market-menu button:hover,.market-menu button[aria-checked="true"] { background:#263c58; color:var(--accent); }
.conc-menu { min-width:132px; max-height:min(280px,70vh); overflow-y:auto; }
.conc .market-toggle { width:96%; text-align:left; overflow:hidden; text-overflow:ellipsis; }
.metric-toggle { width:100%; padding:4px 1px; background:#1c2635; color:var(--text); border:1px solid #4b6288; border-radius:4px; font-size:9px; cursor:pointer; white-space:nowrap; }
.metric-toggle:hover,.metric-toggle:focus-visible { background:#263650; outline:1px solid var(--accent); }
.metric-toggle.active { color:var(--sel); border-color:var(--selborder); background:var(--selbg); }
.metric-menu { min-width:126px; max-height:min(330px,75vh); overflow-y:auto; }
.facet-toggle { width:96%; padding:5px 1px; background:#1c2635; color:var(--text); border:1px solid #4b6288; border-radius:4px; font-size:10px; cursor:pointer; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
.facet-toggle.active { background:var(--selbg); color:var(--sel); border-color:var(--selborder); }
.facet-toggle:hover,.facet-toggle:focus-visible { background:#263650; color:var(--accent); border-color:var(--accent); }
.facet-menu { min-width:132px; max-height:min(340px,75vh); overflow-y:auto; }
.facet-menu .menu-caption { color:var(--muted); font-size:10px; padding:5px 8px; border-bottom:1px solid var(--line); }
thead .stat-h { text-align:left; padding-left:7px; }
thead .sortable { cursor:pointer; user-select:none; }
thead .sortable:hover { color:var(--text); background:#172030; }
thead .sortable.active { color:var(--sel); }
thead select { width:90%; max-width:90%; padding:2px 0; font-size:9px; cursor:pointer; text-overflow:ellipsis; }
.head-control { display:flex; flex-direction:column; align-items:flex-start; gap:3px; }
.preset-btn { background:#10151d; color:var(--sel); border:1px solid var(--selborder); border-radius:5px; padding:5px 10px; font-size:11px; cursor:pointer; }
.preset-btn:hover { background:var(--selbg); }
.preset-group { display:flex; gap:4px; flex-wrap:wrap; align-items:center; }
.preset-label { color:var(--muted); font-size:11px; letter-spacing:.5px; }
.preset-btn.on { background:var(--selbg); color:#fff; border-color:var(--sel); font-weight:650; }
.preset-btn .pnum { margin-left:5px; color:var(--gold); font-weight:650; font-style:normal; }
.preset-btn.on .pnum { color:#fff; }
.head-control label { white-space:nowrap; }
.head-control select { width:100%; max-width:100%; padding:2px 1px; font-size:10px; cursor:pointer; }
.arrow { display:inline-block; width:9px; margin-left:2px; color:var(--accent); font-size:9px; }
tbody td { padding:6px 6px; vertical-align:top; }
tbody tr:hover td { background:#151c27; }
.stock { position:sticky; left:0; z-index:8; background:var(--panel); width:94px; }
.stock .nm { font-size:12px; font-weight:650; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
.stock .nm a, .stock .cd a { color:inherit; text-decoration:none; }
.stock .nm a:hover, .stock .cd a:hover { color:var(--accent); }
.stock .cd { color:var(--weak); font-size:10px; white-space:nowrap; }
.price { width:68px; }
.price .px { color:var(--gold); font-size:16px; font-weight:650; line-height:1.2; }
.position { width:76px; }
.position .dev { font-size:13px; font-weight:650; white-space:nowrap; }
.position .dev.up { color:var(--red); }
.position .dev.down { color:var(--green); }
.position .far { color:var(--muted); font-size:9.5px; margin-top:1px; white-space:nowrap; }
.conc { width:108px; }
.conc .c90 { font-size:12px; font-weight:600; white-space:nowrap; }
.conc .trend { font-size:9.5px; white-space:nowrap; margin-top:1px; }
.winner { width:72px; }
.winner .v { font-size:13px; font-weight:650; white-space:nowrap; }
.profit-total { width:82px; }
.profit-total .p { font-size:12.5px; font-weight:650; color:var(--gold); white-space:nowrap; }
.inflow { width:82px; }
.inflow .p { font-size:12.5px; font-weight:650; color:var(--accent); white-space:nowrap; }
.concept-cell { width:104px; }
.concept-cell .cc { font-size:10.5px; color:var(--text); white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
.concept-cell .cc.dim { color:var(--weak); }
.daycell { width:70px; text-align:center; white-space:nowrap; }
.daycell .rl { display:flex; justify-content:space-between; gap:5px; white-space:nowrap; font-size:9.5px; color:var(--muted); }
.daycell .rl b { font-size:12.5px; font-weight:650; font-variant-numeric:tabular-nums; color:var(--text); }
.daycell .rl b.up { color:var(--red); }
.daycell .rl b.down { color:var(--green); }
.daycell .rl b.hot { color:var(--red); }
.daycell .rl b.cold { color:var(--green); }
.daycell.missing { color:var(--weak); background:#10151d; font-size:10px; }
.empty { padding:30px; color:var(--muted); text-align:center; }
.footer-pager { padding:8px 22px 14px; display:flex; gap:6px; align-items:center; }
.site-footer { position:absolute; left:22px; right:22px; bottom:0; padding:14px 0 20px; border-top:1px solid var(--line); display:flex; flex-direction:column; align-items:center; gap:7px; color:var(--weak); font-size:10.5px; text-align:center; }
.site-footer #refreshBtn { background:none; border:0; padding:0; margin:0; color:var(--accent); font:inherit; font-size:10.5px; cursor:pointer; text-decoration:underline; text-underline-offset:3px; }
.site-footer #refreshBtn:hover:not(:disabled) { color:#fff; }
.site-footer #refreshBtn:disabled { color:var(--weak); cursor:wait; text-decoration:none; }
.site-footer #updateMsg { color:var(--muted); font-size:10.5px; margin-left:6px; }
.site-footer #updateMsg:not(:empty)::before { content:' · '; color:var(--weak); }
.site-footer .meta b { color:var(--muted); font-weight:600; }
.site-footer .copy { color:#4f5a6a; font-size:10px; }
.up { color:var(--red); }
.down { color:var(--green); }
.hot { color:var(--red); }
.cold { color:var(--green); }
.warn { color:var(--amber); }
.ok { color:var(--green); }
#gate { position:fixed; inset:0; z-index:99999; background:rgba(8,11,16,.94); display:flex; align-items:center; justify-content:center; padding:20px; }
#gate.hidden { display:none; }
#gate .box { width:min(360px,92vw); background:var(--panel); border:1px solid var(--line); border-radius:10px; padding:24px 22px; box-shadow:0 18px 60px rgba(0,0,0,.45); }
#gate .gate-logo { width:max-content; max-width:100%; margin:0 auto 16px; line-height:0; }
#gate .gate-logo img { display:block; height:48px; width:auto; max-width:100%; }
#gate h2 { margin:0 0 6px; font-size:20px; font-weight:650; }
#gate p { margin:0 0 16px; color:var(--muted); font-size:12px; }
#gate input { width:100%; background:#10151d; color:var(--text); border:1px solid var(--line); border-radius:6px; padding:10px 11px; outline:none; font-size:14px; }
#gate input:focus { border-color:#4b6288; }
#gate button { width:100%; margin-top:10px; background:#26364d; color:var(--text); border:1px solid #3b5272; border-radius:6px; padding:10px; cursor:pointer; font-size:14px; }
#gate button:hover { background:#30445f; }
#gate .err { min-height:18px; margin-top:8px; color:var(--red); font-size:12px; }
@media (max-width:1200px) { .table-wrap { max-height:none; } }
@media (max-width:900px) {
  body { padding-bottom:0; }
  .site-footer { position:static; left:auto; right:auto; margin:0 22px; }
}
</style>
</head>
<body>
<div id="gate">
  <div class="box">
    <div class="gate-logo"><img src="logo.svg" alt="牛逼选股"></div>
    <p>请输入访问密码</p>
    <input id="gatePwd" type="password" autocomplete="off" spellcheck="false" placeholder="访问密码">
    <button id="gateBtn" type="button">进入</button>
    <div class="err" id="gateErr"></div>
  </div>
</div>
<header>
  <h1 class="brand"><img src="logo.svg" alt="牛逼选股"></h1>
</header>
__CONCEPT__
<div class="toolbar">
  <input id="q" placeholder="搜索代码 / 名称">
  <button id="conceptClear" class="concept-clear" style="display:none">板块：<b id="conceptName"></b> ×</button>
  <div class="pager" id="pagerTop"></div>
  <div class="count" id="count"></div>
  <div class="preset-group" role="group" aria-label="模式预设">
    <span class="preset-label">模式</span>
    <button type="button" class="preset-btn on" data-preset="safe" title="稳健模式（默认）：获利≥40% + 连涨≥3天 + 连流≥1天 + 股价&lt;4元 —— 次日上涨 45.61%、涨停 5.26%（2.2x）、平均收益 +0.105%、跌超5% 5.8%，五项指标全部不劣于基线；代价是历史 75% 的交易日无信号">稳健<b class="pnum">—</b></button>
    <button type="button" class="preset-btn" data-preset="many" title="票多模式：获利≥50% + 连涨≥1天 + 连流≥1天 + 股价&lt;5元 —— 次日涨停 4.42%（1.9x）、日均 1.64 只、35% 交易日有票；上涨率与平均收益劣于基线">票多<b class="pnum">—</b></button>
    <button type="button" class="preset-btn" data-preset="risk" title="搏涨停模式：获利≥80% + 连流≥2天 + 距5日线&gt;+5% —— 次日涨停 11.88%（5x），但平均收益 −1.156%、跌超5% 22.8%、83% 交易日无信号">搏涨停<b class="pnum">—</b></button>
  </div>
  <div class="selection-stats" id="selectionStats" role="status" aria-live="polite"></div>
</div>
<div class="table-wrap">
<table>
<thead>
<tr>
  <th class="stock-h" rowspan="2"><button type="button" id="marketToggle" class="market-toggle" aria-label="筛选股票市场" aria-expanded="false" aria-controls="marketMenu">全部股票 <span aria-hidden="true">▾</span></button></th>
  <th class="stat-h price" rowspan="2"><button type="button" class="facet-toggle" data-facet="price" aria-expanded="false" aria-label="股价排序与价格区间">股价 ▾</button></th>
  <th class="stat-h position" rowspan="2"><button type="button" class="facet-toggle" data-facet="dev_abs" aria-expanded="false" aria-label="距五日线排序与区间">距五日 ▾</button></th>
  <th class="stat-h conc" rowspan="2"><button type="button" class="facet-toggle" data-facet="conc" aria-expanded="false" aria-label="集中度排序与状态筛选">集中度 ▾</button></th>
  <th class="stat-h winner" rowspan="2"><button type="button" class="facet-toggle" data-facet="winner" aria-expanded="false" aria-label="存量获利排序与阈值">获利 ▾</button></th>
  <th class="date-group" colspan="2" title="页面显示的六个交易日逐日相加">合计</th>
  __HEAD_DATES__
  <th class="stat-h concept-cell" rowspan="2"><button type="button" class="facet-toggle" data-facet="concept" aria-expanded="false" aria-label="板块排序与单一板块筛选">板块 ▾</button></th>
</tr>
<tr class="row3"><th class="day-filter"><button type="button" class="metric-toggle" data-metric="flow_6d" aria-expanded="false" aria-label="六日流入总计排序与筛选">流入Σ ▾</button></th><th class="day-filter"><button type="button" class="metric-toggle" data-metric="profit_6d" aria-expanded="false" aria-label="六日获利比例总和排序与筛选">获利Σ ▾</button></th>__DAY_HEADERS__</tr>
</thead>
<tbody id="tbody"></tbody>
</table>
</div>
<div id="marketMenu" class="market-menu" role="menu" aria-label="股票市场" hidden><button type="button" role="menuitemradio" data-market="all" aria-checked="true">全部股票</button><button type="button" role="menuitemradio" data-market="main" aria-checked="false">沪深主板</button><button type="button" role="menuitemradio" data-market="cy" aria-checked="false">创业板</button></div>
<div id="metricMenu" class="market-menu metric-menu" role="menu" aria-label="排序与阈值筛选" hidden></div>
<div id="facetMenu" class="market-menu facet-menu" role="menu" aria-label="排序和筛选" hidden></div>
<div class="footer-pager"><div class="pager" id="pagerBottom"></div></div>
<footer class="site-footer">
  <div class="meta"><button id="refreshBtn" type="button" title="点击触发一次云端更新；周末/非交易日不更新数据">最新更新</button> · 数据生成：<b id="updatedAt">—</b> · 数据日期：<b id="latestDate">—</b><span id="updateMsg"></span></div>
  <div class="meta">更新内容：股价 · 筹码获利 · 概念统计 · 涨停池 · 流入/获利排行</div>
  <div class="copyright">© 2026 乐嘎嘎legaga.top版权所有</div>
</footer>
<script id="payload" type="application/json">__DATA__</script>
<script>
const DATA = JSON.parse(document.getElementById('payload').textContent);
const stocks = DATA.stocks;
const PAGE_SIZE = DATA.page_size;
// ===== 口径预设（2026-12-01 回测选型；报告 D:/ai/xgrs/reports/默认筛选候选选型.md）=====
// 样本：主板+非首板+价<8元+市值<200亿，17,855 条 / 483 个交易日（20241128~20261126）
// 基线：次日上涨率 44.18% ｜ 次日涨停率 2.36% ｜ 平均收益 −0.258% ｜ p10 −3.91% ｜ 跌超5% 6.06%
//
// ▸ 稳健（默认）：获利≥40% + 连涨≥3天 + 连流≥1天 + 股价<4元
//   上涨 45.61%（>基线）｜涨停 5.26%（2.2x）｜平均收益 +0.105%（>基线）｜p10 −3.95%（≈基线）｜跌超5% 5.8%（<基线）
//   唯一五项指标全部不劣于基线的组合；n=171，训练 3.92% / 测试 7.25% 双段成立
//   ⚠ 信号稀：2 年 171 次，日均 0.35 只，75% 的交易日无信号
//
// ▸ 票多：获利≥50% + 连涨≥1天 + 连流≥1天 + 股价<5元
//   涨停 4.42%（1.9x）｜跌超5% 8.6%｜日均 1.64 只，35% 无信号
//   ⚠ 上涨率 37.29%、平均收益 −0.509% 均劣于基线
//
// ▸ 搏涨停：获利≥80% + 连流≥2天 + 距5日线>+5%
//   涨停 11.88%（5.0x）；训练 13.21% / 测试 10.42% 双段成立
//   ⚠ 高波动：平均收益 −1.156%、p10 −7.81%、跌超5% 22.8%（基线 3.8 倍）；日均 0.21 只，83% 无信号
const PRESETS = {
  safe: { win:'40', ranges:{ price:'0:4', dev:'all',  consecProfit:'cp:3', consecInflow:'ci:1' } },
  many: { win:'50', ranges:{ price:'0:5', dev:'all',  consecProfit:'cp:1', consecInflow:'ci:1' } },
  risk: { win:'80', ranges:{ price:'all', dev:'5:inf', consecProfit:'',    consecInflow:'ci:2' } },
};
const DEFAULT_FILTER = PRESETS.safe;
let PRESET = 'safe';
function applyPreset(p) {
  const f = PRESETS[p];
  if (!f) return;
  state.win = f.win;
  state.ranges = { ...f.ranges };
  state.page = 1;
  PRESET = p;
  render();   // 高亮由 render() 统一按「状态是否与模式完全一致」决定
}
// 各模式单独的命中只数：只按模式自身条件算，不受用户临时搜索/概念筛选影响
// （按钮上直接显示，点之前就知道这个模式今天有几只票）
function countPreset(p) {
  const f = PRESETS[p]; if (!f) return 0;
  const r = f.ranges || {};
  let n = 0;
  for (const s of stocks) {
    if (s.missing) continue;
    if (f.win !== 'all' && (s.winner == null || s.winner < Number(f.win))) continue;
    if (r.consecProfit && (s.consec_profit == null || s.consec_profit < Number(r.consecProfit.slice(3)))) continue;
    if (r.consecInflow && (s.consec_inflow == null || s.consec_inflow < Number(r.consecInflow.slice(3)))) continue;
    if (r.price && r.price !== 'all' && !inRange(s.price, r.price)) continue;
    if (r.dev && r.dev !== 'all' && !inRange(s.dev5, r.dev)) continue;
    n++;
  }
  return n;
}
const state = { q:'', win:DEFAULT_FILTER.win, concept:'', sort:'flow_6d', dir:-1, page:1,
                ranges:{ ...DEFAULT_FILTER.ranges } };
document.querySelectorAll('.preset-btn').forEach(b => {
  b.addEventListener('click', () => applyPreset(b.dataset.preset));
});
const $ = id => document.getElementById(id);
const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const n0 = n => n == null ? '—' : Number(n).toLocaleString('zh-CN', {maximumFractionDigits:0});
const n1 = n => n == null ? '—' : Number(n).toLocaleString('zh-CN', {minimumFractionDigits:1, maximumFractionDigits:1});
const n2 = n => n == null ? '—' : Number(n).toLocaleString('zh-CN', {minimumFractionDigits:2, maximumFractionDigits:2});
const pct = (n,d=1) => n == null ? '—' : Number(n).toFixed(d) + '%';
const xx = n => n == null ? '—' : Number(n).toFixed(2) + 'x';
const posLabel = p => p == null ? '—' : p <= 30 ? '低位' : p >= 70 ? '高位' : '中位';
const concLabel = c => c == null ? '—' : c < 10 ? '高度集中' : c < 15 ? '较集中' : '分散';
const conceptName = s => s.bucket || '';
const conceptHtml = s => {
  const c = conceptName(s);
  if (!c) return '<div class="cc dim">—</div>';
  const weak = s.bucket_src === 'tag';
  const tint = s.bucket_color ? ` style="color:${s.bucket_color}${weak ? ';opacity:.6' : ''}"` : '';
  const raw = s.concept && s.concept !== c ? `；池内原标签：${s.concept}` : '';
  const tot = s.bucket_tot ? `；近6日涨停 ${s.bucket_tot} 只` : '';
  const tip = weak ? `按概念标签归类（近6日未涨停）${raw}${tot}` : `近6日涨停原因：${c}${tot}${raw}`;
  return `<div class="cc concept-link${weak ? ' dim' : ''}"${tint} data-concept="${esc(c)}" title="点击只看该板块：${esc(tip)}">${esc(c)}</div>`;
};

function dayCell(s, i) {
  const d = s.rows[i];
  if (!d || d.missing) return '<td class="daycell missing">—</td><td class="daycell missing">—</td>';
  const prev = i > 0 ? s.rows[i - 1] : null;
  const flowCls = prev && !prev.missing && d.flow_share != null && prev.flow_share != null ? (d.flow_share > prev.flow_share ? 'up' : d.flow_share < prev.flow_share ? 'down' : '') : '';
  const profitCls = prev && !prev.missing && d.profit != null && prev.profit != null ? (d.profit > prev.profit ? 'up' : d.profit < prev.profit ? 'down' : '') : '';
  return `<td class="daycell"><b class="${flowCls}" title="当日新进筹码占总筹码的比例">${pct(d.flow_share)}</b></td><td class="daycell"><b class="${profitCls}">${pct(d.profit)}</b></td>`;
}

function rowHtml(s) {
  if (s.missing) {
    return `<tr>
      <td class="stock"><div class="nm"><a href="https://stockpage.10jqka.com.cn/${s.code}/" target="_blank" rel="noopener">${esc(s.name)}</a></div><div class="cd"><a href="https://stockpage.10jqka.com.cn/${s.code}/" target="_blank" rel="noopener">${s.code}</a></div></td>
      <td class="price"><div class="px">${n2(s.price)}</div></td>
      <td class="position"><div class="dev">—</div><div class="far">距5日线</div></td>
      <td class="conc"><div class="c90">—</div><div class="trend">—</div></td>
      <td class="winner"><div class="v">—</div></td>
      <td class="inflow"><div class="p">—</div></td>
      <td class="profit-total"><div class="p">—</div></td>
      ${s.rows.map((_,i) => dayCell(s,i)).join('')}
      <td class="concept-cell">${conceptHtml(s)}</td>
    </tr>`;
  }
  const devCls = s.dev5 == null ? '' : s.dev5 > 0 ? 'up' : s.dev5 < 0 ? 'down' : '';
  const devTxt = s.dev5 == null ? '—' : `${s.dev5 > 0 ? '+' : ''}${s.dev5.toFixed(2)}%`;
  const concTrend = s.conc_narrow == null ? '—' : s.conc_narrow ? '收窄' : '发散';
  const concTrendCls = s.conc_narrow == null ? '' : s.conc_narrow ? 'up' : 'down';
  const winCls = s.winner == null ? '' : s.winner >= 80 ? 'hot' : s.winner <= 10 ? 'cold' : '';
  return `<tr>
    <td class="stock">
      <div class="nm" title="${esc(s.name)} ${s.code}"><a href="https://stockpage.10jqka.com.cn/${s.code}/" target="_blank" rel="noopener">${esc(s.name)}</a></div>
      <div class="cd"><a href="https://stockpage.10jqka.com.cn/${s.code}/" target="_blank" rel="noopener">${s.code}</a></div>
    </td>
    <td class="price"><div class="px">${n2(s.price)}</div></td>
    <td class="position"><div class="dev ${devCls}">${devTxt}</div><div class="far">距5日线</div></td>
    <td class="conc"><div class="c90">${pct(s.concentration,2)}</div><div class="trend"><span class="${concTrendCls}">${concTrend}</span> · ${concLabel(s.concentration)}</div></td>
    <td class="winner"><div class="v ${winCls}">${pct(s.winner)}</div></td>
    <td class="inflow"><div class="p" title="六日每日流入占比相加，单位：百分点">${pct(s.flow_6d_total)}</div></td>
    <td class="profit-total"><div class="p" title="六日每日获利比例相加，单位：百分点；不是最终获利概率">${pct(s.profit_6d_total)}</div></td>
    ${s.rows.map((_,i) => dayCell(s,i)).join('')}
    <td class="concept-cell">${conceptHtml(s)}</td>
  </tr>`;
}

function inWin(s) {
  if (state.win === 'all') return true;
  if (s.winner == null) return false;
  return s.winner >= Number(state.win);
}
function sortVal(s, key) {
  if (s.missing) return null;
  if (key.startsWith('dayflow') || key.startsWith('dayprofit')) {
    const flow = key.startsWith('dayflow');
    const i = Number(key.match(/[0-9]+$/)?.[0]);
    const r = s.rows[i];
    return r && !r.missing ? (flow ? r.flow_share : r.profit) : null;
  }
  switch (key) {
    case 'flow_6d': return s.flow_6d_total;
    case 'profit_6d': return s.profit_6d_total;
    case 'code': return s.code;
    case 'price': return s.price;
    case 'dev_abs': return s.dev5 == null ? null : Math.abs(s.dev5);
    case 'conc': return s.concentration;
    case 'winner': return s.winner;
    case 'profit_total': return s.profit_cum[state.profitN || '1'];
    case 'concept': return conceptName(s);
    case 'inflow': return s.inflow_pct[state.inN || '1'];
    case 'cum': return s.cum_new;
    default: return s.code;
  }
}
function cmpSort(a, b) {
  if (state.sort === 'none') return 0;
  const av = sortVal(a, state.sort), bv = sortVal(b, state.sort);
  if (av == null && bv == null) return a.code.localeCompare(b.code);
  if (av == null) return 1;
  if (bv == null) return -1;
  let c;
  if (typeof av === 'string') c = av.localeCompare(bv);
  else c = av - bv;
  if (c === 0) c = a.code.localeCompare(b.code);
  return c * state.dir;
}
function inRange(value, selected) {
  if (selected === 'all') return true;
  if (value == null || !Number.isFinite(Number(value))) return false;
  if (selected.startsWith('gt:')) return Number(value) > Number(selected.slice(3));
  const [lo,hi] = selected.split(':');
  return value >= Number(lo) && (hi === 'inf' || value < Number(hi) || (hi === '100' && value === 100));
}
function filtered() {
  let arr = stocks.filter(s => {
    if (!inWin(s)) return false;
    // 链式连续天数（payload 里由 Python 端算好：consec_profit=连涨天数, consec_inflow=连流入天数）
    if (state.ranges.consecProfit && state.ranges.consecProfit !== 'all') {
      const need = Number(state.ranges.consecProfit.slice(3));
      if (s.consec_profit == null || s.consec_profit < need) return false;
    }
    if (state.ranges.consecInflow && state.ranges.consecInflow !== 'all') {
      const need = Number(state.ranges.consecInflow.slice(3));
      if (s.consec_inflow == null || s.consec_inflow < need) return false;
    }
    if (!inRange(s.flow_6d_total, state.ranges.flow_6d || 'all')) return false;
    if (!inRange(s.profit_6d_total, state.ranges.profit_6d || 'all')) return false;
    if (!inRange(s.price, state.ranges.price || 'all')) return false;
    if (!inRange(s.dev5, state.ranges.dev || 'all')) return false;
    if (state.ranges.conc && state.ranges.conc !== 'all') {
      if (s.concentration == null || s.conc_narrow == null) return false;
      const [trend, degree] = state.ranges.conc.split(':');
      if ((trend === 'narrow') !== s.conc_narrow) return false;
      const actual = s.concentration < 10 ? 'high' : s.concentration < 15 ? 'mid' : 'wide';
      if (degree !== actual) return false;
    }
    const market = state.ranges.market || 'all';
    if (market !== 'all' && market !== (s.board === '创业板' ? 'cy' : 'main')) return false;
    if (state.ranges.concept && state.ranges.concept !== s.bucket) return false;
    for (const [key,range] of Object.entries(state.ranges)) {
      if (!key.startsWith('day') || range === 'all') continue;
      const i = Number(key.match(/[0-9]+$/)?.[0]);
      const r = s.rows[i];
      if (range === 'cont') {
        if (i <= 0) return false;
        const prev = s.rows[i - 1];
        if (!prev || prev.missing) return false;
        const cur = key.startsWith('dayprofit') ? r.profit : r.flow_share;
        const last = key.startsWith('dayprofit') ? prev.profit : prev.flow_share;
        if (cur == null || last == null || cur < last) return false;
        continue;
      }
      if (!r || r.missing || !inRange(key.startsWith('dayprofit') ? r.profit : r.flow_share,range)) return false;
    }
    if (state.concept && (s.bucket || '') !== state.concept) return false;
    if (state.q) {
      const q = state.q.toLowerCase();
      if (!(s.code.toLowerCase().includes(q) || (s.name || '').toLowerCase().includes(q))) return false;
    }
    return true;
  });
  arr.sort(cmpSort);
  return arr;
}
function pagerHtml(totalPages) {
  let btns = `<button data-p="prev" ${state.page<=1?'disabled':''}>上一页</button>`;
  for (let p=1; p<=totalPages; p++) {
    if (totalPages > 9 && ((p < state.page - 2 && p > 2) || (p > state.page + 2 && p < totalPages - 1))) {
      if (p === 3 || p === totalPages - 2) btns += `<span style="color:#5d6878">…</span>`;
      continue;
    }
    btns += `<button data-p="${p}" class="${p===state.page?'on':''}">${p}</button>`;
  }
  btns += `<button data-p="next" ${state.page>=totalPages?'disabled':''}>下一页</button>`;
  return btns;
}
function bindPager(el, totalPages) {
  el.innerHTML = pagerHtml(totalPages);
  el.querySelectorAll('button').forEach(b => b.onclick = () => {
    const p = b.dataset.p;
    if (p === 'prev') state.page = Math.max(1, state.page - 1);
    else if (p === 'next') state.page = Math.min(totalPages, state.page + 1);
    else state.page = Number(p);
    render();
  });
}
function defaultDir(key) {
  return ['code','price','conc','winner','concept'].includes(key) ? 1 : -1;
}
function chooseSort(key, dir) {
  state.sort = key;
  state.dir = dir;
  state.page = 1;
  render();
}
function updateSortIndicators() {
  document.querySelectorAll('.sort-head').forEach(el => el.classList.toggle('active', el.dataset.sort === state.sort));
  document.querySelectorAll('.metric-toggle').forEach(el => {
    const r = state.ranges[el.dataset.metric] || 'all';
    el.classList.toggle('active', el.dataset.metric === state.sort || r !== 'all');
    el.title = `${el.getAttribute('aria-label')}；当前阈值：${r === 'all' ? '全部' : r === 'cont' ? '持续' : r.replace('gt:', '>') + '%'}`;
  });
  document.querySelectorAll('.facet-toggle').forEach(el => { const k=el.dataset.facet; const f=k==='winner'?state.win:state.ranges[k==='dev_abs'?'dev':k]; el.classList.toggle('active', state.sort===k || !!f && f!=='all'); });
  document.querySelectorAll('thead select').forEach(el => {
    el.classList.toggle('active', el.dataset.key === state.sort ||
      (el.id === 'win' && state.sort === 'winner') ||
      !!el.value && el.value !== 'all');
  });
}
function rangeLabel(key, range) {
  if (!range || range === 'all') return null;
  const i = Number(key.match(/[0-9]+$/)?.[0]);
  const isDay = /^(dayflow|dayprofit)/.test(key);
  const dayName = isDay && DATA.dates[i] ? DATA.dates[i].slice(5) + ' ' : '';
  const isProfit = key.includes('profit');
  if (range === 'cont') return `${dayName}${isProfit ? '获利' : '流入'}持续↑`;
  if (range.startsWith('gt:')) return `${dayName}${isProfit ? '获利' : '流入'}>${range.slice(3)}%`;
  if (key === 'conc') { const p = range.split(':'); return `集中度${p[0]==='narrow'?'收窄':'发散'}·${({high:'高集中',mid:'中集中',wide:'低集中'})[p[1]]||p[1]}`; }
  if (key === 'price') { const [lo,hi] = range.split(':'); return (lo==='0' && hi!=='1') ? `股价<${hi}元` : `股价${lo}–${hi}元`; }
  if (key === 'dev') { if (range === '5:inf') return '距5日线>+5%'; if (range === '10:inf') return '距5日线>+10%'; if (range === '-inf:-10') return '距5日线<-10%'; const [lo,hi] = range.split(':'); return `距5日线${lo}~${hi}%`; }
  if (key === 'consecProfit') return `连涨≥${range.slice(3)}天`;
  if (key === 'consecInflow') return `连流≥${range.slice(3)}天`;
  if (key === 'market') return range === 'cy' ? '仅创业板' : '仅主板';
  if (key === 'concept') return `板块:${range}`;
  return `${key}:${range}`;
}
function metric(arr, key) {
  const values = arr.map(x => key(x)).filter(x => Number.isFinite(x)).sort((a,b) => a-b);
  if (!values.length) return '—';
  const mid = Math.floor(values.length / 2);
  return (values.length % 2 ? values[mid] : (values[mid-1]+values[mid])/2).toFixed(1) + '%';
}
function render() {
  state.concept = state.ranges.concept || '';
  const arr = filtered();
  document.querySelectorAll("thead select").forEach(el => { el.title = el.selectedOptions[0]?.textContent || ""; });
  const totalPages = Math.max(1, Math.ceil(arr.length / PAGE_SIZE));
  if (state.page > totalPages) state.page = totalPages;
  const start = (state.page - 1) * PAGE_SIZE;
  const pageRows = arr.slice(start, start + PAGE_SIZE);
  $('count').textContent = `${arr.length} 只 · 第 ${state.page}/${totalPages} 页 · ${arr.length ? start+1 : 0}-${Math.min(start+PAGE_SIZE, arr.length)}`;
  // 每个模式按钮上显示它自己的命中只数（与当前筛选无关，切换前就能比较）
  document.querySelectorAll('.preset-btn').forEach(b => {
    const el = b.querySelector('.pnum');
    if (el) el.textContent = countPreset(b.dataset.preset) + '只';
  });
  // 只有当前筛选与某个模式完全一致时才高亮；用户手动改过筛选就别再假装还处于该模式
  const pf = PRESETS[PRESET];
  const pk = ['price', 'dev', 'consecProfit', 'consecInflow'];
  const exact = !!pf && String(state.win) === String(pf.win)
    && pk.every(k => (state.ranges[k] || 'all') === (pf.ranges[k] || 'all'));
  document.querySelectorAll('.preset-btn').forEach(b => b.classList.toggle('on', exact && b.dataset.preset === PRESET));
  const active = [['win','获利']].filter(([id]) => state[id] !== 'all');
  $('selectionStats').innerHTML = `<span>筛选结果 <b>${arr.length}/${stocks.length}</b> 只（全结果，非本页）</span><span>集中度中位数 <b>${metric(arr,s=>s.concentration)}</b></span><span>存量获利中位数 <b>${metric(arr,s=>s.winner)}</b></span><span>距5日线中位数 <b>${metric(arr,s=>s.dev5)}</b></span><span>排序：<b>${esc(({flow_6d:'6日流入占比总计',profit_6d:'6日获利比例总和',inflow:'流入占比',profit_total:'获利总和',conc:'集中度',winner:'存量获利',dev_abs:'距5日线绝对距离',price:'收盘价',code:'股票代码',concept:'板块'})[state.sort] || (state.sort.startsWith('day') ? `${DATA.dates[Number(state.sort.match(/[0-9]+$/)?.[0] || 0)]?.slice(5) || ''}${state.sort.startsWith('dayprofit')?'获利比例':'流入占比'}` : '未排序'))} ${state.sort==='none'?'':state.dir===1?'↑':'↓'}</b></span>`;
  const chips = [];
  if (state.win !== 'all') chips.push([`获利≥${state.win}%`, 'win']);
  for (const [k, v] of Object.entries(state.ranges)) {
    const label = rangeLabel(k, v);
    if (label) chips.push([label, k]);
  }
  if (state.q) chips.push([`搜索:${state.q}`, 'q']);
  chips.forEach(([text, key]) => {
    const b = document.createElement('button'); b.type = 'button';
    b.textContent = `${text} ×`;
    b.onclick = () => {
      if (key === 'win') { state.win = 'all'; $('win').value = 'all'; }
      else if (key === 'q') { state.q = ''; $('q').value = ''; }
      else { state.ranges[key] = 'all'; const sel = document.querySelector(`thead select[data-filter="${key}"]`); if (sel) sel.value = 'all'; }
      state.page = 1; render();
    };
    $('selectionStats').append(b);
  });
  $('conceptClear').style.display = state.concept ? '' : 'none';
  $('conceptName').textContent = state.concept;
  document.querySelectorAll('.concept-link').forEach(el => el.classList.toggle('on', el.dataset.concept === state.concept));
  bindPager($('pagerTop'), totalPages);
  bindPager($('pagerBottom'), totalPages);
  $('tbody').innerHTML = pageRows.length ? pageRows.map(rowHtml).join('') : '<tr><td colspan="20" class="empty">没有符合条件的结果</td></tr>';
  updateSortIndicators();
}
$('q').addEventListener('input', e => {
  state.q = e.target.value.trim();
  state.page = 1;
  render();
});
document.querySelectorAll('.sort-head').forEach(el => {
  el.addEventListener('click', () => chooseSort(el.dataset.sort, state.sort === el.dataset.sort && state.dir === -1 ? 1 : -1));
});
document.querySelectorAll('select[data-filter]').forEach(el => {
  el.addEventListener('change', () => { state.ranges[el.dataset.filter] = el.value; state.page = 1; render(); });
});
const marketToggle = $('marketToggle');
const marketMenu = $('marketMenu');
function closeMarketMenu() { marketMenu.hidden = true; marketToggle.setAttribute('aria-expanded','false'); }
function openMarketMenu() {
  const box = marketToggle.getBoundingClientRect();
  marketMenu.style.left = `${Math.max(4, Math.min(box.left, innerWidth - 112))}px`;
  marketMenu.style.top = `${Math.min(box.bottom + 4, innerHeight - 120)}px`;
  marketMenu.hidden = false; marketToggle.setAttribute('aria-expanded','true');
}
marketToggle.addEventListener('click', e => { e.stopPropagation(); closeMetricMenu(); closeFacetMenu(); marketMenu.hidden ? openMarketMenu() : closeMarketMenu(); });
marketMenu.querySelectorAll('[data-market]').forEach(b => b.addEventListener('click', () => {
  state.ranges.market = b.dataset.market; state.page = 1;
  marketToggle.firstChild.textContent = b.textContent + ' ';
  marketMenu.querySelectorAll('[data-market]').forEach(x => x.setAttribute('aria-checked', String(x === b)));
  closeMarketMenu(); render();
}));
document.addEventListener('click', e => { if (!marketMenu.hidden && !marketMenu.contains(e.target)) closeMarketMenu(); });
document.addEventListener('keydown', e => { if (e.key === 'Escape' && !marketMenu.hidden) { closeMarketMenu(); marketToggle.focus(); } });
const metricMenu = $('metricMenu');
let activeMetric = null;
function closeMetricMenu() { metricMenu.hidden = true; if (activeMetric) activeMetric.setAttribute('aria-expanded','false'); activeMetric = null; }
document.querySelectorAll('.metric-toggle').forEach(btn => btn.addEventListener('click', e => {
  e.stopPropagation();
  if (activeMetric === btn && !metricMenu.hidden) { closeMetricMenu(); return; }
  closeMarketMenu(); closeFacetMenu(); closeMetricMenu();
  activeMetric = btn;
  const key = btn.dataset.metric;
  // 连流/连涨走专用 state 键（consecInflow / consecProfit），否则菜单读不到当前档、也永远显示不出 ✓
  const range = (key === 'flow_6d' ? state.ranges.consecInflow
              : key === 'profit_6d' ? state.ranges.consecProfit
              : state.ranges[key]) || 'all';
  const title = key.includes('profit') ? '获利比例' : '流入占比';
  const i = Number(key.match(/[0-9]+$/)?.[0]);
  const rangeText = range === 'all' ? '全部' : range === 'cont' ? '持续'
    : range.startsWith('ci:') ? `连流≥${range.slice(3)}天`
    : range.startsWith('cp:') ? `连涨≥${range.slice(3)}天`
    : range.replace('gt:', '>') + '%';
  metricMenu.innerHTML = `<div class="metric-caption">${title} · ${rangeText} · ${state.sort === key ? (state.dir === 1 ? '升序' : '降序') : '未排序'}</div>` +
    `<button type="button" data-action="asc">↑ 从低到高</button><button type="button" data-action="desc">↓ 从高到低</button>` +
    `<button type="button" data-action="all">全部（清除此列筛选）</button>` +
    // 流入Σ（flow_6d）：链式连续流入天数（payload 里 consec_inflow 由 Python 端算好）
    (key === 'flow_6d' ? [1,2,3,4,5].map(n => `<button type="button" data-action="ci:${n}">连流≥${n}天${range === `ci:${n}` ? ' ✓' : ''}</button>`).join('') : '') +
    // 获利Σ（profit_6d）：链式连续上涨天数（payload 里 consec_profit 由 Python 端算好）
    (key === 'profit_6d' ? [1,2,3,4,5].map(n => `<button type="button" data-action="cp:${n}">连涨≥${n}天${range === `cp:${n}` ? ' ✓' : ''}</button>`).join('') : '') +
    (i > 0 ? `<button type="button" data-action="cont">持续（当日 ≥ 昨日）${range === 'cont' ? ' ✓' : ''}</button>` : '') +
    (key.startsWith('dayprofit') ? [10,20,30,40,50,60,70,80,90] : [0,5,10,15,20,25,30]).map(n => `<button type="button" data-action="gt:${n}">&gt;${n}%${range === `gt:${n}` ? ' ✓' : ''}</button>`).join('');
  const box = btn.getBoundingClientRect();
  metricMenu.style.left = `${Math.max(4, Math.min(box.left, innerWidth - 134))}px`;
  metricMenu.style.top = `${Math.max(4, Math.min(box.bottom + 3, innerHeight - 338))}px`;
  metricMenu.hidden = false; btn.setAttribute('aria-expanded','true');
}));
metricMenu.addEventListener('click', e => {
  const item = e.target.closest('[data-action]'); if (!item || !activeMetric) return;
  const key = activeMetric.dataset.metric, action = item.dataset.action;
  if (action === 'asc' || action === 'desc') { closeMetricMenu(); chooseSort(key, action === 'asc' ? 1 : -1); }
  // 链式连续天数走专用 state 键（不能塞 ranges[key]，否则会被逐日列的 cont/区间逻辑误判）
  // ci:1 / cp:1 也是真过滤（实测 367 只票里 246 只连流=0、25 只连涨=0），关闭请用「全部」按钮
  else if (action.startsWith('ci:')) { state.ranges.consecInflow = action; state.page = 1; closeMetricMenu(); render(); }
  else if (action.startsWith('cp:')) { state.ranges.consecProfit = action; state.page = 1; closeMetricMenu(); render(); }
  else if (action === 'all' && key === 'flow_6d') { state.ranges.consecInflow = 'all'; state.ranges.flow_6d = 'all'; state.page = 1; closeMetricMenu(); render(); }
  else if (action === 'all' && key === 'profit_6d') { state.ranges.consecProfit = 'all'; state.ranges.profit_6d = 'all'; state.page = 1; closeMetricMenu(); render(); }
  else { state.ranges[key] = action; state.page = 1; closeMetricMenu(); render(); }
});
document.addEventListener('click', e => { if (!metricMenu.hidden && !metricMenu.contains(e.target) && !e.target.closest('.metric-toggle')) closeMetricMenu(); });
document.addEventListener('keydown', e => { if (e.key === 'Escape' && !metricMenu.hidden) { const target=activeMetric; closeMetricMenu(); target?.focus(); } });
const facetMenu = $('facetMenu');
let activeFacet = null;
function closeFacetMenu() { facetMenu.hidden=true; if (activeFacet) activeFacet.setAttribute('aria-expanded','false'); activeFacet=null; }
const facetOptions = {
 price: [['all','全部价格'],
         [null,'按包含（股价不超过）'],['0:3','3元内'],['0:4','4元内'],['0:5','5元内'],['0:6','6元内'],['0:7','7元内'],
         [null,'按区域（1元一档）'], ...Array.from({length:8},(_,i)=>[`${i}:${i+1}`,`${i}–${i+1}元`])],
 dev_abs: [['all','全部距离'],['5:inf','高于+5%'],['-5:5','±5%'],['-10:10','±10%'],['-20:20','±20%'],['-30:30','±30%'],['-inf:-10','低于-10%'],['10:inf','高于+10%']],
 winner: [['all','全部获利'], ...[40,50,60,70,80,90].map(n=>[String(n),`≥${n}%`]),
         ['cp:1','连涨≥1天'],['cp:2','连涨≥2天'],['cp:3','连涨≥3天'],['cp:4','连涨≥4天'],['cp:5','连涨≥5天']],
 conc: [['all','全部状态'],['narrow:high','收窄·高度集中'],['narrow:mid','收窄·较集中'],['narrow:wide','收窄·分散'],['wide:high','发散·高度集中'],['wide:mid','发散·较集中'],['wide:wide','发散·分散']]
};
document.querySelectorAll('.facet-toggle').forEach(btn=>btn.addEventListener('click',e=>{
 e.stopPropagation(); if(activeFacet===btn && !facetMenu.hidden){closeFacetMenu();return;}
 closeMarketMenu();closeMetricMenu();closeFacetMenu(); activeFacet=btn;
 const key=btn.dataset.facet, filterKey=key==='dev_abs'?'dev':key;
 const current=key==='winner'?state.win:state.ranges[filterKey] || (key==='concept'?'':'all');
 // 获利菜单里「连涨≥N天」选中态要跟着专用键走
 const cpCur = state.ranges.consecProfit ? 'cp:'+state.ranges.consecProfit.slice(3) : '';
 const opts=key==='concept'?[['','全部板块'],...Array.from(new Set(stocks.map(conceptName).filter(Boolean))).sort().map(x=>[x,x])]:facetOptions[key];
 facetMenu.replaceChildren();
 const curLabel = key==='winner' && cpCur ? (opts.find(o=>o[0]===cpCur)?.[1]||'全部') : (opts.find(o=>o[0]===current)?.[1]||'全部');
 const caption=document.createElement('div');caption.className='menu-caption';caption.textContent=`${btn.textContent.replace('▾','').trim()} · ${key==='concept'?'选择单一概念':curLabel}`;facetMenu.append(caption);
 for(const [action,text] of [['asc','↑ 从低到高'],['desc','↓ 从高到低']]) {const b=document.createElement('button');b.type='button';b.dataset.sort=action;b.textContent=text;facetMenu.append(b);}
 for(const [value,text] of opts){
  // null = 分组标题（如价格的「按包含 / 按区域」两套区间口径）
  if(value===null){const h=document.createElement('div');h.className='menu-caption';h.textContent=text;facetMenu.append(h);continue;}
  const b=document.createElement('button');b.type='button';b.dataset.filterValue=value;const isCur = value===current || (value.startsWith('cp:') && value===cpCur);b.textContent=text+(isCur?' ✓':'');facetMenu.append(b);}
 const box=btn.getBoundingClientRect();facetMenu.style.left=`${Math.max(4,Math.min(box.left,innerWidth-146))}px`;facetMenu.style.top=`${Math.max(4,Math.min(box.bottom+3,innerHeight-346))}px`;facetMenu.hidden=false;btn.setAttribute('aria-expanded','true');
}));
facetMenu.addEventListener('click',e=>{
 const b=e.target.closest('button');if(!b||!activeFacet)return;
 const key=activeFacet.dataset.facet, filterKey=key==='dev_abs'?'dev':key;
 if(b.dataset.sort){const dir=b.dataset.sort==='asc'?1:-1;closeFacetMenu();chooseSort(key,dir);return;}
 if(!('filterValue' in b.dataset))return;
 const value=b.dataset.filterValue;
 // 连涨N天走专用 state 键（链式连续，payload 里 consec_profit 由 Python 端算好）
 if(value.startsWith('cp:')) state.ranges.consecProfit = value==='cp:1'?'':value;
 else if(key==='winner')state.win=value;else state.ranges[filterKey]=value;
 if(key==='concept') state.concept=value;
 state.page=1;closeFacetMenu();render();
});
document.addEventListener('click',e=>{if(!facetMenu.hidden&&!facetMenu.contains(e.target)&&!e.target.closest('.facet-toggle'))closeFacetMenu();});
document.addEventListener('keydown',e=>{if(e.key==='Escape'&&!facetMenu.hidden){const b=activeFacet;closeFacetMenu();b?.focus();}});
document.addEventListener('click', e => {
  const link = e.target.closest('.concept-link');
  if (!link) return;
  const c = link.dataset.concept || '';
  state.concept = state.concept === c ? '' : c;
  state.ranges.concept = state.concept;
  state.page = 1;
  render();
});
$('conceptClear').addEventListener('click', () => {
  state.concept = '';
  state.ranges.concept = '';
  state.page = 1;
  render();
});

// 底部更新信息 + 一键更新
const UPDATE_API = 'https://up.legaga.top';
const updatedAt = $('updatedAt');
const latestDate = $('latestDate');
const refreshBtn = $('refreshBtn');
const updateMsg = $('updateMsg');
updatedAt.textContent = DATA.generated_at || '—';
latestDate.textContent = (DATA.dates && DATA.dates.length) ? DATA.dates[DATA.dates.length - 1] : '—';
const sleep = ms => new Promise(r => setTimeout(r, ms));
function setUpdateMsg(t) { updateMsg.textContent = t; }
async function pageEtag() {
  try {
    const r = await fetch(location.pathname, { method: 'HEAD', cache: 'no-store' });
    return r.headers.get('etag') || r.headers.get('last-modified') || '';
  } catch (e) {
    return '';
  }
}
async function waitForDeploy(beforeEtag) {
  if (!beforeEtag) {
    setUpdateMsg('更新完成，正在加载最新页面…');
    await sleep(30000);
    location.replace(location.pathname + '?v=' + Date.now());
    return;
  }
  for (let i = 0; i < 24; i++) {
    await sleep(5000);
    const nowEtag = await pageEtag();
    if (nowEtag && nowEtag !== beforeEtag) {
      setUpdateMsg('更新完成，正在加载最新页面…');
      await sleep(8000);
      location.replace(location.pathname + '?v=' + Date.now());
      return;
    }
    setUpdateMsg(`更新完成，等待页面部署…（${i + 1}/24）`);
  }
  setUpdateMsg('更新任务已完成，但页面尚未切换，请稍后手动刷新');
  refreshBtn.disabled = false;
}
async function pollUpdate(runId, beforeEtag) {
  for (let i = 0; i < 120; i++) {
    await sleep(5000);
    let s;
    try {
      const r = await fetch(`${UPDATE_API}/status?id=${encodeURIComponent(runId)}`, { cache: 'no-store' });
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      s = await r.json();
    } catch (e) {
      setUpdateMsg('更新状态查询失败，正在重试…');
      continue;
    }
    if (s.status === 'completed') {
      if (s.conclusion === 'success') {
        return waitForDeploy(beforeEtag);
      }
      setUpdateMsg(`更新失败（${s.conclusion || '未知原因'}），请稍后重试`);
      refreshBtn.disabled = false;
      return;
    }
    setUpdateMsg(`正在更新…（${s.status || '排队中'}）`);
  }
  setUpdateMsg('更新耗时较长，请稍后刷新页面查看');
  refreshBtn.disabled = false;
}
async function startUpdate() {
  if (refreshBtn.disabled) return;
  const day = new Date().getDay();
  if (day === 0 || day === 6) {
    setUpdateMsg(`今天是周末，非交易日，数据不更新；当前数据生成于 ${updatedAt.textContent}`);
    return;
  }
  refreshBtn.disabled = true;
  setUpdateMsg('正在请求云端更新全部数据…');
  const beforeEtag = await pageEtag();
  try {
    const r = await fetch(`${UPDATE_API}/update`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ mode: 'close' })
    });
    let res = {};
    try { res = await r.json(); } catch (e) {}
    if (!r.ok || !res.ok) {
      if (res.error === 'running' && res.run && res.run.id) {
        setUpdateMsg('云端正在更新，等待完成…');
        return pollUpdate(res.run.id, beforeEtag);
      }
      throw new Error(res.message || res.error || `HTTP ${r.status}`);
    }
    if (res.run && res.run.id) {
      setUpdateMsg('已提交更新任务，等待云端执行…');
      return pollUpdate(res.run.id, beforeEtag);
    }
    setUpdateMsg('已提交更新任务，请稍后刷新页面');
    refreshBtn.disabled = false;
  } catch (e) {
    setUpdateMsg(`更新请求失败：${e.message || '网络错误'}，请稍后重试`);
    refreshBtn.disabled = false;
  }
}
refreshBtn.addEventListener('click', startUpdate);
(() => {
  const HASH = 'b74369740a48edd315d66684cd22a301beb95d778f4bbf01ba6da5ab216d2238';
  const KEY = 'chip5d_ok';
  const gate = document.getElementById('gate');
  const pwd = document.getElementById('gatePwd');
  const btn = document.getElementById('gateBtn');
  const err = document.getElementById('gateErr');
  const hide = () => {
    gate.classList.add('hidden');
    document.body.style.overflow = '';
    setTimeout(() => document.getElementById('q')?.focus(), 30);
  };
  async function digest(s) {
    if (!window.crypto?.subtle) throw new Error('当前浏览器不支持安全校验，请用 https 打开');
    const buf = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(s));
    return Array.from(new Uint8Array(buf)).map(b => b.toString(16).padStart(2, '0')).join('');
  }
  async function check() {
    err.textContent = '';
    const v = pwd.value;
    if (!v) { err.textContent = '请输入密码'; return; }
    try {
      const h = await digest(v);
      if (h === HASH) {
        try { sessionStorage.setItem(KEY, '1'); } catch (e) {}
        hide();
      } else {
        err.textContent = '密码错误';
        pwd.value = '';
        pwd.focus();
      }
    } catch (e) {
      err.textContent = e.message || '校验失败';
    }
  }
  let unlocked = false;
  try { unlocked = sessionStorage.getItem(KEY) === '1'; } catch (e) {}
  if (unlocked) { hide(); } else { document.body.style.overflow = 'hidden'; setTimeout(() => pwd.focus(), 60); }
  btn.addEventListener('click', check);
  pwd.addEventListener('keydown', e => { if (e.key === 'Enter') check(); });
})();
render();
</script>
</body>
</html>"""

    price_options = "".join(f'<option value="{n}:{n+1}">{n}–{n+1}元</option>' for n in range(0, 8))
    concept_options = "".join(f'<option value="{__import__('html').escape(c, quote=True)}">{__import__('html').escape(c)}</option>' for c in sorted({x['concept'] for x in stocks if x['concept']}))
    html = (html.replace("__PRICE_OPTIONS__", price_options)
            .replace("__CONCEPT_OPTIONS__", concept_options)
            .replace("__HEAD_DATES__", head_dates)
            .replace("__CONCEPT__", concept_panel)
            .replace("__DAY_HEADERS__", day_headers)
            .replace("__DATA__", data_json))
    OUT.write_text(html, encoding="utf-8")
    print(f"OK stocks={len(stocks)} pages={(len(stocks)+PAGE_SIZE-1)//PAGE_SIZE} out={OUT} size={OUT.stat().st_size/1024/1024:.2f}MB")
    print(f"missing={missing_count} streak2={streak2} flow2={flow2}")
    print("dates", dates)


if __name__ == "__main__":
    main()



