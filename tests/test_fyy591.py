# -- coding: utf-8 --
"""591 房屋網址偵測 / 抓取 / 解析 / Flex 卡 的測試。

2026-12-08 新：使用者在 LINE 貼 591 連結→bot 回 Flex 卡(圖、價格、坪數、地址、按鈕)。
"""
import requests

import fyy591
from conftest import FakeResponse


# ── 範例 HTML ──────────────────────────────────────
# 用最精簡但足以解析的真實結構，不複製整頁(太大)。
SALE_HTML = '''<!doctype html><html><head>
<title>台北市民權東路六段1~2房全新完工拎包入住 - 591售屋網</title>
<meta property="og:title" content="台北市民權東路六段1~2房全新完工拎包入住 - 591售屋網" />
<meta property="og:url" content="https://sale.591.com.tw/home/house/detail/2/21273688.html" />
<meta property="og:image" content="https://img2.591.com.tw/house/aa.jpg" />
<meta property="og:description" content="台北市內湖區住宅出售：總價1788萬，面積12.63坪，位於聖騎仕，更多出售詳情！" />
<script id="sale-detail-structured-data" type="application/ld+json">{"@context":"https://schema.org","@graph":[
{"@type":"WebPage","@id":"x#webpage","name":"頁名"},
{"@type":["Product","Apartment"],"@id":"x#property","name":"台北市民權東路六段1~2房全新完工拎包入住",
 "url":"https://sale.591.com.tw/home/house/detail/2/21273688.html","sku":"S21273688",
 "image":["https://img2.591.com.tw/house/bb.jpg","https://img2.591.com.tw/house/cc.jpg"],
 "address":{"@type":"PostalAddress","streetAddress":"台北市內湖區民權東路六段123巷","addressLocality":"內湖區","addressRegion":"台北市","addressCountry":"TW"},
 "geo":{"@type":"GeoCoordinates","latitude":25.0698526,"longitude":121.5932136},
 "floorSize":{"@type":"QuantitativeValue","value":12.63,"unitText":"坪"},
 "numberOfRooms":2,
 "offers":{"@type":"Offer","url":"x","price":17880000,"priceCurrency":"TWD"}}]}</script>
</head><body></body></html>'''

RENT_HTML = '''<!doctype html><html><head>
<title>大直最美河景 - 591租屋網</title>
<meta property="og:title" content="大直最美河景 - 591租屋網" />
<meta property="og:image" content="https://img2.591.com.tw/house/rr.png" />
<meta property="og:description" content="台北市中山區整層住家出租：租金22萬/月，面積88坪，位於基湖路157巷" />
<script type="application/ld+json">{"@context":"https://schema.org","@graph":[
{"@type":"RealEstateListing","@id":"r#webpage","name":"大直最美河景"},
{"@type":["Product","Accommodation"],"@id":"r#property","name":"大直最美河景",
 "url":"https://rent.591.com.tw/22448713",
 "image":["https://img2.591.com.tw/house/rr.png"],
 "floorSize":{"@type":"QuantitativeValue","value":88.78,"unitText":"坪"},
 "offers":{"@type":"Offer","url":"r","price":220000,"priceCurrency":"TWD"}}]}</script>
</head></html>'''

NOT_FOUND_HTML = '<!doctype html><html><head><title>591--對不起，您訪問的頁面不存在</title></head><body>頁面不存在</body></html>'

CORRUPT_LD_HTML = '''<!doctype html><html><head>
<meta property="og:title" content="只剩 og 的物件" />
<meta property="og:image" content="https://img2.591.com.tw/house/dd.jpg" />
<meta property="og:description" content="位於某路，其他資料壞了" />
<script type="application/ld+json">{這不是合法 JSON}</script>
</head></html>'''


# ── URL 偵測 ──────────────────────────────────────
def test_extract_url_sale():
    assert fyy591.extract_591_url('看看這個 https://sale.591.com.tw/home/house/detail/2/21273688.html 不錯') \
        == 'https://sale.591.com.tw/home/house/detail/2/21273688.html'


def test_extract_url_rent_short():
    assert fyy591.extract_591_url('https://rent.591.com.tw/22448713') \
        == 'https://rent.591.com.tw/22448713'


def test_extract_url_new_build():
    assert fyy591.extract_591_url('https://new.591.com.tw/home/house/case/12345.html') \
        == 'https://new.591.com.tw/home/house/case/12345.html'


