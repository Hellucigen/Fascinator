# web_search.py — FAS 网络搜索动作（认知动作节点后端）
# ============================================================================
# 万物皆图：本模块只是"网络搜索"图节点的执行器。触发判定、激活、
# 记录全部在 app.py 管线中经图完成，此处不旁路认知流程。
#
# 搜索源：Bing 中国版优先，百度兜底（国内可达、无需 API Key）。
# 解析为标题+摘要块，供回答生成注入。HTML 解析失败时返回空列表，
# 由调用方降级为无搜索回答。
# ============================================================================

import logging
import re
import html as html_mod
from urllib.parse import quote_plus

import requests

logger = logging.getLogger(__name__)

_HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                   "AppleWebKit/537.36 (KHTML, like Gecko) "
                   "Chrome/124.0.0.0 Safari/537.36"),
    "Accept-Language": "zh-CN,zh;q=0.9",
}
_TIMEOUT = 10


def _clean(text: str) -> str:
    text = re.sub(r"<[^>]+>", "", text or "")
    return html_mod.unescape(text).strip()


def _strip_tags(fragment: str) -> str:
    return html_mod.unescape(re.sub(r"<[^>]+>", " ", fragment or "")).strip()


def _search_bing(query: str, top_n: int = 5) -> list:
    url = f"https://cn.bing.com/search?q={quote_plus(query)}&mkt=zh-CN"
    resp = requests.get(url, headers=_HEADERS, timeout=_TIMEOUT)
    resp.raise_for_status()
    results = []
    # b_algo 是 Bing 每条结果的容器：h2>a 标题，后续片段为摘要
    for block in re.findall(r'<li class="b_algo".*?</li>', resp.text, re.S)[:top_n]:
        m_title = re.search(r"<h2[^>]*>.*?<a[^>]*>(.*?)</a>", block, re.S)
        m_href = re.search(r'<h2[^>]*>.*?<a[^>]*href="([^"]+)"', block, re.S)
        snippet = ""
        m_p = re.search(r"<p[^>]*>(.*?)</p>", block, re.S)
        if m_p:
            snippet = _strip_tags(m_p.group(1))
        if m_title:
            results.append({
                "title": _clean(m_title.group(1)),
                "snippet": snippet[:300],
                "url": m_href.group(1) if m_href else "",
                "source": "bing",
            })
    return results


_baidu_session = None


def _baidu_session_obj():
    """P5.8 解析器重建（2026-11-01 实锤）：匿名请求百度返回的是新版
    部分 SSR 页（无 content-right_ 摘要 span、标准容器缺失）；先访问
    首页拿 BAIDUID 系 cookie，SERP 退回 result c-container 经典结构。"""
    global _baidu_session
    if _baidu_session is None:
        s = requests.Session()
        s.headers.update(_HEADERS)
        try:
            s.get("https://www.baidu.com/", timeout=_TIMEOUT)
        except Exception:                    # noqa: BLE001
            logger.debug("[WebSearch] 百度会话预热失败（继续裸请求）")
        _baidu_session = s
    return _baidu_session


def _baidu_snippet(block: str) -> str:
    """标题窗口后的摘要：新版把摘要烤进内联 JSON（hash 类名不可依赖），
    取最长中文连续片段（排除 JSON 结构符/引号/转义尾巴）。"""
    i = block.find("</h3>")
    window = block[i + 5:i + 6000] if i >= 0 else block[:6000]
    runs = re.findall(r"[一-鿿][^\"<>{}\\]{10,}", window)
    if not runs:
        return _strip_tags(block)[:200]
    return max(runs, key=len).strip()[:300]


def _search_baidu(query: str, top_n: int = 5) -> list:
    global _baidu_session
    url = (f"https://www.baidu.com/s?wd={quote_plus(query)}"
           f"&rn={max(top_n, 10)}&ie=utf-8")
    resp = _baidu_session_obj().get(url, timeout=_TIMEOUT)
    resp.raise_for_status()
    resp.encoding = "utf-8"
    page = resp.text
    # 验证码墙 = 服务不可用，不是"没有资料"——显式抛错交给调用方退避
    # （P5.8：do_web_search 全引擎异常时上抛，承诺分支走 net_failures）。
    # 同时废弃被限会话：墙跟着 cookie 走，留着只会连坐后续查询。
    if ("百度安全验证" in page[:30000]
            or "wappass.baidu.com" in str(resp.url)):
        _baidu_session = None
        raise RuntimeError("baidu 安全验证墙")
    results = []
    for block in re.split(r'(?=<div class="result c-container)',
                          page)[1:][:top_n]:
        m_title = re.search(r"<h3[^>]*>.*?<a[^>]*>(.*?)</a>", block, re.S)
        if not m_title:
            continue
        m_url = (re.search(r'mu="([^"]+)"', block)
                 or re.search(r'<a[^>]*href="([^"]+)"', block))
        results.append({
            "title": _clean(m_title.group(1)),
            "snippet": _baidu_snippet(block),
            "url": html_mod.unescape(m_url.group(1)) if m_url else "",
            "source": "baidu",
        })
    return results


def do_web_search(query: str, top_n: int = 5) -> list:
    """执行搜索，返回 [{title, snippet, url, source}]。

    P5.8：两引擎全部异常 → 上抛（服务不可用≠没有资料，承诺分支据此走
    net_failures 退避而非穷尽交代）；有任一引擎正常返回但 0 条 → []。"""
    query = str(query or "").strip()
    if not query:
        return []
    _errors = []
    for name, fn in (("bing", _search_bing), ("baidu", _search_baidu)):
        try:
            results = fn(query, top_n)
            # 多段查询可靠性闸（2026-11-01 实锤）：cn.bing 对多词 CJK
            # 查询会退化成按首字匹配的垃圾（"土卫六 甲烷循环"→《土》汉语
            # 字典）。主段在结果中零命中 → 用主段单查重试（单词查询可靠）。
            if results and len(query.split()) > 1:
                _primary = query.split()[0]

                def _hit(r, _p=_primary):
                    blob = str(r.get("title", "")) + str(r.get("snippet", ""))
                    # 全键命中才算（2026-11-01 实锤："深海热泉"的 2 字前缀
                    # "深海"命中《深海》电影——退化没被发现）
                    return _p in blob

                if not any(_hit(r) for r in results):
                    retry = fn(_primary, top_n)
                    if retry:
                        logger.info(f"[WebSearch] {name} 多段查询退化，"
                                    f"主段重试 '{_primary}'")
                        results = retry
            if results:
                logger.info(f"[WebSearch] {name} 命中 {len(results)} 条: {query[:40]}")
                return results
            logger.warning(f"[WebSearch] {name} 解析到 0 条结果")
        except Exception as e:
            _errors.append(f"{name}: {e!r}"[:100])
            logger.warning(f"[WebSearch] {name} 失败: {e}")
    if len(_errors) == 2:
        raise RuntimeError("搜索服务全部异常: " + "; ".join(_errors)[:160])
    return []
