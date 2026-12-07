# -- coding: utf-8 --
"""房地查詢(地址/地號/社區名)的錯誤區分測試。

修 2026-12-05：landmap 掛掉時原本回「查不到這個地址/地號」害使用者以為自己打錯；
改成分清楚「連不上(ServiceUnavailable)」與「真的查無(None)」。順便移掉會被多執行緒
污染的 `LAST_ERR` 全域變數。
"""
import requests

from conftest import FakeResponse

ADDRESS_URL = 'https://map.windsky-sky.com/api/address'
LANDLOCATE_URL = 'https://map.windsky-sky.com/api/landlocate'
PARCEL_URL = 'https://map.windsky-sky.com/api/parcel'
LUZZONE_URL = 'https://map.windsky-sky.com/api/luzzone'
LVR_NEARBY_URL = 'https://map.windsky-sky.com/api/lvr_nearby'
LVR_COMMUNITY_URL = 'https://map.windsky-sky.com/api/lvr_community'
COMMUNITY_URL = 'https://map.windsky-sky.com/api/community_search'


# ── 地址查詢 ──────────────────────────────────────
def test_address_landmap_503_says_service_unavailable(say, line, net):
    """★ landmap 回 503 → 要說『查詢服務暫時無法使用』，不是『查不到』(害使用者以為自己打錯)。"""
    net.add(ADDRESS_URL, FakeResponse(503, text='Service Unavailable'))
    say('高雄市三民區民族一路100號')
    assert line.reply_texts, '應該有回覆'
    msg = line.reply_texts[0]
    assert '暫時無法使用' in msg
    assert '查不到' not in msg
    assert '打錯' not in msg or '不是你打錯' in msg   # 允許訊息內含「不是你打錯」反過來澄清


def test_address_timeout_says_service_unavailable(say, line, net):
    net.add(ADDRESS_URL, requests.exceptions.Timeout('too slow'))
    say('高雄市三民區民族一路100號')
    msg = line.reply_texts[0]
    assert '暫時無法使用' in msg
    assert '查不到' not in msg


def test_address_connection_error_says_service_unavailable(say, line, net):
    net.add(ADDRESS_URL, requests.exceptions.ConnectionError('down'))
    say('高雄市三民區民族一路100號')
    msg = line.reply_texts[0]
    assert '暫時無法使用' in msg


def test_address_not_json_says_service_unavailable(say, line, net):
    """landmap 回 HTML(例如 Cloudflare 攔截頁) → 不是『查不到』。"""
    net.add(ADDRESS_URL, FakeResponse(200, text='<html>cloudflare challenge</html>'))
    say('高雄市三民區民族一路100號')
    msg = line.reply_texts[0]
    assert '暫時無法使用' in msg


def test_address_truly_not_found_says_truly_not_found(say, line, net):
    """真的查無(200 + 空 results) → 回『查不到』讓使用者檢查輸入。"""
    net.add(ADDRESS_URL, FakeResponse(200, {'results': []}))
    say('高雄市三民區民族一路100號')
    msg = line.reply_texts[0]
    assert '查不到' in msg
    assert '暫時無法使用' not in msg


# ── 地號查詢 ──────────────────────────────────────
def test_landno_landmap_503_says_service_unavailable(say, line, net):
    net.add(LANDLOCATE_URL, FakeResponse(503))
    say('高雄市三民區民族段100')
    msg = line.reply_texts[0]
    assert '暫時無法使用' in msg
    assert '查不到' not in msg


def test_landno_truly_not_found_says_truly_not_found(say, line, net):
    """有行政區但 landmap 說 status!=OK → 真查無，不是服務掛。"""
    net.add(LANDLOCATE_URL, FakeResponse(200, {'status': 'NOT_FOUND'}))
    say('高雄市三民區民族段100')
    msg = line.reply_texts[0]
    assert '查不到' in msg


# ── 社區名 ──────────────────────────────────────
def test_community_landmap_503_says_service_unavailable(say, line, net):
    net.add(COMMUNITY_URL, FakeResponse(503))
    say('富邦御花園')
    msg = line.reply_texts[0]
    assert '暫時連不上' in msg or '暫時無法使用' in msg


def test_community_truly_empty_does_not_say_service_unavailable(say, line, net):
    """社區真查無 → 不會回『暫時無法使用』(落到預設回覆或無聲)。"""
    net.add(COMMUNITY_URL, FakeResponse(200, {'results': []}))
    say('不存在的社區名')
    # 允許預設回覆或無回覆,但不能說服務掛
    for m in line.reply_texts:
        assert '暫時無法使用' not in m and '暫時連不上' not in m


