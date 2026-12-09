# -- coding: utf-8 --
"""2026-12-09 權杖分離架構的專屬測試：

- `FEEDBACK_TOKEN`：桌面版 /feedback、/cadastral_fail 專用（包在公開 exe，不能跨伺服器）
- `FYY_SUMMARY_TOKEN`：fyy → landmap，走 `X-Fyy-Token` 標頭
- `FYY_CALLBACK_TOKEN`：landmap → fyy，走 `X-Fyy-Callback-Token` 標頭（fail-closed）

這裡集中測三件事：
① _intel_call 有沒有正確帶上標頭（過渡期 fallback 也要測）
② 綁定收到 LOCKED 回應要把 msg 直接回給使用者
③ /register_me 整支拿掉，路由 404
④ /cron/bot_health 列出兩個新 token 的 bool 狀態（不洩漏值）
"""
import json

import pytest

from conftest import FEEDBACK_TOKEN, FYY_CALLBACK_TOKEN, FYY_SUMMARY_TOKEN, FakeResponse, load_contract

INTEL_URL = 'https://map.windsky-sky.com/api/intel/line'
INTEL = load_contract('landmap_intel_line.json')


# ───────────────────── _intel_call 標頭 + body token ─────────────────────

def test_intel_call_sends_fyy_token_header(say, net):
    """_intel_call 必須帶 X-Fyy-Token 標頭，值＝FYY_SUMMARY_TOKEN。"""
    net.add(INTEL_URL, FakeResponse(200, INTEL['responses']['ok_bind']))
    say('綁定 123456')
    call = net.calls_to(INTEL_URL)[0]
    assert call['headers'].get('X-Fyy-Token') == FYY_SUMMARY_TOKEN


def test_intel_call_still_sends_body_token_during_transition(say, net):
    """過渡期 body 裡的 token 要繼續帶著（landmap 關掉舊權杖前還會驗）。"""
    net.add(INTEL_URL, FakeResponse(200, INTEL['responses']['ok_bind']))
    say('綁定 123456')
    call = net.calls_to(INTEL_URL)[0]
    assert call['json'].get('token') == FEEDBACK_TOKEN


def test_intel_call_header_falls_back_to_feedback_token_when_summary_unset(say, net, monkeypatch):
    """Render 還沒設 FYY_SUMMARY_TOKEN 的過渡期：標頭先用 FEEDBACK_TOKEN，不能發空字串過去。"""
    import app as bot
    monkeypatch.setattr(bot, 'FYY_SUMMARY_TOKEN', '')
    net.add(INTEL_URL, FakeResponse(200, INTEL['responses']['ok_bind']))
    say('綁定 123456')
    call = net.calls_to(INTEL_URL)[0]
    assert call['headers'].get('X-Fyy-Token') == FEEDBACK_TOKEN
    assert call['headers'].get('X-Fyy-Token') != ''


# ───────────────────── 綁定 LOCKED：landmap 鎖定時，msg 要直接回給使用者 ─────────────────────

def test_bind_locked_shows_landmap_msg_directly(say, line, net):
    """landmap 綁定碼猜錯太多次會回 LOCKED+msg，fyy 收到就把 msg 直接回給使用者。
    文字由 landmap 決定（例如含冷卻時間），fyy 不要再包一層「綁定失敗：」的前綴。"""
    locked = INTEL['responses']['locked']
    net.add(INTEL_URL, FakeResponse(200, locked))
    say('綁定 999999')
    assert line.reply_texts == [locked['msg']]
    assert not line.reply_texts[0].startswith('綁定失敗：')


def test_bind_locked_falls_back_to_default_msg_if_landmap_omits_msg(say, line, net):
    """萬一 landmap 回 LOCKED 但沒附 msg，也要有個保底文字，不能出空白。"""
    net.add(INTEL_URL, FakeResponse(200, {'status': 'LOCKED'}))
    say('綁定 999999')
    assert line.reply_texts[0]
    assert '請稍後' in line.reply_texts[0] or '鎖定' in line.reply_texts[0]


