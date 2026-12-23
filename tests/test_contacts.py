# -- coding: utf-8 --
"""通訊錄下載權限：阿生地圖登入＋公司同事驗證；舊共用權杖只在過渡期有效。

請求的樣子對應 landreg-desktop/main.py 的 _contacts_headers()：
  X-Landmap-Ticket = 阿生地圖發的短效通行證(12-23 起，只能問是不是同事、1 小時作廢)
  X-Landmap-Session = 阿生地圖完整登入憑證(舊版桌面，過渡期到 LANDMAP_SESSION_LEGACY_UNTIL)
  X-Contacts-Token = 舊共用權杖(過渡期)
阿生地圖的回應樣子在 tests/contracts/landmap_auth_company.json。
"""
import base64

import pytest
import requests

import app as bot
from conftest import TEST_ENV, FakeResponse, load_contract

COMPANY_URL = 'https://map.windsky-sky.com/api/auth/company'
LEGACY = {'X-Contacts-Token': TEST_ENV['CONTACTS_DL_TOKEN']}
SESSION = {'X-Landmap-Session': 'sess-abc'}
XLSX = b'PK\x03\x04' + b'x' * 200


@pytest.fixture
def stored(db):
    db.save_app_file('contacts_xlsx', base64.b64encode(XLSX).decode(), '2026-11-01T10:00:00')


@pytest.fixture
def landmap(net):
    """landmap('member') → 阿生地圖照範例回「是公司成員」。"""
    samples = load_contract('landmap_auth_company.json')['responses']

    def _set(kind):
        s = samples[kind]
        net.add(COMPANY_URL, FakeResponse(s['status'], s['json']))
    return _set


@pytest.fixture
def legacy_open(monkeypatch):
    monkeypatch.setattr(bot, 'CONTACTS_LEGACY_UNTIL', '2099-12-31')


@pytest.fixture
def legacy_closed(monkeypatch):
    monkeypatch.setattr(bot, 'CONTACTS_LEGACY_UNTIL', '2000-01-01')


def _age(sec):
    """假裝過了 sec 秒：快取裡的「確認時間」和「記到幾點」一起往前撥"""
    bot._CO_CACHE.update({k: (ok, how, t - sec, until - sec) for k, (ok, how, t, until) in bot._CO_CACHE.items()})


# ── 阿生地圖登入 ──
@pytest.mark.parametrize('kind', ['member', 'admin'])
def test_staff_session_downloads_file(kind, client, stored, landmap, legacy_closed, net):
    landmap(kind)
    r = client.get('/contacts/download', headers=SESSION)
    assert r.status_code == 200
    assert r.data == XLSX
    assert r.headers['X-Contacts-Updated'] == '2026-11-01T10:00:00'
    assert net.calls_to(COMPANY_URL)[0]['cookies'] == {'session': 'sess-abc'}


@pytest.mark.parametrize('kind', ['not_staff', 'blocked'])
def test_non_staff_session_is_403_not_staff(kind, client, stored, landmap, legacy_closed):
    landmap(kind)
    r = client.get('/contacts/download', headers=SESSION)
    assert r.status_code == 403
    assert r.get_json() == {'status': 'NOT_STAFF'}      # 主程式靠這個字顯示「帳號還沒被認定是同事」


def test_non_staff_is_refused_even_with_valid_legacy_token(client, stored, landmap, legacy_open):
    landmap('not_staff')
    r = client.get('/contacts/download', headers=dict(SESSION, **LEGACY))
    assert r.status_code == 403


def test_expired_session_is_401_login_required(client, stored, landmap, legacy_closed):
    landmap('not_logged_in')
    r = client.get('/contacts/download', headers=SESSION)
    assert r.status_code == 401
    assert r.get_json() == {'status': 'LOGIN_REQUIRED'}


def test_no_credentials_is_401(client, stored, legacy_open, net):
    r = client.get('/contacts/download')
    assert r.status_code == 401
    assert net.calls_to(COMPANY_URL) == []


def test_staff_result_cached_for_10_minutes(client, stored, landmap, legacy_closed, net):
    landmap('member')
    for _ in range(3):
        assert client.get('/contacts/download', headers=SESSION).status_code == 200
    assert len(net.calls_to(COMPANY_URL)) == 1
    _age(601)
    assert client.get('/contacts/download', headers=SESSION).status_code == 200
    assert len(net.calls_to(COMPANY_URL)) == 2


# ── ★12-23 短效通行證(桌面版新版送 X-Landmap-Ticket，不再交出完整登入憑證) ──
TICKET = {'X-Landmap-Ticket': 'lmt_abc'}


@pytest.fixture
def session_legacy_closed(monkeypatch):
    monkeypatch.setattr(bot, 'LANDMAP_SESSION_LEGACY_UNTIL', '2000-01-01')


@pytest.mark.parametrize('kind', ['member', 'admin'])
def test_staff_ticket_downloads_file_and_is_sent_as_header_not_cookie(kind, client, stored, landmap, legacy_closed, net):
    landmap(kind)
    r = client.get('/contacts/download', headers=TICKET)
    assert r.status_code == 200 and r.data == XLSX
    call = net.calls_to(COMPANY_URL)[0]
    assert call['headers']['X-Landmap-Ticket'] == 'lmt_abc'
    assert not call.get('cookies')                       # 通行證不當登入 cookie 用


