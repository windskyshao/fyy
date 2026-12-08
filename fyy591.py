# -*- coding: utf-8 -*-
"""591 房屋網址 → Flex 卡。

使用者在 LINE 貼 591 連結（售屋/租屋/新建案）→ 偵測 → fetch 頁面 →
解析 JSON-LD(schema.org) + og 標籤 → 回 Flex 卡（圖＋地址＋價格＋坪數＋按鈕）。

★ 設計原則：
- 只讀 591 頁面公開 HTML(og meta + <script type="application/ld+json">)，不用 591 API。
- 591 本身不擋海外(見記憶 project_landmap_591_listings)，Render 可以直接打。
- 解析走「結構化資料優先、og 為備援」：JSON-LD 壞了還能從 og 標籤湊出最低限度(標題+圖+描述)。
- 價格/坪數/地址等欄位解析失敗單一欄 → 整張卡只少那欄，不整張失敗。

測試：mock requests.get 回假 HTML；實際連網由線上部署驗證(Render 一打就看得出來)。
"""
import json
import re
import urllib.parse
import requests


# ── URL 偵測 ──────────────────────────────────────
# 支援：
#   sale.591.com.tw         桌機售屋頁
#   rent.591.com.tw         桌機租屋頁
#   new.591.com.tw          桌機新建案
#   www.591.com.tw          首頁或其他
#   m.591.com.tw/v2/sale/…  手機版（APP 分享會導到這裡）
#   591.to/XXXX             APP 分享短網址（走 LIFF redirect，_resolve_url 會展開）
# URL 字元集：ASCII 可見字元中屬於 URL 的子集；排除全形字/CJK/CJK 標點，使用者在 URL 後接中文會自然截斷。
_URL_CHARS = r"[A-Za-z0-9\-._~:/?#\[\]@!$&'()*+;=%]+"
URL_RE = re.compile(
    r"https?://(?:(?:sale|rent|new|www|m)\.591\.com\.tw|591\.to)/" + _URL_CHARS,
    re.I,
)

_HDRS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36"),
    "Accept": "text/html,application/xhtml+xml",
    "Accept-Language": "zh-TW,zh;q=0.9",
}

TIMEOUT = 12


def extract_591_url(text):
    """從訊息中抽第一個 591 網址；沒有則 None。"""
    if not text:
        return None
    m = URL_RE.search(text)
    return m.group(0).rstrip('.,，。;；)）】>') if m else None


def _kind_of(url):
    """URL → 類型（sale/rent/new），用來決定卡片標籤與顏色。手機版 m.591/v2/sale/… 也視為 sale。"""
    u = (url or "").lower()
    if 'sale.591' in u or '/v2/sale/' in u or '.591.com.tw/sale/' in u:
        return 'sale'
    if 'rent.591' in u or '/v2/rent/' in u or '.591.com.tw/rent/' in u:
        return 'rent'
    if 'new.591' in u or '/case/' in u:
        return 'new'
    return 'other'


def _resolve_url(url):
    """展開短網址(591.to)與 LIFF 中繼頁(line-liff.591.com.tw/redirect?url=…)，
    回最終 591 本站 URL。失敗時回原 URL 讓後續 fetch() 自然報錯。

    ★ 設計：
    - 只做『認得的中繼』展開(591.to、line-liff.591.com.tw)，不對任意短網址 follow，避免 SSRF。
    - 過程中若遇到 LIFF 的 redirect?url=<encoded>，從 query 抽真正 url。"""
    orig = url
    try:
        hd = (urllib.parse.urlparse(url).hostname or "").lower()
        if hd == '591.to':
            r = requests.get(url, headers=_HDRS, timeout=TIMEOUT, allow_redirects=False)
            loc = r.headers.get('Location') or r.headers.get('location') or ""
            if loc:
                url = loc
                hd = (urllib.parse.urlparse(url).hostname or "").lower()
        if hd == 'line-liff.591.com.tw' and '/redirect' in url:
            qs = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
            real = (qs.get('url') or [''])[0]
            if real:
                url = real
    except Exception:
        return orig
    return url


