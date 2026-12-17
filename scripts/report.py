"""生成本期 GEO 报告：Markdown + 自包含 HTML，并和上一期对比出 delta。

产物：
  work/<slug>/reports/<日期>/report.md
  work/<slug>/reports/<日期>/report.html
  work/<slug>/reports/latest.md（软链接式副本，方便 Claude 每次直接读）
"""

from __future__ import annotations

import html
import re
from pathlib import Path

import geolib as G

GRADE_NOTE = {"A": "可直接被引用", "B": "基本可用", "C": "需要改造", "D": "等于不存在"}

# 第 13.4 节 HTML 安全：链接只放行安全协议，防止 javascript: 等注入。
_SAFE_URL_PREFIXES = ("http://", "https://", "mailto:", "#", "/")
# 第 13.4 节：报告不得泄露密钥；对常见密钥形态做脱敏（在已 html.escape 的文本上匹配）。
_SECRET_PATTERNS = (
    re.compile(r"sk-[A-Za-z0-9_\-]{8,}"),
    re.compile(r"(?i)(api[_-]?key|token|secret|password)\s*[:=]\s*[A-Za-z0-9_\-]{6,}"),
    re.compile(r"(?i)bearer\s+[A-Za-z0-9_\-\.]{8,}"),
)
# 第 13.4 节：报告不得泄露不必要的本地绝对路径（Windows 盘符 / Unix home 等）。
_LOCAL_PATH_PATTERNS = (
    # 负向后顾：盘符字母前不得是字母/数字，避免把 https:// 里的 s:// 当成本地盘符。
    re.compile(r"(?<![A-Za-z0-9])[A-Za-z]:[\\/][^\s<>\"']+"),
    re.compile(r"/(?:home|Users|root|var|tmp|opt|mnt)/[^\s<>\"']+"),
)


def safe_url(url: str) -> bool:
    """链接协议白名单（13.4）：拒绝 javascript:/data:/vbscript: 等危险协议。"""
    u = (url or "").strip().lower()
    return u.startswith(_SAFE_URL_PREFIXES) or bool(re.match(r"^https?://", u))


def redact_secrets(s: str) -> str:
    """密钥脱敏（13.4）：对用户内容里的常见密钥形态打码。"""
    for pat in _SECRET_PATTERNS:
        s = pat.sub("[REDACTED]", s)
    return s


def redact_local_paths(s: str) -> str:
    """本地路径打码（13.4）：隐藏不必要的本地绝对路径，避免泄露目录结构。"""
    for pat in _LOCAL_PATH_PATTERNS:
        s = pat.sub("[本地路径已隐藏]", s)
    return s


def sanitize(s: str) -> str:
    """HTML 文本统一净化入口（13.4）：转义 + 密钥脱敏 + 本地路径打码。"""
    return redact_local_paths(redact_secrets(html.escape(s)))


def cell(s) -> str:
    """表格单元格转义：竖线会破 Markdown 表格，换行同理。"""
    return re.sub(r"\s+", " ", str(s)).replace("|", "／").strip()


def prev_metrics(pdir: Path, current: str):
    files = sorted((pdir / "metrics").glob("*.json"))
    files = [f for f in files if f.stem != current]
    return G.read_json(files[-1], None) if files else None


def prev_audit(pdir: Path):
    hist = sorted((pdir / "history").glob("audit-*.json"))
    return G.read_json(hist[-1], None) if hist else None


def delta(cur, prev, pct=False):
    if prev is None or cur is None:
        return ""
    d = cur - prev
    if abs(d) < 1e-9:
        return " (持平)"
    arrow = "↑" if d > 0 else "↓"
    return f" ({arrow}{abs(d)*100:.1f}pp)" if pct else f" ({arrow}{abs(d):.1f})"


def pct(v):
    """指标 None = 未测（比如该平台只采了点名品牌的验证题），不编数。"""
    return f"{v:.0%}" if isinstance(v, (int, float)) else "未测"


def collect_todos(audit: dict, top: int = 20) -> list[dict]:
    """把页面级 issue 汇总成按优先级排好的待办。"""
    buckets: dict[tuple[str, str], list[str]] = {}
    for issue in audit.get("site_issues", []):
        pri, _, body = issue.partition(" ")
        buckets.setdefault((pri, body), []).append("站点级")
    for p in audit.get("pages", []):
        for issue in p.get("issues", []):
            pri, _, body = issue.partition(" ")
            buckets.setdefault((pri, body), []).append(p["url"])
    todos = [
        {"priority": k[0], "action": k[1], "affected": len(v), "examples": v[:3]}
        for k, v in buckets.items()
    ]
    order = {"P0": 0, "P1": 1, "P2": 2}
    todos.sort(key=lambda t: (order.get(t["priority"], 9), -t["affected"]))
    return todos[:top]