def test_extract_url_strips_trailing_punct():
    assert fyy591.extract_591_url('看看 https://sale.591.com.tw/home/house/detail/2/21273688.html，如何？') \
        == 'https://sale.591.com.tw/home/house/detail/2/21273688.html'


def test_extract_url_no_url_returns_none():
    assert fyy591.extract_591_url('高雄市三民區民族一路100號') is None
    assert fyy591.extract_591_url('') is None
    assert fyy591.extract_591_url(None) is None


def test_extract_url_non_591_url_returns_none():
    assert fyy591.extract_591_url('請看 https://example.com/x 不是 591') is None


def test_extract_url_short_591_to():
    """★ 591 APP 分享的格式：『住宅出售，2180 萬元，詳情：https://591.to/ePmfN 來自【591APP】』"""
    assert fyy591.extract_591_url(
        '住宅出售，2180 萬元，詳情：https://591.to/ePmfN 來自【591APP】'
    ) == 'https://591.to/ePmfN'


def test_extract_url_mobile_591():
    assert fyy591.extract_591_url('https://m.591.com.tw/v2/sale/21130020') \
        == 'https://m.591.com.tw/v2/sale/21130020'


# ── _kind_of ──────────────────────────────────────
def test_kind_sale():
    assert fyy591._kind_of('https://sale.591.com.tw/anything') == 'sale'


def test_kind_rent():
    assert fyy591._kind_of('https://rent.591.com.tw/22448713') == 'rent'


def test_kind_new():
    assert fyy591._kind_of('https://new.591.com.tw/home/house/case/x.html') == 'new'


# ── parse ──────────────────────────────────────
def test_parse_sale_full():
    info = fyy591.parse(SALE_HTML, 'https://sale.591.com.tw/home/house/detail/2/21273688.html')
    assert info['kind'] == 'sale'
    assert '民權東路' in info['title']
    assert '591' not in info['title']            # 去掉「- 591售屋網」後綴
    assert info['price_disp'] == '1,788 萬'
    assert info['size_disp'] == '12.63 坪'
    assert info['rooms_disp'] == '2 房'
    assert '台北市內湖區民權東路六段' in info['addr']
    assert info['lat'] == 25.0698526
    assert info['lng'] == 121.5932136
    assert info['image'].startswith('https://img2.591.com.tw/')


def test_parse_rent_merges_realestate_and_product():
    """★ rent.591 把名字放 RealEstateListing、把 floorSize/offers 放另一個 Product 節點;
    壞案:挑到 RealEstateListing → price/size 全空。要能正確挑到 Product 節點並補回 name。"""
    info = fyy591.parse(RENT_HTML, 'https://rent.591.com.tw/22448713')
    assert info['kind'] == 'rent'
    assert info['title'].startswith('大直最美河景')
    assert info['price_disp'] == '220,000 元/月'  # 租屋不換萬,用「元/月」
    assert info['size_disp'] == '88.78 坪'
    assert info['addr']                             # 至少從 og:description 抓到「位於基湖路」
    assert info['image'].startswith('https://img2.591.com.tw/')
    # 租屋 JSON-LD 沒 geo
    assert info['lat'] is None
    assert info['lng'] is None


def test_parse_corrupt_json_ld_falls_back_to_og():
    """壞掉的 JSON-LD 不該讓整張卡失敗,從 og 標籤湊出最低限度。"""
    info = fyy591.parse(CORRUPT_LD_HTML, 'https://sale.591.com.tw/fake')
    assert info['title'] == '只剩 og 的物件'
    assert info['image'].startswith('https://img2.591.com.tw/')
    # 從 og:description「位於某路」抓到地址片段
    assert '某路' in info['addr']
    # 價格/坪數都沒有,但不會崩
    assert info['price_disp'] == ''
    assert info['size_disp'] == ''


def test_parse_missing_everything_is_graceful():
    info = fyy591.parse('<html><head></head></html>', 'https://sale.591.com.tw/x')
    assert info['title'] == ''
    assert info['price_disp'] == ''
    assert info['addr'] == ''
    assert info['image'] == ''
    assert info['lat'] is None


# ── _resolve_url (短網址/LIFF 展開) ──────────────────────────────────────
def test_resolve_591_to_follows_to_liff_then_real(net):
    """591.to → 302 line-liff.591.com.tw/redirect?url=<encoded real> → 真正 URL。"""
    net.add('https://591.to/', FakeResponse(302, headers={
        'Location': 'https://line-liff.591.com.tw/redirect?url=https%3A%2F%2Fm.591.com.tw%2Fv2%2Fsale%2F21130020&sid=X&sdt=ios'}))
    real = fyy591._resolve_url('https://591.to/ePmfN')
    assert real == 'https://m.591.com.tw/v2/sale/21130020'