def test_non_staff_ticket_is_403(client, stored, landmap, legacy_closed):
    landmap('not_staff')
    assert client.get('/contacts/download', headers=TICKET).get_json() == {'status': 'NOT_STAFF'}


def test_expired_ticket_is_401(client, stored, landmap, legacy_closed):
    landmap('not_logged_in')
    r = client.get('/contacts/download', headers=TICKET)
    assert r.status_code == 401 and r.get_json() == {'status': 'LOGIN_REQUIRED'}


def test_ticket_preferred_over_session_when_both_sent(client, stored, landmap, legacy_closed, net):
    landmap('member')
    assert client.get('/contacts/download', headers=dict(TICKET, **SESSION)).status_code == 200
    call = net.calls_to(COMPANY_URL)[0]
    assert call['headers'].get('X-Landmap-Ticket') == 'lmt_abc' and not call.get('cookies')


def test_full_session_refused_after_transition(client, stored, landmap, legacy_closed, session_legacy_closed, net):
    """過渡期一過，舊版桌面送來的完整登入憑證直接不收(連問都不去問阿生地圖)"""
    landmap('member')
    r = client.get('/contacts/download', headers=SESSION)
    assert r.status_code == 401
    assert net.calls_to(COMPANY_URL) == []


def test_ticket_and_session_cached_separately(client, stored, landmap, legacy_closed, net):
    landmap('member')
    client.get('/contacts/download', headers={'X-Landmap-Ticket': 'same'})
    client.get('/contacts/download', headers={'X-Landmap-Session': 'same'})
    assert len(net.calls_to(COMPANY_URL)) == 2


def test_ticket_no_7_day_fallback_when_landmap_down(client, stored, landmap, net, legacy_closed):
    """Dot 12-23：臨時通行證 1 小時作廢，阿生地圖連不上時不可以靠「以前確認過」放行(舊完整登入才有 7 天備援)"""
    landmap('member')
    assert client.get('/contacts/download', headers=TICKET).status_code == 200
    _age(3600)
    net.add(COMPANY_URL, requests.exceptions.ConnectionError('down'))
    assert client.get('/contacts/download', headers=TICKET).status_code == 503


def test_ticket_cache_only_5_minutes(client, stored, landmap, legacy_closed, net):
    landmap('member_ticket')
    assert client.get('/contacts/download', headers=TICKET).status_code == 200
    _age(301)
    assert client.get('/contacts/download', headers=TICKET).status_code == 200
    assert len(net.calls_to(COMPANY_URL)) == 2      # 超過 5 分鐘就重問阿生地圖(停用帳號很快生效)


def test_ticket_cache_never_outlives_ticket(client, stored, landmap, legacy_closed, net):
    """Dot 12-23：通行證只剩 40 秒 → 快取最多記 40 秒(不能作廢後還多認幾分鐘)"""
    net.add(COMPANY_URL, FakeResponse(200, dict(load_contract('landmap_auth_company.json')['responses']['member_ticket']['json'], ticket_ttl=40)))
    assert client.get('/contacts/download', headers=TICKET).status_code == 200
    _age(39)
    assert client.get('/contacts/download', headers=TICKET).status_code == 200
    assert len(net.calls_to(COMPANY_URL)) == 1      # 還沒到期：用記住的
    _age(2)
    client.get('/contacts/download', headers=TICKET)
    assert len(net.calls_to(COMPANY_URL)) == 2      # 過了通行證的到期時間：一定重問


def test_ticket_long_life_still_capped_5_minutes(client, stored, landmap, legacy_closed, net):
    landmap('member_ticket')                        # 範例：還剩 3540 秒
    client.get('/contacts/download', headers=TICKET)
    _age(299)
    client.get('/contacts/download', headers=TICKET)
    assert len(net.calls_to(COMPANY_URL)) == 1
    _age(2)
    client.get('/contacts/download', headers=TICKET)
    assert len(net.calls_to(COMPANY_URL)) == 2


def test_ticket_without_ttl_only_cached_60_seconds(client, stored, landmap, legacy_closed, net):
    landmap('member')                               # 沒附 ticket_ttl(不該發生)→ 保守只記 60 秒
    client.get('/contacts/download', headers=TICKET)
    _age(59)
    client.get('/contacts/download', headers=TICKET)
    assert len(net.calls_to(COMPANY_URL)) == 1
    _age(2)
    client.get('/contacts/download', headers=TICKET)
    assert len(net.calls_to(COMPANY_URL)) == 2

def test_tokens_compared_in_constant_time():
    src = open(bot.__file__, encoding='utf-8').read()
    assert 'token != FEEDBACK_TOKEN' not in src
    assert 'token != CONTACTS_ADMIN_TOKEN' not in src
    assert 'token == CONTACTS_DL_TOKEN' not in src