def _bench_section(cn_domains: dict[str, int]) -> str:
    """把本期国内信源和 CN-GEO 全国大盘对照，指出高杠杆缺口。"""
    import benchmark

    b = benchmark.compare(cn_domains)
    L = ["#### 与全国大盘对照", "",
         f"CN-GEO 实测的 15 个「跨平台通吃」信源里，本期你占了 **{len(b['cross_platform_covered'])}/15**"
         f"（{b['coverage_rate']:.0%}）。这类域名覆盖全部 11 个平台端，一次投入全平台受益。", ""]

    if b["cross_platform_missing"]:
        L += ["**还没占到的（按全国引用量排序，越靠前越该先做）**：", "",
              "| 域名 | 类型 | 全国引用量 |", "|---|---|---:|"]
        for m in b["cross_platform_missing"][:10]:
            L.append(f"| `{m['domain']}` | {m['category']} | {m['national_citations']:,} |")
        L.append("")

    if b["ecosystem_gaps"]:
        L += ["**平台生态门槛未跨过**（不进这些站，对应平台基本进不去）：", ""]
        for g in b["ecosystem_gaps"]:
            L.append(f"- `{g['domain']}` — {g['why']}")
        L.append("")

    if b["high_position_hits"]:
        L += ["**已占到且引用位置靠前的**（值得加码）：", ""]
        for h in b["high_position_hits"]:
            L.append(f"- `{h['domain']}`（全国平均引用位置 {h['position']}，本期被引 {h['your_citations']} 次）")
        L.append("")

    L += ["> 提醒：**品牌官网类信源只占全库引用的 1.37%**。官网是事实源不是引用源，",
          "> 把力气从「官网再优化」转到「外部信源」通常回报更高。依据见 `references/cn-source-ranking.md`。", ""]
    return "\n".join(L)