def test_bind_locked_falls_back_to_push_when_reply_expired(say, line, net):
    """LOCKED 訊息也要在 reply_token 過期時改走 push（讓使用者一定看得到為什麼被擋）。"""
    locked = INTEL['responses']['locked']
    net.add(INTEL_URL, FakeResponse(200, locked))
    line.reply_error = Exception('Invalid reply token')
    say('綁定 999999', uid='Ulocked')
    assert line.reply_texts == []
    assert line.push_texts == [locked['msg']]


# ───────────────────── /register_me 已拿掉 ─────────────────────

def test_register_me_route_is_gone(client):
    """/register_me 已拿掉：以前 GET 把權杖放網址上會留在瀏覽器紀錄和 Render log。"""
    r = client.get('/register_me/Uabc123')
    assert r.status_code == 404
    # 連帶權杖 query 也不能生出端點
    r2 = client.get('/register_me/Uabc123?token=' + FEEDBACK_TOKEN)
    assert r2.status_code == 404


# ───────────────────── /report_push 行為細節 ─────────────────────

def test_report_push_only_accepts_header_not_body_token(client, db):
    """/report_push 不再接受 body 裡的 token 欄位（就算值對，沒有標頭就拒）。"""
    r = client.post('/report_push', json={'text': '測試', 'token': FEEDBACK_TOKEN})
    assert r.status_code == 403
    assert db.files == {}


def test_report_push_does_not_accept_old_feedback_token_header(client, db):
    """/report_push 不再接受 X-Feedback-Token 標頭（防止舊 landmap 誤連）。"""
    r = client.post('/report_push', json={'text': '測試'},
                    headers={'X-Feedback-Token': FEEDBACK_TOKEN})
    assert r.status_code == 403
    assert db.files == {}


def test_report_push_timing_safe_comparison(client, db):
    """token 比對用 hmac.compare_digest（擋時序攻擊）；完全錯 vs. 部分對都要 403。"""
    for bad in ('', 'x', FYY_CALLBACK_TOKEN[:-1], FYY_CALLBACK_TOKEN + 'x', 'a' * 999):
        r = client.post('/report_push', json={'text': '測試'},
                        headers={'X-Fyy-Callback-Token': bad})
        assert r.status_code == 403, f'bad={bad!r} should be 403'
    # 正確值才通過
    r = client.post('/report_push', json={'text': '測試'},
                    headers={'X-Fyy-Callback-Token': FYY_CALLBACK_TOKEN})
    assert r.status_code == 200


# ───────────────────── /cron/bot_health 列出 token 狀態 ─────────────────────

def test_bot_health_lists_new_tokens_as_bool_only(client):
    """/cron/bot_health 要列 FYY_SUMMARY_TOKEN、FYY_CALLBACK_TOKEN 兩個 bool（只回 true/false，不回實值）。"""
    r = client.get('/cron/bot_health')
    assert r.status_code == 200
    data = json.loads(r.get_data(as_text=True))
    env_set = data.get('env_set', {})
    assert 'FYY_SUMMARY_TOKEN' in env_set
    assert 'FYY_CALLBACK_TOKEN' in env_set
    assert env_set['FYY_SUMMARY_TOKEN'] is True
    assert env_set['FYY_CALLBACK_TOKEN'] is True
    # 全文絕不能出現權杖實值
    body = r.get_data(as_text=True)
    assert FYY_SUMMARY_TOKEN not in body
    assert FYY_CALLBACK_TOKEN not in body
    assert FEEDBACK_TOKEN not in body


def test_bot_health_reflects_unset_tokens(client, monkeypatch):
    """env 清掉時要顯示 false（才看得出 Render env 有沒有被意外清掉）。"""
    import app as bot
    monkeypatch.setattr(bot, 'FYY_SUMMARY_TOKEN', '')
    monkeypatch.setattr(bot, 'FYY_CALLBACK_TOKEN', '')
    r = client.get('/cron/bot_health')
    data = json.loads(r.get_data(as_text=True))
    assert data['env_set']['FYY_SUMMARY_TOKEN'] is False
    assert data['env_set']['FYY_CALLBACK_TOKEN'] is False