# ── 阿生地圖連不上 ──
def test_landmap_down_and_never_verified_is_503(client, stored, net, legacy_closed):
    net.add(COMPANY_URL, requests.exceptions.ConnectionError('down'))
    r = client.get('/contacts/download', headers=SESSION)
    assert r.status_code == 503
    assert r.get_json() == {'status': 'ERROR'}


def test_landmap_down_but_verified_within_7_days_still_allowed(client, stored, landmap, net, legacy_closed):
    landmap('member')
    assert client.get('/contacts/download', headers=SESSION).status_code == 200
    # 三天後阿生地圖掛了
    _age(3 * 86400)
    net.add(COMPANY_URL, requests.exceptions.ConnectionError('down'))
    assert client.get('/contacts/download', headers=SESSION).status_code == 200


def test_landmap_down_and_verified_more_than_7_days_ago_is_503(client, stored, landmap, net, legacy_closed):
    landmap('member')
    assert client.get('/contacts/download', headers=SESSION).status_code == 200
    _age(8 * 86400)
    net.add(COMPANY_URL, requests.exceptions.ConnectionError('down'))
    assert client.get('/contacts/download', headers=SESSION).status_code == 503


def test_landmap_down_falls_back_to_legacy_token_during_transition(client, stored, net, legacy_open):
    net.add(COMPANY_URL, requests.exceptions.ConnectionError('down'))
    assert client.get('/contacts/download', headers=dict(SESSION, **LEGACY)).status_code == 200


def test_landmap_garbage_reply_is_treated_as_down(client, stored, net, legacy_closed):
    net.add(COMPANY_URL, FakeResponse(502, None, text='<html>Bad gateway</html>'))
    assert client.get('/contacts/download', headers=SESSION).status_code == 503


# ── 舊共用權杖 ──
def test_legacy_token_works_during_transition(client, stored, legacy_open):
    assert client.get('/contacts/download', headers=LEGACY).status_code == 200
    assert client.get('/contacts/download?token=' + TEST_ENV['CONTACTS_DL_TOKEN']).status_code == 200


def test_legacy_token_refused_after_transition(client, stored, legacy_closed):
    r = client.get('/contacts/download', headers=LEGACY)
    assert r.status_code == 401
    assert r.get_json() == {'status': 'LOGIN_REQUIRED'}


def test_legacy_token_still_works_on_the_last_day(client, stored, monkeypatch):
    import datetime
    today_tw = (datetime.datetime.utcnow() + datetime.timedelta(hours=8)).strftime('%Y-%m-%d')
    monkeypatch.setattr(bot, 'CONTACTS_LEGACY_UNTIL', today_tw)
    assert client.get('/contacts/download', headers=LEGACY).status_code == 200


def test_wrong_legacy_token_refused(client, stored, legacy_open):
    assert client.get('/contacts/download', headers={'X-Contacts-Token': 'nope'}).status_code == 401


def test_legacy_token_refused_when_server_token_unset(client, stored, legacy_open, monkeypatch):
    monkeypatch.setattr(bot, 'CONTACTS_DL_TOKEN', '')
    assert client.get('/contacts/download', headers={'X-Contacts-Token': ''}).status_code == 401


# ── 檔案本身 ──
def test_download_404_when_nothing_uploaded(client, legacy_open):
    assert client.get('/contacts/download', headers=LEGACY).status_code == 404


def test_meta_reports_version(client, stored, legacy_open):
    r = client.get('/contacts/meta', headers=LEGACY)
    assert r.get_json() == {'updated': '2026-11-01T10:00:00', 'exists': True}


def test_meta_when_empty(client, legacy_open):
    assert client.get('/contacts/meta', headers=LEGACY).get_json() == {'updated': '', 'exists': False}


def test_meta_needs_the_same_permission(client, stored, legacy_closed):
    assert client.get('/contacts/meta', headers=LEGACY).status_code == 401


# ── 上傳(管理者) ──
def _upload(client, token, raw=XLSX):
    import io
    return client.post('/contacts/upload', headers={'X-Contacts-Admin-Token': token},
                       data={'file': (io.BytesIO(raw), '通訊錄.xlsx')}, content_type='multipart/form-data')


def test_admin_upload_then_staff_download_roundtrip(client, db, legacy_open):
    r = _upload(client, TEST_ENV['CONTACTS_ADMIN_TOKEN'])
    assert r.status_code == 200 and r.get_json() == {'ok': True, 'size': len(XLSX)}
    assert client.get('/contacts/download', headers=LEGACY).data == XLSX


def test_upload_refuses_wrong_or_download_token(client, db):
    assert _upload(client, 'nope').status_code == 403
    assert _upload(client, TEST_ENV['CONTACTS_DL_TOKEN']).status_code == 403    # 下載權杖不能拿來上傳
    assert db.files == {}


def test_upload_refused_when_admin_token_unset(client, db, monkeypatch):
    monkeypatch.setattr(bot, 'CONTACTS_ADMIN_TOKEN', '')
    assert _upload(client, '').status_code == 403


def test_upload_refuses_tiny_file(client, db):
    assert _upload(client, TEST_ENV['CONTACTS_ADMIN_TOKEN'], raw=b'tiny').status_code == 400
    assert db.files == {}