def build_markdown(cfg, audit, metrics, prev_m, prev_a, todos) -> str:
    b = cfg["brand"]
    L = []
    A = L.append
    A(f"# {b['name']} · GEO 执行报告 · {G.today()}")
    A("")
    A(f"- 官网：{b['site']}")
    A(f"- 市场：{ {'cn':'国内','global':'海外','both':'国内+海外'}.get(cfg.get('market','cn'), cfg.get('market')) }")
    A(f"- 本期抓取：{audit['page_count']} 页；站点均分 **{audit['avg_score']}**"
      + (delta(audit["avg_score"], prev_a["avg_score"]) if prev_a else " （首期基线）"))
    A("")

    A("## 一、结论先行")
    A("")
    p0 = [t for t in todos if t["priority"] == "P0"]
    if p0:
        A("本期必须先解决的 P0：")
        for t in p0[:5]:
            A(f"- **{t['action']}** — 影响 {t['affected']} 处")
    else:
        A("- 没有 P0 阻塞项，重心转向内容抽取块和外部信源建设。")
    A("")
    if metrics and metrics.get("platforms"):
        for mk, mk_name in (("cn", "国内"), ("global", "海外")):
            pool = [(p, m) for p, m in metrics["platforms"].items()
                    if m.get("market", "cn") == mk]
            if not pool:
                continue
            rows = [(p, m) for p, m in pool if m.get("mention_rate") is not None]
            if not rows:
                A(f"- {mk_name}：未测")
                continue
            best = max(rows, key=lambda x: x[1]["mention_rate"])
            worst = min(rows, key=lambda x: x[1]["mention_rate"])
            if len(rows) < 2 or best[1]["mention_rate"] == worst[1]["mention_rate"]:
                A(f"- {mk_name}：各平台提及率无差异或样本不足，不下结论")
                continue
            A(f"- {mk_name}最好：**{best[1].get('label', best[0])}**（提及率 {best[1]['mention_rate']:.0%}）；"
              f"最弱：**{worst[1].get('label', worst[0])}**（{worst[1]['mention_rate']:.0%}）")
    A("")

    A("## 二、站点技术底座")
    A("")
    s = audit.get("site", {})
    A("| 检查项 | 结果 |")
    A("|---|---|")
    A(f"| sitemap.xml | {'有（' + str(s.get('sitemap_url_count', 0)) + ' 条 URL）' if s.get('has_sitemap') else '**无**'} |")
    A(f"| llms.txt | {'有' if s.get('has_llms_txt') else '**无**'} |")
    A(f"| robots 封禁 AI 抓取器 | {'、'.join(s.get('ai_bots_blocked') or []) or '无'} |")
    probe = s.get("ai_ua_probe") or {}
    if probe or s.get("ai_ua_blocked"):
        bad = s.get("ai_ua_blocked") or []
        A(f"| WAF/UA 差异探测 | {'**拒绝 ' + '、'.join(bad) + '**' if bad else f'实测放行 {len(probe)} 个 AI 爬虫 UA'} |")
    A(f"| 页面可访问率 | {s.get('pages_ok', 0)}/{s.get('pages_crawled', 0)} |")
    lc = audit.get("language_coverage") or {}
    if lc:
        lang_line = f"中文 {lc.get('zh_pages', 0)} 页 / 英文 {lc.get('en_pages', 0)} 页"
        if lc.get("ja_pages", 0) > 0:
            lang_line += f" / 日文 {lc['ja_pages']} 页"
        A(f"| 有效内容页语言 | {lang_line} |")
    A("")
    if audit.get("site_issues"):
        for i in audit["site_issues"]:
            A(f"- {i}")
        A("")

    A("## 三、页面 GEO 体检")
    A("")
    gd = audit["grade_distribution"]
    A("| 等级 | 页数 | 含义 |")
    A("|---|---:|---|")
    for g in "ABCD":
        A(f"| {g} | {gd.get(g, 0)} | {GRADE_NOTE[g]} |")
    A("")
    A("最需要改造的页面（分数从低到高）：")
    A("")
    A("| 分数 | 词数 | 缺失抽取块 | 页面 |")
    A("|---:|---:|---|---|")
    for p in audit["pages"][:12]:
        miss = "、".join([k for k, v in p["blocks"].items() if not v]) or "—"
        label = cell(p["title"] or p["url"])[:40]
        A(f"| {p['score']} | {p['word_count']} | {miss} | [{label}]({p['url']}) |")
    A("")
    A("全站抽取块缺口（GEO 最大的杠杆点）：")
    A("")
    A("| 抽取块 | 缺失页数 | 实测增益 |")
    A("|---|---:|---|")
    gain = {"数字事实": "+61.6%", "定义": "+57.3%", "对比": "+55.3%", "操作步骤": "+41.2%", "FAQ": "无显著增益，但利于问答召回"}
    for g in audit["block_gap"]:
        A(f"| {g['block']} | {g['missing_pages']}/{g['total']} | {gain.get(g['block'], '—')} |")
    A("")

    A("## 四、AI 答案可见性")
    A("")
    if not metrics or not metrics.get("platforms"):
        A("本期没有采样数据。API 平台配好 Key 后跑 `sample`，网页端平台用 `sample-sheet` 导出人工采样表。")
        A("")
    else:
        stale = metrics.get("date") and metrics["date"] != G.today()
        A(f"样本量 {metrics['sample_count']} 条 / 问题 {metrics['question_count']} 个"
          + (f"，采样日期 **{metrics['date']}**（非本期，体检与采样节奏不同步属正常）。" if stale else "。"))
        A("")
        A("> 国内和海外是两套独立战场，指标分开算、不合并平均。"
          "同一平台的 API 与网页端、Web 与 App 也各记各的。")
        A("")
        # 国内 / 海外分开成表：跨市场求平均没有任何解释力
        for mk, mk_name in (("cn", "国内"), ("global", "海外")):
            rows = {p: m for p, m in metrics["platforms"].items() if m.get("market", "cn") == mk}
            if not rows:
                continue
            A(f"### {mk_name}市场")
            A("")
            A("**无提示可见性**（问题里不出现品牌名，考的是 AI 会不会主动想到你）：")
            A("")
            A("| 平台 | 样本 | 提及率 | 首位率 | Top3 | 均排名 | 引用官网率 |")
            A("|---|---:|---:|---:|---:|---:|---:|")
            for plat, m in rows.items():
                pm = (prev_m or {}).get("platforms", {}).get(plat, {})
                A(f"| {cell(m.get('label', plat))} | {m['samples']} "
                  f"| {pct(m.get('mention_rate'))}{delta(m.get('mention_rate'), pm.get('mention_rate'), True)} "
                  f"| {pct(m.get('top1_rate'))} | {pct(m.get('top3_rate'))} "
                  f"| {m['avg_rank'] or '—'} | {pct(m.get('own_domain_cite_rate'))} |")
            A("")
            probes = {p: m["probe"] for p, m in rows.items() if (m.get("probe") or {}).get("samples")}
            if probes:
                A("**品牌认知**（直接点名品牌提问，考的是 AI 认不认识你、答得对不对）：")
                A("")
                A("| 平台 | 样本 | 认出品牌 | 引用官网 |")
                A("|---|---:|---:|---:|")
                for plat, pr in probes.items():
                    A(f"| {cell(rows[plat].get('label', plat))} | {pr['samples']} "
                      f"| {pr['recognized_rate']:.0%} | {pr['own_domain_cite_rate']:.0%} |")
                A("")
                A("> 这两张表必须分开看。点名提问时答案必然复述品牌名，混进提及率就是假阳性。")
                A("")

            comp: dict[str, int] = {}
            doms: dict[str, int] = {}
            for m in rows.values():
                for k, v in m["competitor_mentions"].items():
                    comp[k] = comp.get(k, 0) + v
                for k, v in m["top_cited_domains"].items():
                    doms[k] = doms.get(k, 0) + v
            if comp:
                A(f"{mk_name}竞品被提及次数：" + "、".join(f"{k} {v}" for k, v in sorted(comp.items(), key=lambda x: -x[1])[:10]))
                A("")
            if doms:
                A(f"{mk_name} AI 实际引用的信源域名 Top（这就是你该去铺内容的地方）：")
                A("")
                for k, v in sorted(doms.items(), key=lambda x: -x[1])[:15]:
                    A(f"- `{k}` × {v}")
                A("")
            if mk == "cn" and doms:
                A(_bench_section(doms))

    A("## 五、本期待办")
    A("")
    A("| 优先级 | 动作 | 影响面 | 示例 |")
    A("|---|---|---:|---|")
    for t in todos:
        ex = t["examples"][0] if t["examples"] else ""
        ex = ex if ex == "站点级" else f"[链接]({ex})"
        A(f"| {t['priority']} | {cell(t['action'])} | {t['affected']} | {ex} |")
    A("")
    A("---")
    A("")
    A(f"评分口径见 `references/method.md`。生成时间 {G.now_iso()}。")
    return "\n".join(L)


