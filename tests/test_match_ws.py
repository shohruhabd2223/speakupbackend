import asyncio

import pytest
from channels.db import database_sync_to_async
from channels.testing import WebsocketCommunicator
from rest_framework.test import APIClient

from config.asgi import application
from tests.conftest import onboard, sign_in

pytestmark = [pytest.mark.django_db(transaction=True), pytest.mark.asyncio]


@database_sync_to_async
def verified_user(phone, birth_year=1995):
    client = APIClient()
    session = sign_in(client, phone)
    onboard(client, birth_year=birth_year)
    if birth_year < 2000:
        start = client.post('/api/v1/age-verification/start/', {'method': 'oneid'}, format='json')
        client.get(f'/api/v1/age-verification/{start.data["id"]}/')
    return client, session


async def connect(token):
    comm = WebsocketCommunicator(application, f'/ws/match/?token={token}', headers=[(b'origin', b'http://localhost:5180')])
    connected, _ = await comm.connect()
    assert connected
    return comm


async def test_rejects_without_token():
    comm = WebsocketCommunicator(application, '/ws/match/', headers=[(b'origin', b'http://localhost:5180')])
    connected, code = await comm.connect()
    assert not connected or code == 4401


async def test_two_learners_match_chat_and_contact_block():
    _, a = await verified_user('+998901111111')
    _, b = await verified_user('+998902222222')
    ws_a = await connect(a['access'])
    ws_b = await connect(b['access'])
    await ws_a.send_json_to({'type': 'join', 'goal': 'ielts', 'level_range': 1, 'mode': 'voice'})
    assert (await ws_a.receive_json_from())['type'] == 'queued'
    await ws_b.send_json_to({'type': 'join', 'goal': 'ielts', 'level_range': 1, 'mode': 'voice'})
    mb = await ws_b.receive_json_from()
    ma = await ws_a.receive_json_from(timeout=2)
    assert ma['type'] == mb['type'] == 'matched' and ma['session']['id'] == mb['session']['id']
    assert ma['session']['partner']['id'] == b['user']['id']
    await ws_a.send_json_to({'type': 'chat', 'text': 'Hello! Nice to meet you'})
    assert await ws_b.receive_json_from() == {'type': 'partner_line', 'text': 'Hello! Nice to meet you'}
    await ws_a.send_json_to({'type': 'chat', 'text': 'add me on telegram'})
    assert (await ws_a.receive_json_from())['code'] == 'contact_blocked'
    await ws_a.send_json_to({'type': 'leave'})
    assert (await ws_b.receive_json_from())['type'] == 'partner_left'
    await ws_a.disconnect()
    await ws_b.disconnect()


async def test_demo_partner_and_gates():
    _, teen = await verified_user('+998903333333', birth_year=2010)
    ws = await connect(teen['access'])
    await ws.send_json_to({'type': 'join', 'goal': 'ielts', 'level_range': 1})
    assert (await ws.receive_json_from())['code'] == 'teen_no_live'
    await ws.disconnect()

    _, adult = await verified_user('+998904444444')
    ws = await connect(adult['access'])
    await ws.send_json_to({'type': 'join', 'goal': 'ielts', 'level_range': 1})
    assert (await ws.receive_json_from())['type'] == 'queued'
    matched = await ws.receive_json_from(timeout=5)
    assert matched['type'] == 'matched' and matched['session']['partner']['id'].startswith('p-')
    await asyncio.sleep(0)
    await ws.send_json_to({'type': 'leave'})
    await ws.disconnect()


async def test_webrtc_signaling_relay():
    _, a = await verified_user('+998905551111')
    _, b = await verified_user('+998905552222')
    ws_a, ws_b = await connect(a['access']), await connect(b['access'])
    await ws_a.send_json_to({'type': 'join', 'goal': 'ielts', 'level_range': 1})
    await ws_a.receive_json_from()
    await ws_b.send_json_to({'type': 'join', 'goal': 'ielts', 'level_range': 1})
    mb, ma = await ws_b.receive_json_from(), await ws_a.receive_json_from(timeout=2)
    assert mb['session']['rtc']['initiator'] is True and ma['session']['rtc']['initiator'] is False
    assert mb['session']['rtc']['ice_servers'][0]['urls']
    await ws_b.send_json_to({'type': 'rtc_ready'})
    assert await ws_a.receive_json_from() == {'type': 'partner_ready'}
    offer = {'type': 'offer', 'sdp': 'v=0...'}
    await ws_b.send_json_to({'type': 'signal', 'data': offer})
    assert await ws_a.receive_json_from() == {'type': 'signal', 'data': offer}
    await ws_a.disconnect()
    assert (await ws_b.receive_json_from())['type'] == 'partner_left'
    await ws_b.disconnect()