def test_resolve_passthrough_for_regular_url():
    """一般 sale.591 URL 不走任何展開,原路返回。"""
    u = 'https://sale.591.com.tw/home/house/detail/2/21273688.html'
    assert fyy591._resolve_url(u) == u


def test_resolve_591_to_with_broken_redirect_returns_original(net):
    """591.to 回 302 但沒 Location → 保留原 url,讓後續 fetch() 報錯。"""
    net.add('https://591.to/', FakeResponse(302, headers={}))
    # 不該 raise
    r = fyy591._resolve_url('https://591.to/broken')
    assert r == 'https://591.to/broken'


# ── fetch ──────────────────────────────────────
def test_fetch_success(net):
    net.add('https://sale.591.com.tw/', FakeResponse(200, text=SALE_HTML))
    html, final = fyy591.fetch('https://sale.591.com.tw/home/house/detail/2/21273688.html')
    assert '民權東路' in html


def test_fetch_short_url_resolves_then_fetches(net):
    """貼短網址 → fetch 內先展開到 m.591 再抓實際頁面。"""
    net.add('https://591.to/', FakeResponse(302, headers={
        'Location': 'https://line-liff.591.com.tw/redirect?url=https%3A%2F%2Fm.591.com.tw%2Fv2%2Fsale%2F21130020'}))
    net.add('https://m.591.com.tw/', FakeResponse(200, text=SALE_HTML))
    html, final = fyy591.fetch('https://591.to/ePmfN')
    assert '民權東路' in html
    # 驗證確實打了 m.591,不是 591.to
    m_calls = net.calls_to('https://m.591.com.tw/')
    assert len(m_calls) == 1


def test_fetch_404_raises(net):
    net.add('https://sale.591.com.tw/', FakeResponse(404, text='not found'))
    import pytest
    with pytest.raises(fyy591.FetchError) as ei:
        fyy591.fetch('https://sale.591.com.tw/x')
    assert '404' in str(ei.value)


def test_fetch_timeout_raises(net):
    net.add('https://sale.591.com.tw/', requests.exceptions.Timeout('slow'))
    import pytest
    with pytest.raises(fyy591.FetchError):
        fyy591.fetch('https://sale.591.com.tw/x')


def test_fetch_page_not_found_text_raises(net):
    """591 回 200 但內文是『頁面不存在』(下架) → 當失敗,不要給使用者回空卡。"""
    net.add('https://sale.591.com.tw/', FakeResponse(200, text=NOT_FOUND_HTML))
    import pytest
    with pytest.raises(fyy591.FetchError):
        fyy591.fetch('https://sale.591.com.tw/x')


# ── Flex 卡結構 ──────────────────────────────────────
def test_make_flex_sale_has_map_button():
    info = fyy591.parse(SALE_HTML, 'https://sale.591.com.tw/home/house/detail/2/21273688.html')
    alt, bubble = fyy591.make_flex(info)
    assert '民權東路' in alt
    assert bubble['type'] == 'bubble'
    assert bubble['hero']['url'].startswith('https://img2.591.com.tw/')
    footers = bubble['footer']['contents']
    labels = [b['action']['label'] for b in footers]
    assert '在 591 看' in labels
    # 售屋有 lat/lng → 要有地圖按鈕
    assert any('地圖' in l for l in labels)


def test_make_flex_rent_no_geo_no_map_button():
    info = fyy591.parse(RENT_HTML, 'https://rent.591.com.tw/22448713')
    _, bubble = fyy591.make_flex(info)
    labels = [b['action']['label'] for b in bubble['footer']['contents']]
    assert '在 591 看' in labels
    # 租屋沒 lat/lng → 不該有地圖按鈕
    assert not any('地圖' in l for l in labels)


def test_make_flex_fallback_only_og_still_renders():
    """只有 og 標籤、沒結構化資料 → 卡還是要能生成,不中斷。"""
    info = fyy591.parse(CORRUPT_LD_HTML, 'https://sale.591.com.tw/x')
    alt, bubble = fyy591.make_flex(info)
    assert alt                                      # 至少有標題
    assert bubble['hero']['url']                    # 有圖
    assert bubble['body']['contents']               # body 不空