def _v12_score_section(score: dict | None) -> list[str]:
    """V1.2 14.8：展示 BGS/GRS/GAS/综合分/状态/版本/样本量。只读已落盘评分，不计算。"""
    L = ["## 六、GEO 评分与追溯（V1.2）", ""]
    if not score:
        L += ["> 尚无落盘评分。运行 `geo.py score run --slug <项目>` 生成后再看本节。", ""]
        return L
    score_v = score.get("score_version") or "—"
    status = score.get("status") or "—"
    # 规则 5：计算态 status 与输入完整性态 input_completeness_status 为两个独立维度，
    # 必须同时展示，避免只显示 SCORED 造成"证据完整"的误解。仅展示已落盘字段，不计算。
    ic_status = score.get("input_completeness_status") or "—"
    L += [f"- 评分版本：`{cell(score_v)}`；计算状态 status：**{cell(status)}**；"
          f"输入完整性状态 input_completeness_status：**{cell(ic_status)}**；"
          f"样本量：{score.get('sample_count', 0)}"
          + (f"；样本集版本：`{cell(score['sample_set_version'])}`" if score.get("sample_set_version") else ""), ""]
    if ic_status not in ("SCORED", "—"):
        L += [f"> 提示：计算态为 {cell(status)} 不代表证据完整；输入完整性为 {cell(ic_status)}，部分维度未测。", ""]
    L += ["| 维度 | 分数 | 口径 |", "|---|---:|---|"]
    dims_def = {
        "bgs": "BGS 品牌可见性（第 11.2 节）",
        "grs": "GRS 搜索就绪度（第 11.3 节）",
        "gas": "GAS 信源权威度（第 11.4 节）",
        "overall": "综合 GEO 指数 = 0.60BGS+0.25GRS+0.15GAS（第 11.5 节）",
    }
    for k in ("bgs", "grs", "gas", "overall"):
        v = score.get(k)
        L.append(f"| {dims_def[k]} | {v if isinstance(v, (int, float)) else '未测'} | {cell(dims_def[k])} |")
    L += ["", "> 综合分不替代三个分项；缺失维度记「未测」而非 0，权重重新归一后复算（第 11.7 节）。", ""]
    # 13.3 证据追溯链
    L += ["**追溯链**（13.3）：评分 → 评分维度 → 分析结果 → 证据 → 原始回答 → 采样记录。", ""]
    dims = score.get("dimensions") or {}
    if dims:
        L += ["| 维度 | 已测分项 |", "|---|---|"]
        for name, d in dims.items():
            if isinstance(d, dict):
                measured = ", ".join(f"{k}={v}" for k, v in d.items()
                                     if isinstance(v, (int, float)))
                L.append(f"| {cell(name)} | {cell(measured) or '—'} |")
        L.append("")
    return L


