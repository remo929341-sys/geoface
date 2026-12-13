"""AI 答案采样：把问题库打到各个引擎上，量化「品牌在 AI 答案里的可见性」。

三种采样模式，证据等级从高到低：
  api      有 API 的引擎直接跑（DeepSeek / 千问 / Kimi / 任意 OpenAI 兼容端点）
  browser  网页端/App 端由 Claude 用浏览器工具逐条采，结果 import 回来
  manual   导出问题清单，人工粘贴答案后 import

重要口径：API 结果 ≠ 网页端结果。同一产品 Web 与 App 的信源集合都有系统性差异
（CN-GEO 论文结论），所以每个平台+终端单独记录，绝不混算。

产物：work/<slug>/samples/<日期>.jsonl + work/<slug>/metrics/<日期>.json
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from urllib.parse import urlparse

import requests

import geolib as G

# 平台注册表：code -> 配置。market 决定这个平台该问哪一套问题库。
# 观测集合（2026-07 定）：国内 = 智谱GLM/豆包/DeepSeek/Kimi/MiniMax/纳米AI/百度AI；
# 海外 = Gemini/ChatGPT/Claude/Grok/Perplexity。纳米AI、百度AI 无公开 API，走人工采样。
PROVIDERS = {
    # ---------------- 国内 ----------------
    "glm": {
        "name": "智谱GLM", "market": "cn",
        "base": "https://open.bigmodel.cn/api/paas/v4",
        # 采样默认用各家的轻量档：测的是「模型认不认识这个品牌」，不是推理质量，口径一致优先。
        "model": "glm-4-flash",
        "model_env": "GLM_MODEL",
        "key_env": "ZHIPUAI_API_KEY",
        "search": False,
        "note": "OpenAI 兼容端点，不联网；智谱清言网页版联网行为需人工采",
    },
    "doubao": {
        # 火山方舟。联网要在控制台开通「内容插件」（console.volcengine.com/common-buy/CC_content_plugin）。
        # 没开通时自动降级成不联网采样，不会中断整期。
        "name": "豆包(方舟API)", "market": "cn",
        "protocol": "ark",
        "base": "https://ark.cn-beijing.volces.com/api/v3",
        "model": "doubao-seed-1-6-250615",
        "model_env": "ARK_MODEL",
        "key_env": "ARK_API_KEY",
        "search": True,
        "note": "开通内容插件后走 responses+web_search 并返回引用；否则退回参数化知识采样",
    },
    "deepseek": {
        "name": "DeepSeek", "market": "cn",
        "base": "https://api.deepseek.com/v1",
        "model": "deepseek-v4-flash",
        "model_env": "DEEPSEEK_MODEL",
        "key_env": "DEEPSEEK_API_KEY",
        "search": False,
        "note": "官方 API 不联网，测的是模型参数化知识里的品牌认知",
    },
    "kimi": {
        "name": "Kimi", "market": "cn",
        "base": "https://api.moonshot.cn/v1",
        "model": "kimi-k2-0905-preview",
        "model_env": "MOONSHOT_MODEL",
        "key_env": "MOONSHOT_API_KEY",
        "search": False,
        "note": "默认不联网；需要联网请在网页端采样",
    },
    "minimax": {
        "name": "MiniMax", "market": "cn",
        "base": "https://api.minimaxi.com/v1",
        "model": "MiniMax-M2",
        "model_env": "MINIMAX_MODEL",
        "key_env": "MINIMAX_API_KEY",
        "search": False,
        "note": "OpenAI 兼容端点，不联网；海螺 AI 网页版需人工采",
    },
    # ---------------- 海外 ----------------
    "gemini": {
        "name": "Gemini", "market": "global",
        "base": "https://generativelanguage.googleapis.com/v1beta/openai",
        "model": "gemini-2.5-flash",
        "model_env": "GEMINI_MODEL",
        "key_env": "GEMINI_API_KEY",
        "search": False,
        "note": "OpenAI 兼容端点不带 grounding；Google AI Overview 要在网页端采",
    },
    "openai": {
        "name": "OpenAI(ChatGPT)", "market": "global",
        "base": os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1"),
        "model": "gpt-4o-mini",
        "model_env": "OPENAI_MODEL",
        "key_env": "OPENAI_API_KEY",
        "search": False,
        "note": "Chat Completions 默认不联网；ChatGPT 网页版的搜索行为要另外采",
    },
    "claude": {
        # Anthropic 原生 Messages API：响应是 content 块列表，不是 OpenAI 的 choices，走专用协议。
        "name": "Claude", "market": "global",
        "protocol": "anthropic",
        "base": "https://api.anthropic.com/v1",
        "model": "claude-sonnet-5",
        "model_env": "ANTHROPIC_MODEL",
        "key_env": "ANTHROPIC_API_KEY",
        "search": False,
        "note": "API 不联网；Claude 网页版（开 Web Search）需人工采",
    },
    "grok": {
        "name": "Grok", "market": "global",
        "base": "https://api.x.ai/v1",
        "model": "grok-3-mini",
        "model_env": "GROK_MODEL",
        "key_env": "XAI_API_KEY",
        "search": False,
        "note": "xAI API，不联网；X 内嵌的 Grok 联网行为需在网页端采",
    },
    "perplexity": {
        "name": "Perplexity", "market": "global",
        "base": "https://api.perplexity.ai",
        "model": "sonar",
        "model_env": "PERPLEXITY_MODEL",
        "key_env": "PERPLEXITY_API_KEY",
        "search": True,
        "note": "原生联网并返回 citations，海外采样里证据质量最好的一个",
    },
}

# 没有公开联网问答 API 的平台，只能浏览器/人工采
MANUAL_ONLY = {
    "nano_ai": ("纳米AI搜索（360）", "cn"),
    "baidu": ("百度 AI 搜索", "cn"),
    "doubao_app": ("豆包 App / 网页版（与方舟 API 结果不同，需分开采）", "cn"),
    "chatgpt": ("ChatGPT 网页版（开 Search）", "global"),
    "claude_web": ("Claude 网页版（开 Web Search）", "global"),
    "google_aio": ("Google AI Overviews（搜索页顶部 AI 摘要，无则记「未触发」）", "global"),
    "metaso": ("秘塔AI搜索（引用为角标非链接，答案可采、引用常为 0 条）", "cn"),
}

# 买家意图分组：手动周检只查这几组就够了——商业价值最高、也最能反映「AI 推荐了谁」
BUYER_GROUPS = {"价格", "推荐", "比较", "替代"}


def market_of(platform: str) -> str:
    if platform in PROVIDERS:
        return PROVIDERS[platform]["market"]
    if platform in MANUAL_ONLY:
        return MANUAL_ONLY[platform][1]
    # 未识别的平台代码（多半是笔误）：绝不默认并入国内，标记 unknown 不进任何市场统计
    G.info(f"未识别的平台代码 {platform!r}，市场标记为 unknown（不进国内/海外统计）")
    return "unknown"


def label_of(platform: str) -> str:
    if platform in PROVIDERS:
        return PROVIDERS[platform]["name"]
    if platform in MANUAL_ONLY:
        return MANUAL_ONLY[platform][0]
    return platform


def questions_for(cfg: dict, platform: str) -> list[dict]:
    """问题按市场路由：中文问题不打海外平台，英文问题不打国内平台。

    问题没写 market 的，按项目 market 处理；项目是 both 时视为通用问题，两边都问。
    """
    m = market_of(platform)
    out = []
    for q in cfg.get("questions", []):
        qm = q.get("market") or cfg.get("market", "cn")
        if qm in ("both", m):
            out.append(q)
    return out


# 腾讯 TokenHub 等聚合网关：把 GLM/DeepSeek/Kimi/MiniMax 四个槽的请求地址
# 统一指向腾讯端点；Key 仍各槽读自己的 key_env（用户分别填四个独立 Key），
# 模型名仍各槽读自己的 model_env。不设端点变量时完全回落到原厂地址（零影响）。
TENCENT_BASE_ENV = "TENCENT_BASE_URL"
TENCENT_SLOTS = ("glm", "deepseek", "kimi", "minimax")


def _p_base(p: dict, platform: str) -> str:
    """调用时解析端点：腾讯共享端点优先，否则用注册表里的原厂地址。"""
    if platform in TENCENT_SLOTS and os.environ.get(TENCENT_BASE_ENV):
        return os.environ[TENCENT_BASE_ENV].strip().rstrip("/")
    return p["base"]


def _p_model(p: dict) -> str:
    """调用时解析模型：环境变量覆盖优先，否则用注册表默认。

    必须在调用时而不是 import 时解析——界面改完模型要立即生效，
    清掉覆盖也要能回落到出厂默认。"""
    menv = p.get("model_env")
    return (os.environ.get(menv) if menv else None) or p["model"]


def model_for(platform: str) -> str:
    return _p_model(PROVIDERS[platform])


def available(platform: str) -> bool:
    p = PROVIDERS.get(platform)
    return bool(p and os.environ.get(p["key_env"]))


# 所有「挑一个可用 LLM 干活」的模块（bootstrap/expand/generate）共用这一条候选链，
# 避免各写一份后悄悄漂移。顺序：便宜的国内引擎优先。
LLM_PREFS = ("deepseek", "glm", "doubao", "openai", "gemini")


def pick_llm(prefer: str | None = None):
    """按候选链返回第一个配了 Key 的平台；都没配返回 None。"""
    cands = [prefer] if prefer else list(LLM_PREFS)
    return next((c for c in cands if c and available(c)), None)


def ask_ark(p: dict, key: str, question: str, timeout: int) -> dict:
    """火山方舟。优先用 Responses API + web_search；账号没开通内容插件就降级成普通对话。"""
    H = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    try:
        r = requests.post(f"{p['base']}/responses", headers=H,
                          json={"model": _p_model(p), "input": question,
                                "tools": [{"type": "web_search"}]}, timeout=timeout)
        if r.status_code == 200:
            d = r.json()
            answer, refs = "", []
            for item in d.get("output") or []:
                for c in item.get("content") or []:
                    if c.get("type") in ("output_text", "text"):
                        answer += c.get("text", "")
                    for ann in c.get("annotations") or []:
                        if ann.get("url"):
                            refs.append({"url": ann["url"], "title": ann.get("title", "")})
                for res in item.get("results") or []:
                    if isinstance(res, dict) and res.get("url"):
                        refs.append({"url": res["url"], "title": res.get("title", "")})
            if answer:
                seen = set()
                refs = [c for c in refs if not (c["url"] in seen or seen.add(c["url"]))]
                return {"ok": True, "answer": answer, "citations": refs,
                        "raw_model": _p_model(p), "searched": True}
        elif "ToolNotOpen" not in r.text:
            return {"ok": False, "answer": "", "error": f"HTTP {r.status_code}: {r.text[:300]}"}
    except Exception:  # noqa: BLE001
        pass  # 降级重试

    try:  # 降级：不联网的普通对话
        r = requests.post(f"{p['base']}/chat/completions", headers=H,
                          json={"model": _p_model(p),
                                "messages": [{"role": "user", "content": question}]}, timeout=timeout)
        if r.status_code != 200:
            return {"ok": False, "answer": "", "error": f"HTTP {r.status_code}: {r.text[:300]}"}
        d = r.json()
        return {"ok": True, "answer": d["choices"][0]["message"].get("content") or "",
                "citations": [], "raw_model": _p_model(p), "searched": False}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "answer": "", "error": f"{type(e).__name__}: {e}"}


def ask_anthropic(p: dict, key: str, question: str, timeout: int) -> dict:
    """Anthropic 原生 Messages API：响应是 content 块列表；安全分类器拒答走 stop_reason。"""
    delays = (1, 3)
    for attempt in range(len(delays) + 1):
        try:
            r = requests.post(
                f"{p['base']}/messages",
                headers={"x-api-key": key, "anthropic-version": "2023-06-01",
                         "content-type": "application/json"},
                # max_tokens 4096：品牌认知问答的自然长度以内，同时护住 120s 请求超时
                json={"model": _p_model(p), "max_tokens": 4096,
                      "messages": [{"role": "user", "content": question}]},
                timeout=timeout,
            )
            if r.status_code != 200:
                if (r.status_code == 429 or r.status_code >= 500) and attempt < len(delays):
                    time.sleep(delays[attempt])
                    continue
                return {"ok": False, "answer": "", "error": f"HTTP {r.status_code}: {r.text[:300]}"}
            d = r.json()
            if d.get("stop_reason") == "refusal":
                return {"ok": False, "answer": "", "error": "安全分类器拒答（stop_reason=refusal）"}
            answer = "".join(b.get("text", "") for b in d.get("content", [])
                             if b.get("type") == "text")
            return {"ok": True, "answer": answer, "citations": [],
                    "raw_model": d.get("model", _p_model(p))}
        except requests.exceptions.Timeout as e:
            if attempt < len(delays):
                time.sleep(delays[attempt])
                continue
            return {"ok": False, "answer": "", "error": f"{type(e).__name__}: {e}"}
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "answer": "", "error": f"{type(e).__name__}: {e}"}


def ask(platform: str, question: str, timeout: int = 120) -> dict:
    p = PROVIDERS[platform]
    key = os.environ.get(p["key_env"])
    if not key:
        return {"ok": False, "answer": "", "error": f"缺少环境变量 {p['key_env']}"}
    if p.get("protocol") == "ark":
        return ask_ark(p, key, question, timeout)
    if p.get("protocol") == "anthropic":
        return ask_anthropic(p, key, question, timeout)
    body = {
        "model": _p_model(p),
        "messages": [{"role": "user", "content": question}],
        "temperature": 0.7,
    }
    body.update(p.get("extra", {}))
    # 部分腾讯模型（如 kimi-k2.6）只接受 temperature=1；按槽位覆盖，默认不变。
    if platform in TENCENT_SLOTS:
        tv = os.environ.get(f"TENCENT_TEMPERATURE_{platform.upper()}", "").strip()
        if tv:
            body["temperature"] = float(tv)
    # 共享网关（腾讯 TokenHub）开了联网搜索时，需要显式带开关；仅这几个槽生效。
    if platform in TENCENT_SLOTS and os.environ.get("TENCENT_WEB_SEARCH", "").strip() in ("1", "true", "yes"):
        body["web_search_options"] = {"enable": True}
    delays = (1, 3)  # 超时/429/5xx 指数退避重试 2 次；其他错误（4xx 等）不重试
    for attempt in range(len(delays) + 1):
        try:
            r = requests.post(
                f"{_p_base(p, platform)}/chat/completions",
                headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
                json=body,
                timeout=timeout,
            )
            if r.status_code != 200:
                err = {"ok": False, "answer": "", "error": f"HTTP {r.status_code}: {r.text[:300]}"}
                if (r.status_code == 429 or r.status_code >= 500) and attempt < len(delays):
                    time.sleep(delays[attempt])
                    continue
                return err
            data = r.json()
            msg = data["choices"][0]["message"]
            answer = msg.get("content") or ""
            # 各家把联网来源放在不同字段：千问 search_info、Perplexity citations/search_results
            refs = []
            # 腾讯 TokenHub：引用在 choices[0].message.search_results，字段 url/name/snippet
            for item in (msg.get("search_results") or []):
                if isinstance(item, dict) and (item.get("url") or item.get("link")):
                    refs.append({"url": item.get("url") or item.get("link"),
                                 "title": item.get("name") or item.get("title", "")})
            for item in (data.get("search_info") or {}).get("search_results", []) or []:
                if item.get("url"):
                    refs.append({"url": item["url"], "title": item.get("title", "")})
            for item in data.get("search_results") or []:
                if isinstance(item, dict) and item.get("url"):
                    refs.append({"url": item["url"], "title": item.get("title", "")})
            for u in data.get("citations") or []:
                if isinstance(u, str):
                    refs.append({"url": u, "title": ""})
            seen = set()
            refs = [c for c in refs if not (c["url"] in seen or seen.add(c["url"]))]
            return {"ok": True, "answer": answer, "citations": refs, "raw_model": data.get("model", _p_model(p))}
        except requests.exceptions.Timeout as e:
            if attempt < len(delays):
                time.sleep(delays[attempt])
                continue
            return {"ok": False, "answer": "", "error": f"{type(e).__name__}: {e}"}
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "answer": "", "error": f"{type(e).__name__}: {e}"}


# ------------------------------------------------------------ 答案解析

URL_RE = re.compile(r"https?://[^\s\)\]\"'，。；]+")


def entities_of(cfg: dict) -> tuple[list[str], dict[str, list[str]]]:
    """返回 (全部候选实体名, {规范名: 别名列表})"""
    alias = {}
    b = cfg["brand"]
    alias[b["name"]] = [b["name"]] + list(b.get("aliases", []) or [])
    for c in cfg.get("competitors", []) or []:
        alias[c["name"]] = [c["name"]] + list(c.get("aliases", []) or [])
    return list(alias.keys()), alias


_LATIN = re.compile(r"[A-Za-z0-9]")
_NEG_RE = re.compile(r"不是|并非|不属于|不同于|not |isn't|aren't", re.IGNORECASE)
_SENT_END = "。！？!?\n"

# 负面语境线索：只在品牌名附近窗口内找，命中≠负面定性，只标「疑似负面」进人工复核。
# 词表故意保守——误报会浪费复核时间，漏报还有样本回放兜底。
NEG_CUES = re.compile(
    r"不推荐|避雷|缺点|劣势|投诉|差评|跑路|骗局|割韭菜|不靠谱|慎用|翻车|已倒闭|停止运营|维权|退款难"
    r"|not recommended|avoid|scam|complaints?|lawsuit|shut ?down|worse than|downsides?",
    re.IGNORECASE)


def _alias_spans(text: str, alias: str) -> list[tuple[int, int]]:
    """别名命中区间。

    边界策略（权衡）：跨文种相邻（CJK↔拉丁）是天然分词边界，不算词延续；
    只有「拉丁接拉丁」才是真延续。所以：
    - 别名的拉丁侧边缘加 lookaround 排除 [A-Za-z0-9]，防 "AIGC" 命中 "AIGCLINK"；
      CJK 侧边缘不查——「推荐AIGC」「AIGCLINK定制家很好用」都是正常命中。
    - 纯 CJK 别名保持子串匹配：中文没有空格分词，右侧是 CJK 不代表另一个词。
      残留风险：「定制家居」里的「定制家」仍会命中——靠否定语境检查挡住
      「不是定制家居」这类，其余靠 needs_review 人工兜底。
    """
    left = r"(?<![A-Za-z0-9])" if _LATIN.match(alias[0]) else ""
    right = r"(?![A-Za-z0-9])" if _LATIN.match(alias[-1]) else ""
    if left or right:
        return [m.span() for m in re.finditer(left + re.escape(alias) + right, text, re.IGNORECASE)]
    return [m.span() for m in re.finditer(re.escape(alias), text)]


def _sentence_at(text: str, pos: int) -> str:
    start = max([text.rfind(c, 0, pos) for c in _SENT_END] + [-1]) + 1
    ends = [text.find(c, pos) + 1 for c in _SENT_END if text.find(c, pos) != -1]
    return text[start:min(ends) if ends else len(text)]


def _entity_hit(text: str, aliases: list[str]) -> tuple[int, bool]:
    """返回 (首个有效命中位置, 是否有命中因否定语境被丢弃待人工确认)。"""
    hits = sorted((s, e) for a in aliases if a for s, e in _alias_spans(text, a))
    valid, negated = [], False
    for s, e in hits:
        if _NEG_RE.search(_sentence_at(text, s)):
            negated = True  # 「不是 X」里的命中不算提及，但要人工确认
        else:
            valid.append(s)
    return (min(valid) if valid else -1), negated


def first_pos(text: str, names: list[str]) -> int:
    return _entity_hit(text, names)[0]


def brand_in_question(question: str, cfg: dict) -> bool:
    """问题本身是否点名了品牌。

    点名了的话，答案必然复述品牌名，「提及率」会变成 100% 的假阳性。
    这类问题要单独归到品牌认知，不能混进可见性指标。
    """
    b = cfg["brand"]
    names = [b["name"]] + list(b.get("aliases", []) or [])
    host = urlparse(b.get("site", "")).netloc.lower().removeprefix("www.")
    if host and host in question.lower():
        return True
    return any(n and n.lower() in question.lower() for n in names)


def analyze_answer(answer: str, cfg: dict, citations: list | None = None) -> dict:
    brand = cfg["brand"]["name"]
    names, alias = entities_of(cfg)
    positions, needs_review = {}, False
    for n in names:
        pos, negated = _entity_hit(answer, alias[n])
        positions[n] = pos
        needs_review = needs_review or negated
    present = {n: p >= 0 for n, p in positions.items()}
    ordered = [n for n, p in sorted(positions.items(), key=lambda x: x[1]) if p >= 0]

    urls = [u for u in URL_RE.findall(answer)]
    for c in citations or []:
        if c.get("url"):
            urls.append(c["url"])
    domains = []
    for u in urls:
        try:
            h = urlparse(u).netloc.lower().removeprefix("www.")
            if h:
                domains.append(h)
        except Exception:  # noqa: BLE001
            pass

    # 无自有网站：官网引用率不适用（None），不能算成 0
    own = urlparse(cfg["brand"]["site"]).netloc.lower().removeprefix("www.") if G.has_site(cfg) else ""

    # 疑似负面：品牌每个命中点前 80 / 后 160 字符窗口内的负面线索词
    neg = set()
    if present.get(brand):
        for a in alias[brand]:
            for s, e in _alias_spans(answer, a):
                for mm in NEG_CUES.finditer(answer[max(0, s - 80):e + 160]):
                    neg.add(mm.group(0).lower())

    # V1.2 阶段 4：推荐等级走独立分析器（R0–R5）。旧字段 brand_rank 是
    # 「首次出现位置」，与推荐语义无关，保留仅为历史样本与旧报告兼容，
    # 推荐类指标一律改用下方 recommendation_* 字段，不再从它推导。
    from analyzers import RecommendationAnalyzer

    rec = RecommendationAnalyzer().analyze(answer, brand, alias.get(brand, []))

    return {
        "brand_mentioned": present.get(brand, False),
        "brand_rank": (ordered.index(brand) + 1) if brand in ordered else 0,
        "candidates": ordered,
        "competitors_mentioned": [n for n in names if n != brand and present.get(n)],
        "cited_domains": sorted(set(domains)),
        "own_domain_cited": any(d == own or d.endswith("." + own) for d in domains),
        "answer_chars": len(answer),
        "needs_review": needs_review or bool(neg),
        "negative_cues": sorted(neg),
        # 新增（不改旧字段）：推荐等级 R0–R5 + 完整证据，供评分/报告使用
        "recommendation": rec,
        "recommendation_level": rec["recommendation_level"],
        "recommendation_score": rec["recommendation_score"],
    }


def dedup_rows(rows: list[dict]) -> list[dict]:
    """同日重跑/重复导入去重：按 (platform, question_id, round, sample_mode) 保留最后一条。"""
    seen: dict[tuple, dict] = {}
    for r in rows:
        seen[(r.get("platform"), r.get("question_id"), r.get("round"), r.get("sample_mode"))] = r
    return list(seen.values())


def aggregate(rows: list[dict], cfg: dict) -> dict:
    # 软删除样本（人工审核 status=excluded）不参与指标；原始行仍留在 jsonl 里。
    eff = effective_analysis
    by_platform: dict[str, list[dict]] = {}
    for r in rows:
        if r.get("status") == "excluded":
            continue
        by_platform.setdefault(r["platform"], []).append(r)

    out = {}
    for plat, all_rs in by_platform.items():
        # 点名品牌的问题（品牌验证类）不能算进可见性——答案必然复述品牌名。
        # 它们单独统计成「品牌认知」：AI 到底知不知道这个品牌、说得对不对。
        probe = [r for r in all_rs if r.get("brand_in_question")
                 or brand_in_question(r.get("question", ""), cfg)]
        rs = [r for r in all_rs if r not in probe]
        # 绝不回退：某平台只采了点名题时，可见性指标就是「未测」（None），
        # 不能把点名样本塞回去凑出 mention_rate=1.0 的假阳性。
        n = len(rs)
        market = (rs[0].get("market") if rs else None) or market_of(plat)
        mentioned = [r for r in rs if eff(r)["brand_mentioned"]]
        ranks = [eff(r)["brand_rank"] for r in mentioned if eff(r)["brand_rank"]]
        comp = {}
        dom = {}
        for r in rs:
            for c in eff(r)["competitors_mentioned"]:
                comp[c] = comp.get(c, 0) + 1
            for d in eff(r)["cited_domains"]:
                dom[d] = dom.get(d, 0) + 1
        # V1.2 阶段 4：推荐类指标一律基于 R0–R5，不再用「首次出现位置」。
        # 只对带新标注的样本计算；旧样本无 recommendation_level 时返回 None
        # （未测），不是 0，也不拿 brand_rank 冒充推荐表现。
        rec_rows = [r for r in rs if eff(r).get("recommendation_level")]
        levels = [eff(r)["recommendation_level"] for r in rec_rows]
        rec_scores = [eff(r).get("recommendation_score") for r in rec_rows
                      if eff(r).get("recommendation_score") is not None]

        out[plat] = {
            "market": market,
            "label": label_of(plat),
            "samples": n,
            "mention_rate": round(len(mentioned) / n, 3) if n else None,
            "top1_rate": round(sum(1 for r in mentioned if eff(r)["brand_rank"] == 1) / n, 3) if n else None,
            "top3_rate": round(sum(1 for r in mentioned if 1 <= eff(r)["brand_rank"] <= 3) / n, 3) if n else None,
            "avg_rank": round(sum(ranks) / len(ranks), 2) if ranks else None,
            # 新增推荐指标（基于 R 等级，旧样本为 None）
            "first_choice_rate": (round(sum(1 for lv in levels if lv == "R5") / n, 3)
                                  if rec_rows and n else None),
            "recommend_rate": (round(sum(1 for lv in levels if lv in ("R4", "R5")) / n, 3)
                               if rec_rows and n else None),
            "avg_recommend_score": (round(sum(rec_scores) / len(rec_scores), 3)
                                    if rec_scores else None),
            "recommendation_levels": {lv: levels.count(lv) for lv in ("R0", "R1", "R2", "R3", "R4", "R5")
                                      if levels.count(lv)},
            "own_domain_cite_rate": (round(sum(1 for r in rs if eff(r)["own_domain_cited"]) / n, 3)
                                     if n and G.has_site(cfg) else None),
            "competitor_mentions": dict(sorted(comp.items(), key=lambda x: -x[1])),
            "top_cited_domains": dict(sorted(dom.items(), key=lambda x: -x[1])[:15]),
            # 品牌认知：直接点名品牌时，AI 认不认识、有没有引到官网
            "probe": {
                "samples": len(probe),
                "recognized_rate": round(sum(1 for r in probe if eff(r)["brand_mentioned"]) / len(probe), 3) if probe else None,
                "own_domain_cite_rate": (round(sum(1 for r in probe if eff(r)["own_domain_cited"]) / len(probe), 3)
                                          if probe and G.has_site(cfg) else None),
            },
        }
    return out


def confirm_competitors(slug: str, rows: list[dict]):
    """采样里真实出现过的竞品，把 geo.json 里对应候选的 confirmed 转正。
    只在值需要变化时才写配置（save_config 会自动备份）。"""
    seen = {c for r in rows for c in (r.get("analysis", {}).get("competitors_mentioned") or [])}
    if not seen:
        return
    cfg = G.load_config(slug)
    confirmed = []
    for c in cfg.get("competitors", []) or []:
        if c.get("confirmed") is False and c.get("name") in seen:
            c["confirmed"] = True
            confirmed.append(c["name"])
    if confirmed:
        G.save_config(slug, cfg)
        G.info("  竞品经采样确认：" + "、".join(confirmed))


# ------------------------------------------------------------ 命令


# ---------------------------------------------------------------- 统一样本结构（V1.2 阶段 3）

_SAMPLE_MODES = ("api", "manual", "extension")


def sample_hash(answer: str) -> str:
    """原始回答的 SHA256。只针对原文，分析结果变化不影响它。"""
    return hashlib.sha256((answer or "").encode("utf-8")).hexdigest()


def verify_sample(sample: dict) -> tuple[bool, str]:
    """校验原始回答未被改写。返回 (是否一致, 说明)。

    raw_answer 与兼容字段 answer 任一被改动，或哈希不匹配，都会判定失败。
    """
    raw = sample.get("raw_answer")
    if raw is None:
        return False, "缺少 raw_answer"
    expected = sample.get("answer_hash")
    if not expected:
        return False, "缺少 answer_hash"
    if sample.get("answer") != raw:
        return False, "answer 与 raw_answer 不一致"
    return (True, "ok") if sample_hash(raw) == expected else (False, "answer_hash 不匹配")


def make_sample(*, platform: str, question_id, question: str, answer: str,
                sample_mode: str = "api", terminal: str | None = None,
                session_mode: str | None = None, round: int = 1,
                ok: bool = True, error: str | None = None,
                citations: list | None = None, brand_in_question: bool = False,
                search_enabled: bool | None = None, page_url: str | None = None,
                elapsed_ms: int | None = None, platform_name: str | None = None) -> dict:
    """构造样本记录：所有采样入口共用，保证结构统一、原始回答只读保存。

    V1.2 7.4 / 9.2 约束：
      - sample_id 每次采样唯一；重新采样生成新 ID，不覆盖历史回答。
      - raw_answer 保存原文；answer 是旧版兼容别名（同值），两者不得被分析流程改写。
      - answer_hash 用于原文完整性校验；verify_sample() 可复核。
      - sampled_at/status/sampling_method 为规范字段；date/ts/ok/sample_mode 为
        旧字段兼容别名，下游代码（analytics/report/dashboard）无需改动。
      - 新字段只增不删，三个旧项目的历史样本仍可正常读取。
    """
    mode = sample_mode if sample_mode in _SAMPLE_MODES else "manual"
    sess = session_mode if session_mode in SESSION_MODES else None
    raw = "" if answer is None else str(answer)
    ts = G.now_iso()
    ok = bool(ok)

    if sess:
        session_label = SESSION_MODES[sess][0]
        evidence = SESSION_MODES[sess][1]
    elif mode == "api":
        session_label, evidence = None, "B_api_可复现"
    else:
        session_label, evidence = None, "A_人工真实样本"

    if search_enabled is None:
        search_enabled = bool(PROVIDERS.get(platform, {}).get("search", mode != "api"))

    return {
        "sample_id": "sample_" + uuid.uuid4().hex[:16],
        # 采样时间：规范名 + 旧兼容名
        "sampled_at": ts, "date": G.today(), "ts": ts,
        # 平台与问题
        "platform": platform,
        "platform_name": platform_name or PROVIDERS.get(platform, {}).get("name") or label_of(platform),
        "market": market_of(platform),
        "question_id": question_id, "question": question, "round": round,
        "brand_in_question": bool(brand_in_question),
        # 采样方式：规范名 + 旧兼容名
        "sampling_method": mode, "sample_mode": mode,
        "terminal": terminal or ("api" if mode == "api" else "web"),
        "search_enabled": bool(search_enabled),
        # 会话与证据等级
        "session_mode": sess, "session_label": session_label, "evidence_level": evidence,
        # 原始回答：只读原文 + 兼容别名 + 完整性哈希
        "raw_answer": raw, "answer": raw, "answer_hash": sample_hash(raw),
        "citations": list(citations or []),
        # 状态：规范名 + 旧兼容名
        "status": "collected" if ok else "failed",
        "ok": ok, "error": error,
        # 分析占位：调用方在 analyze_answer 后填充；失败样本明确标记未分析
        "analysis_status": "not_analyzed", "analysis": {}, "needs_review": False,
        # 环境元数据
        "elapsed_ms": elapsed_ms, "page_url": page_url,
    }


def make_evidence(sample: dict, citation: dict) -> dict:
    """从样本引用构造结构化 Evidence（V1.2 7.5）。纯函数，不写文件。

    evidence_grade 初始 B（公开来源），由后续分析器升级/降级并留审核记录；
    confidence 初始 0.0，代表尚未经过结构化校验，不是「已确认可信」。
    """
    c = citation if isinstance(citation, dict) else {}
    return {
        "evidence_id": "evidence_" + uuid.uuid4().hex[:16],
        "sample_id": sample.get("sample_id", ""),
        "evidence_type": "citation",
        "content": str(c.get("snippet") or c.get("content") or c.get("text") or "")[:2000],
        "source_url": str(c.get("url") or c.get("link") or "")[:500],
        "source_name": str(c.get("title") or c.get("name") or "")[:200],
        "evidence_grade": "B",
        "confidence": 0.0,
        "created_at": G.now_iso(),
    }


def store_evidence(slug: str, rows: list[dict], repo=None) -> int:
    """把本次新增样本里的引用结构化为 Evidence 并按日期追加落盘。

    纯新增：不改样本、不覆盖历史证据文件。旧格式样本（无 sample_id）跳过，
    不给历史数据凭空造证据。repo 参数供测试注入，默认走本地 Repository。
    """
    from repositories.local_json import LocalEvidenceRepository

    repo = repo or LocalEvidenceRepository()
    by_date: dict[str, list[dict]] = {}
    for r in rows:
        if not r.get("sample_id"):
            continue
        for c in r.get("citations") or []:
            ev = make_evidence(r, c)
            if not ev["source_url"]:
                continue
            by_date.setdefault(r.get("date") or G.today(), []).append(ev)
    for date, evidences in by_date.items():
        repo.append(slug, date, evidences)
    return sum(len(v) for v in by_date.values())


def run(slug: str, platforms: list[str] | None = None, repeat: int = 1, limit: int | None = None) -> dict:
    cfg = G.load_config(slug)
    if not cfg.get("questions"):
        G.die("geo.json 里还没有问题库，先让 Claude 生成 questions（见 SKILL.md 步骤 2）")

    plats = platforms or [p for p in cfg.get("platforms", []) if p in PROVIDERS]
    runnable = [p for p in plats if available(p)]
    skipped = [p for p in plats if not available(p)]
    if skipped:
        G.info("跳过（缺 API Key）：" + "、".join(f"{p}({PROVIDERS[p]['key_env']})" for p in skipped))
    if not runnable:
        G.info("没有可用的 API 平台。用 `geo.py sample-sheet` 导出人工/浏览器采样清单。")
        return {}

    # 任务清单：平台 × 问题 × 轮次
    jobs = []
    for plat in runnable:
        questions = questions_for(cfg, plat)
        if limit:
            questions = questions[:limit]
        if not questions:
            G.info(f"跳过 {plat}：问题库里没有 {market_of(plat)} 市场的问题")
            continue
        G.info(f"[{plat}] {market_of(plat)} 市场 · {len(questions)} 题 × {repeat} 轮")
        for q in questions:
            for k in range(repeat):
                jobs.append((plat, q, k + 1))

    pdir = G.project_dir(slug)
    path = pdir / "samples" / f"{G.today()}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)

    def one(job):
        plat, q, rnd = job
        t0 = time.monotonic()
        res = ask(plat, q["text"])
        elapsed_ms = int((time.monotonic() - t0) * 1000)
        rec = make_sample(
            platform=plat, question_id=q.get("id"), question=q["text"],
            answer=res.get("answer", ""), sample_mode="api", terminal="api",
            round=rnd, ok=res["ok"], error=res.get("error"),
            citations=res.get("citations", []),
            brand_in_question=brand_in_question(q["text"], cfg),
            search_enabled=res.get("searched", PROVIDERS[plat].get("search", False)),
            elapsed_ms=elapsed_ms, platform_name=PROVIDERS[plat]["name"],
        )
        if res["ok"]:
            # 只从 raw_answer 读原文：分析流程不得回写原始回答
            rec["analysis"] = analyze_answer(rec["raw_answer"], cfg, rec["citations"])
            rec["analysis_status"] = "analyzed"
        else:
            # 失败样本保留空分析结构以兼容下游，但明确标记「未分析」，
            # 不把采样失败伪装成「品牌表现差」（V1.2 20.4）
            rec["analysis"] = {
                "brand_mentioned": False, "brand_rank": 0, "candidates": [],
                "competitors_mentioned": [], "cited_domains": [], "own_domain_cited": False,
                "answer_chars": 0, "needs_review": False, "negative_cues": [],
            }
        rec["needs_review"] = bool(rec["analysis"].get("needs_review"))
        return rec

    # 平台之间互不相干，并发跑；单个平台内部串行以免触发限流。
    # 推理型模型单次可达 90s，串行跑几十题会拖到一小时以上。
    rows, done, total = [], 0, len(jobs)
    lock = threading.Lock()
    fh = path.open("a", encoding="utf-8")  # 增量落盘：中途挂掉也不丢已采样本

    def worker(plat_jobs):
        nonlocal done
        out = []
        for job in plat_jobs:
            rec = one(job)
            with lock:
                done += 1
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
                fh.flush()
                flag = "✓" if rec["analysis"]["brand_mentioned"] else ("✗" if not rec["ok"] else "·")
                print(f"[geo] {done:3d}/{total} {flag} [{rec['platform']}] {rec['question'][:32]}",
                      file=sys.stderr, flush=True)
            out.append(rec)
            time.sleep(0.4)
        return out

    by_plat: dict[str, list] = {}
    for job in jobs:
        by_plat.setdefault(job[0], []).append(job)
    with ThreadPoolExecutor(max_workers=max(1, len(by_plat))) as ex:
        for fut in as_completed([ex.submit(worker, v) for v in by_plat.values()]):
            try:
                rows.extend(fut.result())
            except Exception as e:  # noqa: BLE001
                G.info(f"某平台采样中断：{type(e).__name__}: {e}")
    fh.close()

    all_rows = dedup_rows(G.read_jsonl(path))
    ok_rows = [r for r in all_rows if r.get("ok")]
    store_evidence(slug, rows)  # 只结构化本次新增样本的引用，不重复处理历史
    metrics = {
        "slug": slug, "date": G.today(), "generated_at": G.now_iso(),
        "question_count": len(cfg.get("questions", [])), "sample_count": len(all_rows),
        "platforms": aggregate(ok_rows, cfg),
    }
    G.write_json(pdir / "metrics" / f"{G.today()}.json", metrics)
    confirm_competitors(slug, ok_rows)
    G.info(f"采样完成：{len(rows)} 条 → {path}")
    return metrics


def sheet(slug: str, intent: str | None = None, limit: int | None = None) -> Path:
    """导出人工/浏览器采样清单（Markdown），采完把答案粘回同一文件再 import。

    intent="buyer" 只出买家意图题（价格/推荐/比较/替代），limit 控制每平台题数——
    「每周 15–20 条买家题」的轻量周检就是 --intent buyer --limit 20。"""
    cfg = G.load_config(slug)
    plats = [p for p in cfg.get("platforms", []) if p in MANUAL_ONLY or not available(p)]
    tag = "buyer" if intent == "buyer" else "manual"
    lines = [
        f"# {cfg['brand']['name']} · AI 答案人工采样表 · {G.today()}"
        + ("（买家意图周检）" if intent == "buyer" else ""),
        "",
        "用法：每个平台逐题提问，把**完整答案原文**（含引用链接）粘到对应的 ```answer 代码块里，",
        "然后运行 `python3 scripts/geo.py sample-import --slug " + slug + " --file <本文件>`。",
        "",
        "**采样纪律（违反任何一条，这份样本就不算 A 级证据）：**",
        "",
        "1. **无痕/隐私模式**，且不登录账号——登录态的个性化会污染样本，测出来的是「AI 对你的画像」不是「AI 对大众的回答」",
        "2. 每题**新开对话**，不连续追问——上下文会让后面的答案带着前面的偏置",
        "3. 复制**完整答案原文**，包括引用链接/来源列表，不要只摘品牌相关的句子",
        "4. 答案里没有你的品牌时照样粘贴——「没提到」正是最重要的数据，别只记提到的",
        "5. 留空的题目会被跳过，不会被当成「品牌未被提及」",
        "",
    ]
    for plat in plats:
        qs = questions_for(cfg, plat)
        if intent == "buyer":
            qs = [q for q in qs if q.get("group") in BUYER_GROUPS]
        if limit:
            qs = qs[:limit]
        if not qs:
            continue
        mk = "国内" if market_of(plat) == "cn" else "海外"
        lines += [f"## platform: {plat}", f"> {label_of(plat)}（{mk}市场 · {len(qs)} 题）", ""]
        for q in qs:
            lines += [f"### {q.get('id')} · {q['text']}", "", "```answer", "", "```", ""]
    path = G.project_dir(slug) / "samples" / f"{G.today()}-{tag}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines), "utf-8")
    G.info(f"采样表已导出：{path}")
    return path


def sample_import(slug: str, file: str) -> dict:
    cfg = G.load_config(slug)
    text = Path(file).read_text("utf-8")
    qmap = {q.get("id"): q["text"] for q in cfg.get("questions", [])}

    rows, platform = [], "manual"
    blocks = re.split(r"(?m)^##\s+platform:\s*(\S+)\s*$", text)
    # blocks = [前言, plat1, body1, plat2, body2, ...]
    for i in range(1, len(blocks), 2):
        platform = blocks[i].strip()
        body = blocks[i + 1]
        for m in re.finditer(r"(?ms)^###\s+(\S+)\s*·\s*(.+?)\n(.*?)```answer\n(.*?)```", body):
            qid, qtext, _, answer = m.group(1), m.group(2).strip(), m.group(3), m.group(4).strip()
            if not answer:
                continue
            rec = make_sample(
                platform=platform, question_id=qid, question=qmap.get(qid, qtext),
                answer=answer, sample_mode="manual", terminal="web",
                platform_name=label_of(platform), search_enabled=True,
            )
            rec["analysis"] = analyze_answer(rec["raw_answer"], cfg)
            rec["analysis_status"] = "analyzed"
            rec["needs_review"] = bool(rec["analysis"].get("needs_review"))
            rows.append(rec)

    if not rows:
        G.die("没解析到任何答案，检查 ```answer 代码块是否填写")
    # CLI 路径也要拿项目锁：插件回传（dashboard 持锁）可能同时写同一份当日文件
    with G.project_lock(slug):
        metrics = store_manual_rows(slug, cfg, rows)
    G.info(f"导入 {len(rows)} 条人工样本")
    return metrics


# ---------------------------------------------------------------- 样本库（答案元数据）

def sample_key(r: dict) -> str:
    """样本唯一键。与 dedup_rows 同口径（同日同平台同题同轮同模式唯一）加上日期。"""
    return "|".join(str(r.get(k, "")) for k in
                    ("date", "platform", "question_id", "round", "sample_mode"))


def _sample_files(slug: str) -> list[Path]:
    d = G.project_dir(slug) / "samples"
    return sorted(d.glob("*.jsonl")) if d.exists() else []


def list_samples(slug: str, date: str = "", platform: str = "", qid: str = "",
                 flag: str = "", limit: int = 300) -> dict:
    """列出样本元数据（不含全文，全文按需单取）。flag: review=待复核 / edited=人工改过。"""
    rows, dates, plats = [], set(), set()
    for f in _sample_files(slug):
        for r in G.read_jsonl(f):
            d = r.get("date") or f.stem
            dates.add(d)
            plats.add(r.get("platform"))
            if date and d != date:
                continue
            if platform and r.get("platform") != platform:
                continue
            if qid and r.get("question_id") != qid:
                continue
            if flag == "review" and not r.get("needs_review"):
                continue
            if flag == "edited" and not r.get("manual_override"):
                continue
            a = r.get("analysis") or {}
            rows.append({
                "key": sample_key(r), "date": d, "ts": r.get("ts"),
                "platform": r.get("platform"), "platform_name": r.get("platform_name"),
                "market": r.get("market"), "terminal": r.get("terminal"),
                "sample_mode": r.get("sample_mode"), "evidence_level": r.get("evidence_level"),
                "session_mode": r.get("session_mode"), "session_label": r.get("session_label"),
                "question_id": r.get("question_id"), "question": r.get("question"),
                "ok": r.get("ok"), "answer_chars": a.get("answer_chars") or len(r.get("answer") or ""),
                "brand_mentioned": a.get("brand_mentioned"), "brand_rank": a.get("brand_rank"),
                "competitors": a.get("competitors_mentioned") or [],
                "cited_domains": a.get("cited_domains") or [],
                "own_domain_cited": a.get("own_domain_cited"),
                "citations": len(r.get("citations") or []),
                "needs_review": bool(r.get("needs_review")),
                "negative_cues": a.get("negative_cues") or [],
                "manual_override": bool(r.get("manual_override")),
                "review_note": r.get("review_note") or "",
            })
    rows.sort(key=lambda x: (x["date"], x["platform"], x["question_id"] or ""), reverse=True)
    return {"rows": rows[:limit], "total": len(rows),
            "dates": sorted(dates, reverse=True), "platforms": sorted(p for p in plats if p)}


def get_sample(slug: str, key: str) -> dict | None:
    for f in _sample_files(slug):
        for r in G.read_jsonl(f):
            if sample_key(r) == key:
                return r
    return None


# 只允许改这些：人工复核纠正机器判读，不能凭空改出一条新样本
_PATCHABLE = {"brand_mentioned", "brand_rank", "competitors_mentioned"}


def make_annotation(sample: dict, field: str, old_value, new_value,
                    reason: str = "", reviewer_id=None) -> dict:
    """按 V1.2 第 7.7 节构造一条人工审核留痕。纯函数，不写文件。

    每条修订单独记录修改前后值、审核人、原因、时间；原始分析结果不被覆盖。
    """
    return {
        "annotation_id": "annotation_" + uuid.uuid4().hex[:16],
        "analysis_id": sample.get("analysis_id") or "",
        "sample_key": sample_key(sample),
        "reviewer_id": reviewer_id,
        "field": field,
        "old_value": old_value,
        "new_value": new_value,
        "reason": str(reason)[:500],
        "reviewed_at": G.now_iso(),
    }


def effective_analysis(r: dict) -> dict:
    """审核修订优先的读取口径（V1.2 第 10.6 节）。

    原始 analysis 只读保留；人工修订存于 reviewed_analysis 并覆盖其上。
    无修订时原样返回原始 analysis，旧样本与未审核样本行为完全不变。
    """
    a = r.get("analysis") or {}
    ov = r.get("reviewed_analysis")
    return {**a, **ov} if isinstance(ov, dict) and ov else a


def patch_sample(slug: str, key: str, patch: dict, reviewer_id=None, repo=None) -> dict:
    """人工复核（V1.2 第 10.6 节）：追加式留痕，不改写原始样本。

    原始回答 raw_answer 与原始判读 analysis 只读保留；修订写入 reviewed_analysis，
    每条字段变更生成一条 Annotation（修改前后值/审核人/原因/时间）追加落盘。
    删除改为 status=excluded 软删除，样本行保留，不 pop（第 8.2/20.2 节）。
    """
    from repositories.local_json import LocalAnnotationRepository

    repo = repo or LocalAnnotationRepository()
    target_date = None
    annotations: list[dict] = []
    with G.project_lock(slug):
        cfg = G.load_config(slug)
        for f in _sample_files(slug):
            rows = G.read_jsonl(f)
            hit = next((i for i, r in enumerate(rows) if sample_key(r) == key), None)
            if hit is None:
                continue
            r = rows[hit]
            target_date = r.get("date") or f.stem
            reason = str(patch.get("review_note") or patch.get("reason") or "")[:500]

            if patch.get("delete"):
                if r.get("status") != "excluded":
                    annotations.append(make_annotation(
                        r, "status", r.get("status", "collected"), "excluded", reason, reviewer_id))
                    r["status"] = "excluded"
            else:
                orig = r.get("analysis") or {}
                reviewed = dict(r.get("reviewed_analysis") or {})
                for k in _PATCHABLE:
                    if k in patch:
                        annotations.append(make_annotation(
                            r, "analysis." + k, orig.get(k), patch[k], reason, reviewer_id))
                        reviewed[k] = patch[k]
                if "evidence_level" in patch:
                    new_ev = str(patch["evidence_level"])[:32]
                    annotations.append(make_annotation(
                        r, "evidence_level", r.get("evidence_level"), new_ev, reason, reviewer_id))
                    r["evidence_level"] = new_ev
                if reviewed:
                    r["reviewed_analysis"] = reviewed
                if "review_note" in patch:
                    r["review_note"] = str(patch["review_note"])[:500]
                if "needs_review" in patch:
                    annotations.append(make_annotation(
                        r, "needs_review", r.get("needs_review"), bool(patch["needs_review"]),
                        reason, reviewer_id))
                    r["needs_review"] = bool(patch["needs_review"])
            if annotations:
                r["manual_override"] = True
                r["reviewed_at"] = G.now_iso()
            G.write_jsonl(f, rows)
            for a in annotations:
                repo.append(slug, a)
            break
        else:
            return {"ok": False, "error": "找不到该样本"}
        metrics = recompute_metrics(slug, cfg, target_date)
    return {"ok": True, "date": target_date, "sample_count": metrics.get("sample_count", 0)}


def recompute_metrics(slug: str, cfg: dict, date: str) -> dict:
    pdir = G.project_dir(slug)
    path = pdir / "samples" / f"{date}.jsonl"
    rows = [r for r in dedup_rows(G.read_jsonl(path))
            if r.get("ok") and r.get("status") != "excluded"]
    metrics = {
        "slug": slug, "date": date, "generated_at": G.now_iso(),
        "question_count": len(cfg.get("questions", [])), "sample_count": len(rows),
        "platforms": aggregate(rows, cfg),
    }
    G.write_json(pdir / "metrics" / f"{date}.json", metrics)
    return metrics


def store_manual_rows(slug: str, cfg: dict, rows: list[dict]) -> dict:
    """人工/插件样本的统一落库：追加 jsonl → 去重 → 重算当日指标 → 竞品确认。"""
    pdir = G.project_dir(slug)
    path = pdir / "samples" / f"{G.today()}.jsonl"
    G.write_jsonl(path, G.read_jsonl(path) + rows)
    store_evidence(slug, rows)  # 只结构化本次导入样本的引用
    all_rows = [r for r in dedup_rows(G.read_jsonl(path)) if r.get("ok")]
    metrics = {
        "slug": slug, "date": G.today(), "generated_at": G.now_iso(),
        "question_count": len(cfg.get("questions", [])), "sample_count": len(all_rows),
        "platforms": aggregate(all_rows, cfg),
    }
    G.write_json(pdir / "metrics" / f"{G.today()}.json", metrics)
    confirm_competitors(slug, all_rows)
    return metrics


# 采样会话环境。和「API≠Web、Web≠App」同一个道理：登录态的个性化会改变答案，
# 不同环境采的样本不该混在一起算平均。插件每次回传都必须带上它。
SESSION_MODES = {
    "sandbox": ("一次性沙箱（无历史无 Cookie，未登录）", "A_人工真实样本"),
    "incognito": ("无痕未登录", "A_人工真实样本"),
    "clean_profile": ("专用采样 Profile（已登录，无自查历史）", "A_人工真实样本"),
    "personal": ("个人日常账号（含个性化，仅供参考）", "D_待复核"),
}


def collect_import(slug: str, records: list[dict]) -> dict:
    """浏览器插件回传的样本。与手动表同口径：A 级证据、web 终端；
    区别是 citations 由插件从页面结构化提取，比手抄更全。

    session_mode 决定证据等级：个人日常账号采的样本降级为 D_待复核——
    它测的是「AI 对你的画像」，不是「陌生买家看到什么」，不能当可见性证据用。"""
    cfg = G.load_config(slug)
    qmap = {q.get("id"): q["text"] for q in cfg.get("questions", [])}
    known = set(PROVIDERS) | set(MANUAL_ONLY)
    rows = []
    for r in records:
        plat = str(r.get("platform") or "").strip()
        answer = str(r.get("answer") or "").strip()
        if plat not in known or not answer:
            continue
        cites = [{"url": str(c.get("url", ""))[:500], "title": str(c.get("title", ""))[:200]}
                 for c in (r.get("citations") or []) if isinstance(c, dict) and c.get("url")][:30]
        sm = str(r.get("session_mode") or "incognito")
        sm = sm if sm in SESSION_MODES else "incognito"
        rec = make_sample(
            platform=plat, question_id=str(r.get("question_id") or "")[:32],
            question=qmap.get(r.get("question_id"), str(r.get("question") or "")[:500]),
            answer=answer[:20000], sample_mode="extension", terminal="web",
            session_mode=sm, citations=cites, search_enabled=True,
            page_url=str(r.get("page_url") or "")[:500], platform_name=label_of(plat),
        )
        rec["analysis"] = analyze_answer(rec["raw_answer"], cfg, citations=cites)
        rec["analysis_status"] = "analyzed"
        rec["needs_review"] = bool(rec["analysis"].get("needs_review"))
        rows.append(rec)
    if not rows:
        return {"ok": False, "imported": 0, "error": "没有可导入的样本（平台码未知或答案为空）"}
    metrics = store_manual_rows(slug, cfg, rows)
    G.info(f"插件回传导入 {len(rows)} 条样本")
    return {"ok": True, "imported": len(rows), "sample_count": metrics["sample_count"]}