# ── 正常流程 ──────────────────────────────────────
def test_address_normal_flow_returns_flex(say, line, net):
    """正常回應 → 回 Flex 卡,不是純文字錯誤。"""
    net.add(ADDRESS_URL, FakeResponse(200, {
        'results': [{'name': '高雄市三民區民族一路100號', 'lat': 22.6, 'lng': 120.3, 'lot_src': 'easymap'}]
    }))
    net.add(PARCEL_URL, FakeResponse(200, {'status': 'OK', 'sectName': '民族段', 'landNo': '100'}))
    net.add(LUZZONE_URL, FakeResponse(200, {'status': 'OK', 'zone': '第三種住宅區', 'short': '住三'}))
    net.add(LVR_NEARBY_URL, FakeResponse(200, {'items': [], 'self': {}, 'total': 0}))
    net.add(LVR_COMMUNITY_URL, FakeResponse(200, {'com': ''}))
    say('高雄市三民區民族一路100號')
    assert len(line.replies) == 1
    msg = line.replies[0][1][0]
    assert msg.alt_text.startswith('房地查詢：')
    assert line.reply_texts == []       # 走 Flex 不走 text


def test_card_robust_to_partial_api_failures(say, line, net):
    """主查詢 /api/address 成功,但內部 parcel/luzzone/lvr_nearby 都掛 → 卡還是要能生成(局部容錯)。
    這段掛不影響知道那個地點在哪,不應整張卡退回「連不上」。"""
    net.add(ADDRESS_URL, FakeResponse(200, {
        'results': [{'name': '高雄市三民區民族一路100號', 'lat': 22.6, 'lng': 120.3, 'lot_src': 'easymap'}]
    }))
    net.add(PARCEL_URL, FakeResponse(503))
    net.add(LUZZONE_URL, FakeResponse(503))
    net.add(LVR_NEARBY_URL, FakeResponse(503))
    net.add(LVR_COMMUNITY_URL, FakeResponse(503))
    say('高雄市三民區民族一路100號')
    assert len(line.replies) == 1
    msg = line.replies[0][1][0]
    assert msg.alt_text.startswith('房地查詢：')


# ── 內部實作保證:LAST_ERR 全域變數不能回來 ────────────────────
def test_no_module_level_mutable_error_state():
    """realestate 模組**不可以**有 module-level 的可變錯誤旗標(例如 LAST_ERR)。
    原因：Render 的 gunicorn 是多執行緒,兩個使用者同時查會互相覆蓋,錯誤訊息串到別人的查詢。
    2026-12-05 已改用 ServiceUnavailable 例外,錯誤走回呼叫棧、綁在那一筆查詢上。"""
    import realestate
    assert not hasattr(realestate, 'LAST_ERR'), (
        '請不要加回 LAST_ERR;改用 raise ServiceUnavailable(...)'
    )


def test_service_unavailable_is_exported():
    """app.py 要能靠 realestate.ServiceUnavailable 分辨「連不上」vs「查無」。"""
    import realestate
    assert hasattr(realestate, 'ServiceUnavailable')
    assert issubclass(realestate.ServiceUnavailable, Exception)


def test_second_query_not_affected_by_first_failure(say, line, net):
    """★ 同執行緒先失敗再成功,第二筆不應被第一筆的錯誤訊息污染(回歸測試)。
    舊版 LAST_ERR 若沒清乾淨,第二筆明明成功、卻可能被誤判成連不上。"""
    # 動態路由:第一次 503、第二次成功
    calls = {'n': 0}
    def addr_handler(call):
        calls['n'] += 1
        if calls['n'] == 1:
            return FakeResponse(503, text='down')
        return FakeResponse(200, {
            'results': [{'name': '高雄市鼓山區美術館路187號', 'lat': 22.65, 'lng': 120.28, 'lot_src': 'easymap'}]
        })
    net.add(ADDRESS_URL, addr_handler)
    net.add(PARCEL_URL, FakeResponse(200, {'status': 'OK', 'sectName': '美術段', 'landNo': '1'}))
    net.add(LUZZONE_URL, FakeResponse(200, {'status': 'OK', 'zone': '住三', 'short': '住三'}))
    net.add(LVR_NEARBY_URL, FakeResponse(200, {'items': [], 'self': {}, 'total': 0}))
    net.add(LVR_COMMUNITY_URL, FakeResponse(200, {'com': ''}))

    say('高雄市三民區民族一路100號')             # 第一筆: 503
    say('高雄市鼓山區美術館路187號')             # 第二筆: 應該成功、回 Flex

    assert len(line.replies) == 2
    first = line.replies[0][1][0]                # 第一筆: TextSendMessage
    assert '暫時無法使用' in first.text
    second = line.replies[1][1][0]                # 第二筆: 應該是 Flex
    assert hasattr(second, 'alt_text')
    assert second.alt_text.startswith('房地查詢：')