def _v12_recommendation_section(metrics: dict | None) -> list[str]:
    """V1.2 阶段7目标：展示品牌提及与推荐分析。只读 metrics 已有字段，无则未测。"""
    L = ["## 七、品牌提及与推荐分析（V1.2）", ""]
    plats = (metrics or {}).get("platforms") or {}
    if not plats:
        L += ["> 无采样聚合数据，品牌提及/推荐列为未测。", ""]
        return L
    L += ["| 平台 | 样本 | 提及率 | 推荐率(R4/R5) | 首选率(R5) | 引用官网率 |",
          "|---|---:|---:|---:|---:|---:|"]
    for plat, m in plats.items():
        def show(key):
            v = m.get(key)
            return f"{v:.0%}" if isinstance(v, (int, float)) else "未测"
        L.append(f"| {cell(m.get('label', plat))} | {m.get('samples', 0)} "
                 f"| {show('mention_rate')} | {show('recommend_rate')} "
                 f"| {show('first_choice_rate')} | {show('own_domain_cite_rate')} |")
    L += ["", "> 推荐率基于 R0–R5 分级；旧样本无标注时记未测，不拿首次出现位置冒充推荐。", ""]
    return L


def _v12_evidence_section(evidence: list) -> list[str]:
    """V1.2 14.8：展示证据。只读落盘 Evidence，按等级汇总并列可追溯来源。"""
    L = ["## 八、引用与信源 / 证据（V1.2）", ""]
    if not evidence:
        L += ["> 暂无结构化证据。运行采样后由Evidence记录沉淀。", ""]
        return L
    grades: dict[str, int] = {}
    for e in evidence:
        g = e.get("evidence_grade") if isinstance(e, dict) else None
        if g:
            grades[g] = grades.get(g, 0) + 1
    L += ["证据等级分布（第 9.4 节 A–E）：", ""]
    L += ["| 等级 | 条数 |", "|---|---:|"]
    for g in "ABCDE":
        if g in grades:
            L.append(f"| {g} | {grades[g]} |")
    L += ["", "证据来源（HTML 渲染时统一转义，密钥已脱敏）：", ""]
    L += ["| 等级 | 来源 |", "|---|---|"]
    for e in evidence[:30]:
        if not isinstance(e, dict):
            continue
        url = cell(e.get("source_url", ""))
        link = f"[{cell(url)}]({url})" if url and safe_url(url) else (url or "—")
        L.append(f"| {cell(e.get('evidence_grade', '—'))} | {link} |")
    L.append("")
    return L


def _v12_experiment_section(experiment: dict | None) -> list[str]:
    """V1.2 14.8/13.2-12：展示 DID、效果量、置信区间、样本量、假设与限制。不重算。"""
    L = ["## 九、实验效果评估（V1.2）", ""]
    if not experiment or not experiment.get("results"):
        L += ["> 尚无实验结果。实验为 P1 能力，需在完成至少一轮前后采样后由 EvaluationService 生成。", ""]
        return L
    cond = experiment.get("conditions") or {}
    L += [f"- 处理组：{cell(', '.join(cond.get('treatment_group', []))) or '—'}；"
          f"对照组：{cell(', '.join(cond.get('control_group', []))) or '—'}", ""]
    L += ["| 指标 | DID 点估计 | 处理组变化 | 对照组变化 | 95% CI | 显著性 | 稳定性 |",
          "|---|---:|---|---|---|---|---|"]
    for name, r in (experiment.get("results") or {}).items():
        did = r.get("did") or {}
        ci = r.get("confidence_interval") or {}
        es = r.get("effect_size") or {}
        def fmt_change(x, key):
            if not isinstance(x, dict):
                return "未测"
            v = x.get(key)
            return f"{v}{x.get('unit','')}" if isinstance(v, (int, float)) else "未测"
        t_abs = es.get("treatment_absolute")
        c_abs = es.get("control_absolute")
        pt = did.get("point")
        ci_txt = (f"[{ci['ci_low']}, {ci['ci_high']}]"
                  if ci.get("ci_low") is not None else "不可估计")
        sig = "显著" if ci.get("significant") else ("不显著" if ci.get("significant") is False else "未判定")
        stab = "稳定" if (r.get("stability") or {}).get("stable") else "不稳定"
        L.append(f"| {cell(name)} | {pt if isinstance(pt,(int,float)) else '未测'} "
                 f"| {fmt_change(t_abs,'delta')} | {fmt_change(c_abs,'delta')} "
                 f"| {ci_txt} | {sig} | {stab} |")
    L += ["", "**实验假设与限制（12.7，必须披露）**：", ""]
    for a in experiment.get("assumptions") or []:
        if isinstance(a, dict):
            L.append(f"- {cell(a.get('description',''))}")
    for lim in experiment.get("limitations") or []:
        L.append(f"- {cell(lim)}")
    if experiment.get("causal_disclaimer"):
        L += ["", f"> {cell(experiment['causal_disclaimer'])}"]
    L.append("")
    return L