# ── JSON-LD 抽取 ──────────────────────────────────────
_LD_RE = re.compile(
    r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>',
    re.I | re.S,
)


def _parse_ld(html):
    """抓所有 JSON-LD；合併 @graph；把所有節點攤平後，挑含最多實價資料的當主物件。

    為什麼要挑：rent.591 的 @graph 有 RealEstateListing (只放 name) 和
    ["Product","Accommodation"] (有 floorSize/offers/image) 兩個分開的節點；
    sale.591 則是單一 ["Product","Apartment"] 節點包全部。簡單「第一個 Product」
    會抓到 sale 但在 rent 漏掉 floorSize 與價格。

    策略：先收所有 Product/Accommodation/Apartment/House 類節點，挑最富資料的；
    沒有的話退 RealEstateListing 或 WebPage。"""
    all_nodes = []
    for m in _LD_RE.finditer(html or ""):
        raw = (m.group(1) or "").strip()
        if not raw:
            continue
        try:
            data = json.loads(raw)
        except Exception:
            continue
        if isinstance(data, dict):
            graph = data.get('@graph')
            if isinstance(graph, list):
                all_nodes.extend([n for n in graph if isinstance(n, dict)])
            else:
                all_nodes.append(data)
        elif isinstance(data, list):
            all_nodes.extend([n for n in data if isinstance(n, dict)])

    def _types(n):
        t = n.get('@type')
        return [t] if isinstance(t, str) else (list(t) if isinstance(t, list) else [])

    def _score(n):
        s = 0
        if n.get('floorSize'):
            s += 3
        off = n.get('offers')
        if isinstance(off, dict) and off.get('price'):
            s += 3
        if n.get('image'):
            s += 1
        if n.get('geo'):
            s += 1
        if n.get('address'):
            s += 1
        if n.get('name'):
            s += 1
        return s

    prod_nodes = [n for n in all_nodes if any(x in ('Product', 'Accommodation', 'Apartment', 'House') for x in _types(n))]
    if prod_nodes:
        main_prod = max(prod_nodes, key=_score)
        # 若主 Product 沒 name,從 RealEstateListing 補
        if not main_prod.get('name'):
            rel = next((n for n in all_nodes if 'RealEstateListing' in _types(n) and n.get('name')), None)
            if rel:
                main_prod = dict(main_prod)
                main_prod['name'] = rel['name']
        return main_prod

    for n in all_nodes:
        if 'RealEstateListing' in _types(n):
            return n
    for n in all_nodes:
        if 'WebPage' in _types(n):
            return n
    return {}


_OG_RE = re.compile(r'<meta[^>]+property=["\']og:(\w+)["\'][^>]+content=["\']([^"\']*)["\']', re.I)


def _parse_og(html):
    """抓 og:* meta。回 dict，鍵為去掉 og: 前綴後的名字（title/description/image/url）。"""
    out = {}
    for m in _OG_RE.finditer(html or ""):
        out[m.group(1).lower()] = m.group(2)
    # 補 og:image 的 content=... 不加引號的罕見變體
    if 'image' not in out:
        m = re.search(r'<meta[^>]+property=["\']og:image["\'][^>]+content=([^\s>]+)', html or "", re.I)
        if m:
            out['image'] = m.group(1).strip('"\'')
    return out


# ── 格式化 helpers ──────────────────────────────────────
def _man(price_yuan):
    """元 → 萬 字串（整數萬顯示如 1,788 萬；非整數萬顯示如 25.3 萬）。"""
    try:
        v = float(price_yuan)
    except (TypeError, ValueError):
        return ""
    if v <= 0:
        return ""
    if v >= 10000:
        w = v / 10000.0
        return (f"{int(w):,} 萬" if w == int(w) else f"{w:,.1f} 萬")
    return f"{int(v):,} 元"