async def test_video_needs_t2_and_partner_consent():
    ca, a = await verified_user('+998906661111')
    cb, b = await verified_user('+998906662222')
    ws_a, ws_b = await connect(a['access']), await connect(b['access'])
    await ws_a.send_json_to({'type': 'join', 'goal': 'ielts', 'level_range': 1})
    await ws_a.receive_json_from()
    await ws_b.send_json_to({'type': 'join', 'goal': 'ielts', 'level_range': 1})
    await ws_b.receive_json_from(); await ws_a.receive_json_from(timeout=2)
    await ws_a.send_json_to({'type': 'video_request'})
    assert await ws_a.receive_json_from() == {'type': 'video_answer', 'accepted': False, 'reason': 'trust_me'}
    await ws_a.send_json_to({'type': 'media_state', 'mic': False, 'camera': False})
    assert await ws_b.receive_json_from() == {'type': 'media_state', 'mic': False, 'camera': False}
    await ws_a.disconnect(); await ws_b.receive_json_from(); await ws_b.disconnect()

    # both T2 (dev switch) → request goes to the partner, the answer reaches both
    for c in (ca, cb):
        r = await database_sync_to_async(c.post)('/api/v1/dev/trust/', {'level': 'T2'}, format='json')
        assert r.data['trust_level'] == 'T2'
    ws_a, ws_b = await connect(a['access']), await connect(b['access'])
    await ws_a.send_json_to({'type': 'join', 'goal': 'ielts', 'level_range': 1})
    await ws_a.receive_json_from()
    await ws_b.send_json_to({'type': 'join', 'goal': 'ielts', 'level_range': 1})
    mb = await ws_b.receive_json_from(); await ws_a.receive_json_from(timeout=2)
    assert mb['session']['partner']['trust_level'] == 'T2'
    await ws_a.send_json_to({'type': 'video_request'})
    assert await ws_b.receive_json_from() == {'type': 'video_request', 'locked': False}
    await ws_b.send_json_to({'type': 'video_response', 'accepted': True})
    assert await ws_b.receive_json_from() == {'type': 'video_answer', 'accepted': True}
    assert await ws_a.receive_json_from() == {'type': 'video_answer', 'accepted': True}
    await ws_a.disconnect(); await ws_b.disconnect()


async def test_video_trust_changed_during_call_counts():
    ca, a = await verified_user('+998906663333')
    cb, b = await verified_user('+998906664444')
    r = await database_sync_to_async(ca.post)('/api/v1/dev/trust/', {'level': 'T2'}, format='json')
    assert r.data['trust_level'] == 'T2'
    ws_a, ws_b = await connect(a['access']), await connect(b['access'])
    await ws_a.send_json_to({'type': 'join', 'goal': 'ielts', 'level_range': 1})
    await ws_a.receive_json_from()
    await ws_b.send_json_to({'type': 'join', 'goal': 'ielts', 'level_range': 1})
    await ws_b.receive_json_from(); await ws_a.receive_json_from(timeout=2)
    # B is only T1: the invite still arrives, marked as locked; a yes without T2 is refused
    await ws_a.send_json_to({'type': 'video_request'})
    assert await ws_b.receive_json_from() == {'type': 'video_request', 'locked': True}
    await ws_b.send_json_to({'type': 'video_response', 'accepted': True})
    assert await ws_b.receive_json_from() == {'type': 'video_answer', 'accepted': False, 'reason': 'trust_me'}
    assert await ws_a.receive_json_from() == {'type': 'video_answer', 'accepted': False, 'reason': 'trust_partner'}
    # B switches to T2 during the call, then says yes → video for both
    r = await database_sync_to_async(cb.post)('/api/v1/dev/trust/', {'level': 'T2'}, format='json')
    assert r.data['trust_level'] == 'T2'
    await ws_a.send_json_to({'type': 'video_request'})
    assert await ws_b.receive_json_from() == {'type': 'video_request', 'locked': False}
    await ws_b.send_json_to({'type': 'video_response', 'accepted': True})
    assert await ws_b.receive_json_from() == {'type': 'video_answer', 'accepted': True}
    assert await ws_a.receive_json_from() == {'type': 'video_answer', 'accepted': True}
    await ws_a.disconnect(); await ws_b.disconnect()


async def test_websocket_origin_rules(settings):
    """Own hosts and the frontend origins in CORS_ALLOWED_ORIGINS may connect; other sites may not."""
    _, a = await verified_user('+998906665555')
    settings.CORS_ALLOWED_ORIGINS = ['https://front.example']
    for origin, ok in [(b'https://front.example', True), (b'http://localhost:5180', True), (b'https://evil.example', False)]:
        comm = WebsocketCommunicator(application, f'/ws/match/?token={a["access"]}', headers=[(b'origin', origin)])
        connected, _ = await comm.connect()
        assert connected is ok, origin
        await comm.disconnect()


def test_turn_servers_are_added_and_cached(settings, monkeypatch):
    """TURN credentials come from the provider's API on the server, are cached, and a failure keeps STUN working."""
    import io
    import json as _json

    from apps.live import turn

    calls = []

    def fake_urlopen(request, timeout=0):
        calls.append(request.full_url)
        if 'broken' in request.full_url:
            raise OSError('down')
        return io.BytesIO(_json.dumps([{'urls': 'turn:relay.example:443?transport=tcp', 'username': 'u', 'credential': 'p'}]).encode())

    monkeypatch.setattr(turn.urllib.request, 'urlopen', fake_urlopen)
    stun = [{'urls': ['stun:stun.l.google.com:19302']}]
    settings.SPEAKUP = {**settings.SPEAKUP, 'RTC_ICE_SERVERS': stun, 'TURN_CREDENTIALS_URL': ''}
    turn.clear_cache()
    assert turn.ice_servers() == stun and not calls

    settings.SPEAKUP = {**settings.SPEAKUP, 'TURN_CREDENTIALS_URL': 'https://relay.example/api?apiKey=k'}
    servers = turn.ice_servers()
    assert servers[0] == stun[0] and servers[1]['urls'].startswith('turn:') and servers[1]['credential'] == 'p'
    turn.ice_servers()
    assert len(calls) == 1  # cached

    turn.clear_cache()
    settings.SPEAKUP = {**settings.SPEAKUP, 'TURN_CREDENTIALS_URL': 'https://broken.example/api'}
    assert turn.ice_servers() == stun
    turn.clear_cache()