def _v12_limitations_section(score: dict | None, evidence: list,
                             experiment: dict | None) -> list[str]:
    """V1.2 13.2-13：数据与方法限制，集中披露不确定性。"""
    L = ["## 十、数据与方法限制（V1.2）", ""]
    items = []
    if not score:
        items.append("未生成 GEO 评分，三相维度均为未测。")
    elif score.get("status") == "PROVISIONAL":
        items.append(f"评分为暂定（PROVISIONAL）：样本量 {score.get('sample_count', 0)} 或数据完整性不足。")
    elif score.get("status") == "NOT_MEASURED":
        items.append("评分状态为 NOT_MEASURED：缺少必要数据，无法计算。")
    # 规则 5：输入完整性态独立于计算态披露；status=SCORED 但证据不完整时须点明。
    ic = score.get("input_completeness_status") if score else None
    if ic and ic != "SCORED":
        items.append(f"输入完整性状态为 {ic}：部分维度未测，计算态为 "
                     f"{score.get('status', '—')} 不代表证据完整。")
    if not evidence:
        items.append("缺少结构化证据，引用与事实结论不足以追溯。")
    if not experiment:
        items.append("未开展前后对照实验，无法评估优化因果效果。")
    items += [
        "国内与海外、API 与网页端为独立采样口径，不合并平均。",
        "点名品牌的问题不并入无提示可见性，避免假阳性。",
        "DID 为观察性估计，依赖平行趋势等假设，不能仅凭前后差异宣称因果效果。",
    ]
    for it in items:
        L.append(f"- {cell(it)}")
    L.append("")
    return L


def build_v12_sections(*, score: dict | None = None, metrics: dict | None = None,
                       evidence: list | None = None, experiment: dict | None = None) -> str:
    """生成 V1.2 追加章节（六~十）。全部为只读展示，不计算评分、不修改输入。

    输入均可缺省：无数据时对应章节明确标注未测，保证历史项目可正常渲染。
    """
    L = []
    L += _v12_score_section(score)
    L += _v12_recommendation_section(metrics)
    L += _v12_evidence_section(evidence or [])
    L += _v12_experiment_section(experiment)
    L += _v12_limitations_section(score, evidence or [], experiment)
    return "\n".join(L)


def market_avg_cards(metrics) -> list[tuple[str, str]]:
    """国内/海外平均提及率分开两张卡，各按各市场非 None 值平均；全 None 显示未测。"""
    cards = []
    if not metrics or not metrics.get("platforms"):
        return cards
    for mk, mk_name in (("cn", "国内"), ("global", "海外")):
        pool = [m for m in metrics["platforms"].values() if m.get("market", "cn") == mk]
        if not pool:
            continue
        rates = [m["mention_rate"] for m in pool if m.get("mention_rate") is not None]
        cards.append((f"{mk_name}平均提及率",
                      f"{sum(rates)/len(rates):.0%}" if rates else "未测"))
    return cards