def _ping(size):
    try:
        v = float(size)
    except (TypeError, ValueError):
        return ""
    if v <= 0:
        return ""
    return f"{v:g} 坪"


def _address(ld, og):
    """從 JSON-LD address 取完整地址；壞就從 og:description「位於XXX」抓片段。"""
    a = (ld.get('address') or {}) if isinstance(ld.get('address'), dict) else {}
    region = a.get('addressRegion') or ""
    locality = a.get('addressLocality') or ""
    street = a.get('streetAddress') or ""
    if street:
        if street.startswith(region) or street.startswith(locality):
            return street
        return (region + locality + street) if (region and locality) else (locality + street) or street
    # 退而求其次:從 description 抓「位於XXX」
    desc = (og or {}).get('description') or ""
    m = re.search(r'位於([^\s，,。：]+)', desc)
    if m:
        return m.group(1)
    return ""


# ── 抽取主要欄位 ──────────────────────────────────────
def parse(html, source_url):
    """HTML → dict：{title, price_man, size_ping, rooms, addr, image, lat, lng, url, kind}。
    任何單一欄壞不會中斷其他欄。"""
    ld = _parse_ld(html)
    og = _parse_og(html)
    kind = _kind_of(source_url)

    title = (ld.get('name') or og.get('title') or "").strip()
    # og:title 常有「 - 591售屋網」後綴，去掉比較乾淨
    title = re.sub(r'\s*[-|–]\s*591\S*?網\s*$', '', title)

    offers = ld.get('offers')
    if isinstance(offers, list):
        offers = offers[0] if offers else {}
    offers = offers or {}
    price = offers.get('price')
    price_disp = _man(price)
    if kind == 'rent' and price_disp:
        # 租屋單位是「元/月」而非萬
        try:
            v = int(float(price))
            price_disp = f"{v:,} 元/月"
        except Exception:
            pass

    fs = ld.get('floorSize') or {}
    size_ping = _ping(fs.get('value') if isinstance(fs, dict) else None)

    rooms = ld.get('numberOfRooms')
    rooms_disp = f"{int(rooms)} 房" if isinstance(rooms, (int, float)) and rooms else ""

    addr = _address(ld, og)

    image = og.get('image') or ""
    if (not image) and isinstance(ld.get('image'), list) and ld['image']:
        image = ld['image'][0]

    geo = ld.get('geo') or {}
    lat = geo.get('latitude') if isinstance(geo, dict) else None
    lng = geo.get('longitude') if isinstance(geo, dict) else None

    # 按鈕要帶使用者去「桌機本站」URL(sale.591/rent.591),不是 m.591 也不是 LIFF 中繼頁；
    # og:url 與 JSON-LD 的 url 已經是桌機本站 canonical URL,source_url 當 fallback。
    canonical = (og.get('url') or ld.get('url') or source_url or "").strip()
    # kind 用 canonical 判一次(短網址/m.591 在 _kind_of 判不到 sale/rent)
    if canonical:
        k2 = _kind_of(canonical)
        if k2 != 'other':
            kind = k2

    return {
        'kind': kind,
        'title': title,
        'price_disp': price_disp,
        'size_disp': size_ping,
        'rooms_disp': rooms_disp,
        'addr': addr,
        'image': image,
        'lat': lat,
        'lng': lng,
        'url': canonical,
        'description': (og.get('description') or "").strip(),
    }


# ── fetch ──────────────────────────────────────
class FetchError(Exception):
    pass


def fetch(url):
    """抓 591 頁面文字；失敗 raise FetchError。
    遇短網址/LIFF 中繼頁會先展開到本站 URL(_resolve_url)再抓。"""
    url = _resolve_url(url)
    try:
        r = requests.get(url, headers=_HDRS, timeout=TIMEOUT, allow_redirects=True)
    except Exception as e:
        raise FetchError(f"連線失敗 {type(e).__name__}: {str(e)[:80]}")
    if r.status_code != 200:
        raise FetchError(f"HTTP {r.status_code}")
    text = r.text or ""
    if "頁面不存在" in text[:4000] or "找不到" in text[:2000] and "property" not in text[:2000]:
        raise FetchError("頁面不存在或已下架")
    final_url = getattr(r, 'url', None) or url  # 測試裝置的 FakeResponse 沒 .url,退用原 url
    return text, final_url