# ── query 一支搞定 ──────────────────────────────────────
def test_query_no_url_returns_none():
    assert fyy591.query('高雄市三民區民族一路100號') is None


def test_query_success(net):
    net.add('https://sale.591.com.tw/', FakeResponse(200, text=SALE_HTML))
    card = fyy591.query('看 https://sale.591.com.tw/home/house/detail/2/21273688.html')
    assert card is not None
    alt, bubble = card
    assert bubble['type'] == 'bubble'


# ── app.py 整合（透過 LINE webhook）──────────────────────────────────────
def test_integration_591_url_replies_flex(say, line, net):
    """使用者貼 591 URL → bot 回 Flex 卡,不是文字錯誤。"""
    net.add('https://sale.591.com.tw/', FakeResponse(200, text=SALE_HTML))
    say('https://sale.591.com.tw/home/house/detail/2/21273688.html')
    assert len(line.replies) == 1
    msg = line.replies[0][1][0]
    assert hasattr(msg, 'alt_text'), '應該是 FlexSendMessage'
    assert '民權東路' in msg.alt_text


def test_integration_591_fetch_fail_replies_text(say, line, net):
    """591 連不上 → 回文字『這個 591 連結打不開』,不要吐 traceback 給使用者。"""
    net.add('https://sale.591.com.tw/', FakeResponse(503, text='down'))
    say('https://sale.591.com.tw/home/house/detail/2/21273688.html')
    assert line.reply_texts
    msg = line.reply_texts[0]
    assert '591' in msg
    assert '打不開' in msg or '暫時' in msg


def test_integration_591_url_detected_before_realestate(say, line, net):
    """URL 跟『看看 X路 123 號』用詞片段偶爾會像地址關鍵字;要先走 591 分支。"""
    net.add('https://sale.591.com.tw/', FakeResponse(200, text=SALE_HTML))
    say('https://sale.591.com.tw/home/house/detail/2/21273688.html 高雄市三民區民族一路100號')
    # 只要走到 591 分支(產 Flex 卡)就 OK,不會打到 landmap /api/address
    msg = line.replies[0][1][0]
    assert hasattr(msg, 'alt_text')
    # 沒打 landmap
    assert not net.calls_to('https://map.windsky-sky.com/')


def test_integration_591_page_not_found(say, line, net):
    """貼了一個下架的連結 → 文字說物件不在,不要吐空卡。"""
    net.add('https://sale.591.com.tw/', FakeResponse(200, text=NOT_FOUND_HTML))
    say('https://sale.591.com.tw/home/house/detail/2/99999999.html')
    assert line.reply_texts
    assert '591' in line.reply_texts[0]


def test_integration_591_short_url_from_app(say, line, net):
    """★ 使用者從 591 APP 分享的格式：『住宅出售，2180 萬元，詳情：https://591.to/XXX 來自【591APP】』
    要能展開短網址並回 Flex 卡。這是原始 bug 回報的情境。"""
    net.add('https://591.to/', FakeResponse(302, headers={
        'Location': 'https://line-liff.591.com.tw/redirect?url=https%3A%2F%2Fm.591.com.tw%2Fv2%2Fsale%2F21130020'}))
    net.add('https://m.591.com.tw/', FakeResponse(200, text=SALE_HTML))
    say('住宅出售，2180 萬元，詳情：https://591.to/ePmfN 來自【591APP】')
    assert len(line.replies) == 1
    msg = line.replies[0][1][0]
    assert hasattr(msg, 'alt_text'), '應該是 FlexSendMessage,不是文字錯誤'


def test_canonical_url_used_in_button_not_mobile_or_liff(say, line, net):
    """展開到 m.591 後,卡片按鈕要點回桌機本站(from og:url),不是 m.591 也不是 LIFF。"""
    net.add('https://591.to/', FakeResponse(302, headers={
        'Location': 'https://line-liff.591.com.tw/redirect?url=https%3A%2F%2Fm.591.com.tw%2Fv2%2Fsale%2F21273688'}))
    net.add('https://m.591.com.tw/', FakeResponse(200, text=SALE_HTML))
    say('https://591.to/short')
    msg = line.replies[0][1][0]
    # LINE SDK 把 dict 包成物件:走屬性
    uri = msg.contents.footer.contents[0].action.uri
    assert 'sale.591.com.tw' in uri
    assert 'liff' not in uri
    assert '/v2/' not in uri