CSS = """
/* 报告独立样式：色值与 scripts/ui.html 的 iOS 设计系统同源（Apple 语义色）。
   --positive 仅用于标记已达标/正向状态，--warn 标记缺失/负向状态。 */
:root{--bg:#fdfcfa;--fg:#1f2328;--mut:#6b7280;--line:#e5e1d8;--acc:#1f4e79;--warn:#b4451f;--positive:#248a3d;--card:#fff}
@media(prefers-color-scheme:dark){:root{--bg:#14161a;--fg:#e6e6e6;--mut:#9aa0a6;--line:#2c3037;--acc:#7fb3e0;--warn:#e08b5f;--positive:#30d158;--card:#1b1e23}}
:root[data-theme=dark]{--bg:#14161a;--fg:#e6e6e6;--mut:#9aa0a6;--line:#2c3037;--acc:#7fb3e0;--warn:#e08b5f;--positive:#30d158;--card:#1b1e23}
:root[data-theme=light]{--bg:#fdfcfa;--fg:#1f2328;--mut:#6b7280;--line:#e5e1d8;--acc:#1f4e79;--warn:#b4451f;--positive:#248a3d;--card:#fff}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--fg);font:16px/1.75 -apple-system,"PingFang SC","Hiragino Sans GB","Microsoft YaHei",sans-serif}
.wrap{max-width:920px;margin:0 auto;padding:40px 24px 96px}
h1{font-size:28px;margin:0 0 4px;letter-spacing:-.01em}
h2{font-size:20px;margin:44px 0 14px;padding-bottom:8px;border-bottom:2px solid var(--line);color:var(--acc)}
h3{font-size:16px;margin:26px 0 10px}
.sub{color:var(--mut);font-size:14px;margin-bottom:28px}
table{border-collapse:collapse;width:100%;margin:14px 0;font-size:14px}
th,td{border:1px solid var(--line);padding:8px 10px;text-align:left;vertical-align:top}
th{background:color-mix(in srgb,var(--acc) 8%,transparent);font-weight:600}
td.n,th.n{text-align:right;font-variant-numeric:tabular-nums}
.scroll{overflow-x:auto}
code{background:color-mix(in srgb,var(--fg) 8%,transparent);padding:1px 5px;border-radius:4px;font-size:13px}
a{color:var(--acc)}
ul{padding-left:22px}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px;margin:20px 0}
.card{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:14px 16px}
.card .k{font-size:12px;color:var(--mut)}
.card .v{font-size:26px;font-weight:650;font-variant-numeric:tabular-nums;line-height:1.3}
.p0{color:var(--warn);font-weight:700}
/* 达标/缺失状态着色：仅作用于明确的正向/负向标记，不改任何数据口径。 */
.pos{color:var(--positive);font-weight:600}
.neg{color:var(--warn);font-weight:600}
hr{border:0;border-top:1px solid var(--line);margin:36px 0}
"""


def md_to_html(md: str) -> str:
    """够用的 Markdown 子集渲染：标题/表格/列表/链接/粗体/行内码。"""
    def inline(s):
        # 13.4：先转义 + 脱敏 + 路径打码，最后只放行安全协议的链接。
        s = sanitize(s)
        def link(m):
            href = m.group(2)
            return f'<a href="{href}">{m.group(1)}</a>' if safe_url(href) else m.group(1)
        s = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", link, s)
        s = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", s)
        s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
        return s

    out, lines, i = [], md.split("\n"), 0
    while i < len(lines):
        ln = lines[i]
        if ln.startswith("|") and i + 1 < len(lines) and re.match(r"^\|[\s:|-]+\|$", lines[i + 1]):
            aligns = [c.strip() for c in lines[i + 1].strip("|").split("|")]
            head = [c.strip() for c in ln.strip("|").split("|")]
            cls = ["n" if a.endswith(":") else "" for a in aligns]  # ---: 表示右对齐数字列
            rows = []
            i += 2
            while i < len(lines) and lines[i].startswith("|"):
                rows.append([c.strip() for c in lines[i].strip("|").split("|")])
                i += 1
            th = "".join(f'<th class="{c}">{inline(h)}</th>' for h, c in zip(head, cls))
            tb = "".join("<tr>" + "".join(f'<td class="{c}">{inline(v)}</td>' for v, c in zip(r, cls)) + "</tr>" for r in rows)
            out.append(f'<div class="scroll"><table><thead><tr>{th}</tr></thead><tbody>{tb}</tbody></table></div>')
            continue
        if m := re.match(r"^(#{1,4})\s+(.*)", ln):
            lvl = len(m.group(1))
            out.append(f"<h{lvl}>{inline(m.group(2))}</h{lvl}>")
        elif ln.startswith("- "):
            items = []
            while i < len(lines) and lines[i].startswith("- "):
                items.append(f"<li>{inline(lines[i][2:])}</li>")
                i += 1
            out.append("<ul>" + "".join(items) + "</ul>")
            continue
        elif ln.strip() == "---":
            out.append("<hr>")
        elif ln.strip():
            out.append(f"<p>{inline(ln)}</p>")
        i += 1
    body = "\n".join(out)
    body = body.replace("P0 ", '<span class="p0">P0</span> ')
    # 达标态着色（iOS 绿 --positive）：只在 HTML 渲染层做结构化锚定替换，
    # 保持 Markdown 源文件纯净（report.md/latest.md 不含任何标记）。
    # 仅匹配完整单元格/完整强调文本，避免误伤正文里的同名字样。
    def _pos_cell(m):
        return m.group(1) + '<span class="pos">' + m.group(2) + '</span>' + m.group(3)
    # sitemap / llms.txt 的"有"、WAF"实测放行"、SCORED 状态：
    body = re.sub(r'(<td\b[^>]*>)(有（\d+ 条 URL）|有|实测放行 \d+ 个 AI 爬虫 UA)(</td>)',
                  _pos_cell, body)
    body = re.sub(r'(<strong>)(SCORED)(</strong>)', _pos_cell, body)
    return body