# ── Flex 卡 ──────────────────────────────────────
_KIND_META = {
    'sale': {'label': '售屋', 'color': '#e67e22'},
    'rent': {'label': '租屋', 'color': '#27ae60'},
    'new':  {'label': '新建案', 'color': '#8e44ad'},
    'other':{'label': '物件',  'color': '#555555'},
}


def make_flex(info):
    """info dict → Flex JSON（contents）。回 (alt_text, flex_contents)。"""
    meta = _KIND_META.get(info.get('kind') or 'other', _KIND_META['other'])
    title = info.get('title') or '591 物件'
    url = info.get('url') or 'https://www.591.com.tw/'

    body_contents = []
    body_contents.append({"type": "text", "text": f"591 {meta['label']}",
                          "size": "sm", "color": meta['color'], "weight": "bold"})
    body_contents.append({"type": "text", "text": title, "size": "md", "weight": "bold",
                          "wrap": True, "margin": "sm", "color": "#222222"})
    body_contents.append({"type": "separator", "margin": "md"})

    # 價格/坪數/房間
    rows = []
    if info.get('price_disp'):
        rows.append(_row("💰 價格", info['price_disp'], meta['color']))
    bits = [x for x in (info.get('size_disp'), info.get('rooms_disp')) if x]
    if bits:
        rows.append(_row("📐 格局", " ‧ ".join(bits), "#555555"))
    if info.get('addr'):
        rows.append(_row("📍 位置", info['addr'], "#555555"))
    if rows:
        body_contents.append({"type": "box", "layout": "vertical",
                              "spacing": "sm", "margin": "md", "contents": rows})
    elif info.get('description'):
        body_contents.append({"type": "text", "text": info['description'],
                              "size": "sm", "wrap": True, "color": "#555555", "margin": "md"})

    footer_buttons = [{
        "type": "button", "style": "primary", "height": "sm",
        "color": meta['color'],
        "action": {"type": "uri", "label": "在 591 看", "uri": url},
    }]
    if info.get('lat') and info.get('lng'):
        map_url = f"https://map.windsky-sky.com/?lat={info['lat']}&lng={info['lng']}&z=18"
        footer_buttons.append({
            "type": "button", "style": "secondary", "height": "sm",
            "action": {"type": "uri", "label": "地圖上看位置", "uri": map_url},
        })

    bubble = {
        "type": "bubble",
        "body": {"type": "box", "layout": "vertical", "contents": body_contents},
        "footer": {"type": "box", "layout": "vertical", "spacing": "sm", "contents": footer_buttons},
    }
    if info.get('image'):
        bubble["hero"] = {
            "type": "image", "url": info['image'],
            "size": "full", "aspectRatio": "20:13", "aspectMode": "cover",
            "action": {"type": "uri", "uri": url},
        }

    alt = (title + " ‧ " + (info.get('price_disp') or ''))[:60]
    return alt, bubble


def _row(label, value, color):
    return {"type": "box", "layout": "baseline", "spacing": "sm", "contents": [
        {"type": "text", "text": label, "size": "sm", "color": color, "flex": 2},
        {"type": "text", "text": value, "size": "sm", "color": "#222222", "flex": 5, "wrap": True},
    ]}


# ── 一支搞定 ──────────────────────────────────────
def query(message_text):
    """使用者訊息 → (alt, flex_contents) 或 None(表示訊息內沒 591 URL)。
    抓不到 591 頁面時 raise FetchError 讓呼叫端回文字錯誤訊息。"""
    url = extract_591_url(message_text)
    if not url:
        return None
    html, final_url = fetch(url)
    info = parse(html, final_url)
    return make_flex(info)