def build_html(title: str, md: str, cards: list[tuple[str, str]]) -> str:
    # 13.4：卡片键值与标题同样走统一净化（转义 + 密钥 + 本地路径）。
    card_html = "".join(
        f'<div class="card"><div class="k">{sanitize(k)}</div>'
        f'<div class="v">{sanitize(v)}</div></div>' for k, v in cards)
    return (
        f"<!doctype html><html lang=zh-CN><head><meta charset=utf-8>"
        f'<meta name=viewport content="width=device-width,initial-scale=1">'
        f"<title>{sanitize(title)}</title><style>{CSS}</style></head><body><div class=wrap>"
        f'<div class="cards">{card_html}</div>{md_to_html(md)}</div></body></html>'
    )


def load_score(pdir: Path):
    """只读加载最新落盘评分（scores/*.json），无则 None。不计算评分。"""
    d = pdir / "scores"
    files = sorted(d.glob("*.json")) if d.exists() else []
    return G.read_json(files[-1], None) if files else None


def load_evidence(pdir: Path) -> list[dict]:
    """只读加载全部结构化证据（evidence/*.jsonl），跨日期合并。"""
    import geolib as _G  # read_jsonl 复用 core 存储口径
    d = pdir / "evidence"
    out: list[dict] = []
    if not d.exists():
        return out
    for f in sorted(d.glob("*.jsonl")):
        try:
            rows = _G.read_jsonl(f)
        except Exception:  # noqa: BLE001 - 单日证据损坏不阻断报告
            continue
        out.extend(r for r in rows if isinstance(r, dict))
    return out


def run(slug: str, *, experiment: dict | None = None,
        score: dict | None = None, evidence: list[dict] | None = None) -> Path:
    cfg = G.load_config(slug)
    pdir = G.project_dir(slug)
    audit = G.read_json(pdir / "audit.json")
    if not audit:
        G.die("缺 audit.json，先运行 audit")
    # 优先用当天的采样；没有就回退到最近一期，并在报告里标明日期。
    # （体检可以天天跑，采样通常两周一次，两者日期本来就不会总对齐）
    metrics = G.read_json(pdir / "metrics" / f"{G.today()}.json", None)
    if metrics is None:
        files = sorted((pdir / "metrics").glob("*.json")) if (pdir / "metrics").exists() else []
        metrics = G.read_json(files[-1], None) if files else None
    pm = prev_metrics(pdir, metrics["date"] if metrics else G.today())
    pa = prev_audit(pdir)

    todos = collect_todos(audit)
    md = build_markdown(cfg, audit, metrics, pm, pa, todos)

    # V1.2 阶段 7：追加评分/推荐/证据/实验/限制章节。只读已落盘数据，
    # 注入参数优先（供试点/调用方传入 EvaluationService 结果），不计算评分。
    score = score if score is not None else load_score(pdir)
    evidence = evidence if evidence is not None else load_evidence(pdir)
    md += "\n" + build_v12_sections(score=score, metrics=metrics,
                                    evidence=evidence, experiment=experiment)

    cards = [
        ("站点均分", str(audit["avg_score"])),
        ("抓取页数", str(audit["page_count"])),
        ("待改造页(C/D)", str(audit["grade_distribution"].get("C", 0) + audit["grade_distribution"].get("D", 0))),
        ("P0 待办", str(sum(1 for t in todos if t["priority"] == "P0"))),
    ]
    cards += market_avg_cards(metrics)
    if score:
        for k, label in (("overall", "综合GEO"), ("bgs", "BGS"), ("grs", "GRS"), ("gas", "GAS")):
            v = score.get(k)
            if isinstance(v, (int, float)):
                cards.append((label, f"{v:.1f}"))

    outdir = pdir / "reports" / G.today()
    outdir.mkdir(parents=True, exist_ok=True)
    (outdir / "report.md").write_text(md, "utf-8")
    (outdir / "report.html").write_text(build_html(f"{cfg['brand']['name']} GEO 报告 {G.today()}", md, cards), "utf-8")
    (pdir / "reports" / "latest.md").write_text(md, "utf-8")
    G.write_json(pdir / "todos.json", todos)

    # 归档本期 audit，供下期算 delta
    G.write_json(pdir / "history" / f"audit-{G.today()}.json",
                 {"avg_score": audit["avg_score"], "grade_distribution": audit["grade_distribution"],
                  "page_count": audit["page_count"], "date": G.today()})

    G.info(f"报告已生成 → {outdir/'report.html'}")
    return outdir / "report.html"
