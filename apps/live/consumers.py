"""
/ws/match/ — live speaking partner matching (TZ §9, F-7).

Server rules (the frontend checks them too, but the server decides):
  * only adults with trust T1–T3 and no active restriction join the queue (BR-02, AC-02/03);
  * blocked people are never matched, in either direction (BR-10);
  * more than 10 "next" in 10 minutes → 5 minute pause (SR-02, AC-20);
  * chat messages with contact details are not delivered and open an M2 case (AC-15);
  * video only when both partners are T2+ (BR-03).

Matching state lives in this process (fine for one server; use Redis + a shared queue for several).
When nobody real is waiting and DEMO_PARTNERS is on, a demo partner joins so the flow can be tested alone.
"""
from __future__ import annotations

import asyncio
import random
import time
from dataclasses import dataclass, field

from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncJsonWebsocketConsumer
from django.conf import settings
from django.utils import timezone

from apps.billing.services import live_calls_left
from apps.learning.ai import contains_contact_info, load
from apps.safety.models import ModerationCase
from apps.safety.services import blocked_ids, is_live_restricted

from . import turn
from .models import Call

CFG = settings.SPEAKUP
LEVELS = ['A1', 'A2', 'B1', 'B2', 'C1', 'C2']
TOPIC_COUNT = 6


def flag(country: str) -> str:
    code = (country or 'UZ').upper()
    return ''.join(chr(0x1F1E6 + ord(c) - 65) for c in code[:2]) if len(code) == 2 and code.isalpha() else '🏳️'


@dataclass
class Member:
    channel: str
    user_id: str
    profile: dict
    level_index: int
    level_range: int
    goal: str
    trust: str
    blocked: set[str] = field(default_factory=set)
    joined_at: float = field(default_factory=time.monotonic)


class Matcher:
    def __init__(self):
        self.waiting: dict[str, Member] = {}
        self.skips: dict[str, list[float]] = {}
        self.lock = asyncio.Lock()

    def _compatible(self, a: Member, b: Member) -> bool:
        if a.user_id == b.user_id or b.user_id in a.blocked or a.user_id in b.blocked:
            return False
        return abs(a.level_index - b.level_index) <= max(a.level_range, b.level_range)

    async def join(self, member: Member) -> tuple[Member | None, int]:
        async with self.lock:
            self.waiting.pop(member.channel, None)
            candidates = [m for m in self.waiting.values() if self._compatible(member, m)]
            if candidates:
                # Prefer the same goal, then the longest waiting.
                candidates.sort(key=lambda m: (m.goal != member.goal, m.joined_at))
                partner = candidates[0]
                del self.waiting[partner.channel]
                return partner, 0
            self.waiting[member.channel] = member
            return None, len(self.waiting)

    async def leave(self, channel: str) -> bool:
        async with self.lock:
            return self.waiting.pop(channel, None) is not None

    def skip_allowed(self, user_id: str) -> tuple[bool, int]:
        now = time.time()
        window = CFG['SKIP_WINDOW_SECONDS']
        history = [t for t in self.skips.get(user_id, []) if now - t < window]
        if len(history) >= CFG['SKIP_LIMIT']:
            self.skips[user_id] = history
            return False, int(max(history) + CFG['SKIP_COOLDOWN_SECONDS'] - now)
        history.append(now)
        self.skips[user_id] = history
        return True, 0

    def in_cooldown(self, user_id: str) -> int:
        now = time.time()
        history = [t for t in self.skips.get(user_id, []) if now - t < CFG['SKIP_WINDOW_SECONDS']]
        if len(history) >= CFG['SKIP_LIMIT']:
            left = int(max(history) + CFG['SKIP_COOLDOWN_SECONDS'] - now)
            return max(0, left)
        return 0


matcher = Matcher()


def reasons_for(me: dict, partner: dict) -> list[dict]:
    common = [i for i in partner['interests'] if i in me['interests']] or partner['interests']
    out = [{'key': 'level', 'value': f'{me["level"]} ↔ {partner["level"]}'}, {'key': 'goal', 'value': partner['goal']}, {'key': 'l1', 'value': partner['l1']}]
    if common:
        out.append({'key': 'interests', 'value': ','.join(common[:2])})
    out.append({'key': 'online'})
    return out


class MatchConsumer(AsyncJsonWebsocketConsumer):
    user = None
    member: Member | None = None
    call_id: str | None = None
    partner_channel: str | None = None
    partner_profile: dict | None = None
    demo: dict | None = None
    tasks: list[asyncio.Task]

    # ------------------------------------------------------------------ connection
    async def connect(self):
        self.user = self.scope.get('user')
        self.tasks = []
        if not self.user:
            await self.close(code=4401)
            return
        await self.accept()

    async def disconnect(self, code):
        await self._end('partner_left', notify=True)
        await matcher.leave(self.channel_name)
        self._cancel_tasks()

    async def receive_json(self, content, **kwargs):
        kind = content.get('type') if isinstance(content, dict) else None
        handler = {
            'join': self._join, 'next': self._next, 'leave': self._leave, 'chat': self._chat,
            'video_request': self._video, 'video_response': self._video_response, 'media_state': self._media_state,
            'extend': self._extend, 'rtc_ready': self._rtc_ready, 'signal': self._signal,
        }.get(kind)
        if handler:
            await handler(content)

    # ------------------------------------------------------------------ client messages
    async def _join(self, content):
        problem = await self._gate()
        if problem:
            await self.send_json({'type': 'error', 'code': problem})
            return
        level_range = 2 if content.get('level_range') == 2 else 1
        self.member = await self._member(content.get('goal') or '', level_range)
        await self._queue()

    async def _queue(self):
        if not self.member:
            return
        partner, position = await matcher.join(self.member)
        if partner:
            await self._pair_with_human(partner)
            return
        await self.send_json({'type': 'queued', 'position': position, 'estimate_sec': 12})
        if CFG['DEMO_PARTNERS']:
            self._spawn(self._demo_fallback())

    async def _next(self, _content):
        allowed, wait = matcher.skip_allowed(self.user.id)
        await self._end('next', notify=True)
        if not allowed:
            await self.send_json({'type': 'error', 'code': 'skip_cooldown', 'retry_after': wait})
            return
        await self._queue()

    async def _leave(self, _content):
        await self._end('normal', notify=True)
        await matcher.leave(self.channel_name)
        self._cancel_tasks()

    async def _chat(self, content):
        text = str(content.get('text') or '').strip()[:500]
        if not text or not self.call_id:
            return
        if contains_contact_info(text):
            await self._contact_case(text)
            await self.send_json({'type': 'error', 'code': 'contact_blocked'})
            return
        if self.partner_channel:
            await self.channel_layer.send(self.partner_channel, {'type': 'match.relay', 'payload': {'type': 'partner_line', 'text': text}})
        elif self.demo:
            self._spawn(self._demo_say(delay=random.uniform(2.0, 4.0)))

    async def _rtc_ready(self, _content):
        """The learner joined the call with a microphone; the initiator sends the WebRTC offer once both are ready."""
        if self.partner_channel and self.call_id:
            await self.channel_layer.send(self.partner_channel, {'type': 'match.relay', 'payload': {'type': 'partner_ready'}})

    async def _signal(self, content):
        """Relays SDP offers/answers and ICE candidates between the two browsers (audio goes peer-to-peer)."""
        data = content.get('data')
        if not (self.partner_channel and self.call_id and isinstance(data, dict)):
            return
        if len(str(data)) > 20000:
            return
        await self.channel_layer.send(self.partner_channel, {'type': 'match.relay', 'payload': {'type': 'signal', 'data': data}})

    async def _video(self, _content):
        """Video needs both learners at T2+ (BR-03) and the partner's yes; then both cameras go on.

        Trust is read fresh from the database, so a level changed during the call counts at once.
        A demo partner has no camera: the learner may still turn on their own camera (seen only by them).
        """
        if not self.call_id:
            return
        if self.demo:
            await self.send_json({'type': 'video_answer', 'accepted': True, 'reason': 'demo'})
            return
        if not await self._trusted(self.user.id):
            await self.send_json({'type': 'video_answer', 'accepted': False, 'reason': 'trust_me'})
            return
        if not self.partner_channel:
            return
        partner_ok = await self._trusted((self.partner_profile or {}).get('id'))
        # The partner sees the invite either way; without T2 they are told what is missing.
        await self.channel_layer.send(self.partner_channel, {'type': 'match.relay', 'payload': {'type': 'video_request', 'locked': not partner_ok}})

    async def _video_response(self, content):
        if not (self.call_id and self.partner_channel):
            return
        wants = bool(content.get('accepted'))
        trusted = await self._trusted(self.user.id)
        payload = {'type': 'video_answer', 'accepted': wants and trusted}
        if wants and not trusted:
            payload['reason'] = 'trust_partner'
        await self.channel_layer.send(self.partner_channel, {'type': 'match.relay', 'payload': payload})
        if wants and not trusted:
            payload = {**payload, 'reason': 'trust_me'}
        await self.send_json(payload)

    @database_sync_to_async
    def _trusted(self, user_id) -> bool:
        from django.contrib.auth import get_user_model

        return bool(user_id) and get_user_model().objects.filter(id=user_id, trust_level__in=('T2', 'T3')).exists()

    async def _media_state(self, content):
        """Mute / camera state shown on the partner's screen."""
        if self.partner_channel and self.call_id:
            state = {'type': 'media_state', 'mic': bool(content.get('mic')), 'camera': bool(content.get('camera'))}
            await self.channel_layer.send(self.partner_channel, {'type': 'match.relay', 'payload': state})

    async def _extend(self, _content):
        if not self.call_id:
            return
        await asyncio.sleep(1.0)
        await self.send_json({'type': 'extend_answer', 'accepted': True})
        if self.partner_channel:
            await self.channel_layer.send(self.partner_channel, {'type': 'match.relay', 'payload': {'type': 'extend_answer', 'accepted': True}})

    # ------------------------------------------------------------------ pairing
    async def _pair_with_human(self, partner: Member):
        call_id = await self._create_call(partner_user_id=partner.user_id)
        topic = random.randrange(TOPIC_COUNT)
        await self.channel_layer.send(partner.channel, {
            'type': 'match.paired', 'call_id': call_id, 'partner_channel': self.channel_name,
            'partner_profile': self.member.profile, 'topic': topic, 'initiator': False,
        })
        await self.match_paired({'call_id': call_id, 'partner_channel': partner.channel, 'partner_profile': partner.profile, 'topic': topic, 'initiator': True})

    async def match_paired(self, event):
        self._cancel_tasks()
        self.call_id = event['call_id']
        self.partner_channel = event['partner_channel']
        self.partner_profile = event['partner_profile']
        self.demo = None
        servers = await asyncio.to_thread(turn.ice_servers)  # STUN + TURN relays (fetched off the event loop)
        await self.send_json({'type': 'matched', 'session': self._session(event['partner_profile'], event['topic'], rtc={'initiator': event['initiator'], 'ice_servers': servers})})

    async def match_relay(self, event):
        await self.send_json(event['payload'])

    async def match_partner_left(self, event):
        if self.call_id == event.get('call_id'):
            self.call_id = None
            self.partner_channel = None
            self.partner_profile = None
            await self.send_json({'type': 'partner_left'})

    async def _demo_fallback(self):
        await asyncio.sleep(CFG['DEMO_PARTNER_WAIT_SECONDS'] + random.uniform(0, 1.5))
        if not await matcher.leave(self.channel_name):
            return  # paired with a real learner meanwhile, or left
        blocked = self.member.blocked if self.member else set()
        pool = [p for p in load('partners')['partners'] if p['id'] not in blocked]
        if not pool:
            await self.send_json({'type': 'error', 'code': 'no_partners'})
            return
        partner = random.choice(pool)
        profile = {k: partner[k] for k in ('id', 'name', 'country', 'flag', 'level', 'goal', 'interests', 'l1')}
        profile['trust_level'] = partner['trustLevel']
        self.demo = {'profile': profile, 'line': 0}
        self.partner_profile = profile
        self.partner_channel = None
        self.call_id = await self._create_call(demo_partner=partner['id'])
        await self.send_json({'type': 'matched', 'session': self._session(profile, random.randrange(TOPIC_COUNT))})
        self._spawn(self._demo_loop())

    async def _demo_loop(self):
        await asyncio.sleep(3.5)
        while self.demo and self.call_id:
            await self._demo_say()
            await asyncio.sleep(14 + random.uniform(0, 6))

    async def _demo_say(self, delay: float = 0):
        if delay:
            await asyncio.sleep(delay)
        if not self.demo or not self.call_id:
            return
        lines = load('partners')['lines']
        await self.send_json({'type': 'partner_line', 'text': lines[self.demo['line'] % len(lines)]})
        self.demo['line'] += 1

    def _session(self, partner: dict, topic: int, rtc: dict | None = None) -> dict:
        me = self.member.profile if self.member else {'level': 'B1', 'interests': []}
        session = {
            'id': self.call_id, 'partner': partner, 'reasons': reasons_for(me, partner), 'topic': topic,
            'status': 'matched', 'mode': 'voice', 'extended': False, 'demo': rtc is None,
        }
        if rtc:
            session['rtc'] = rtc
        return session

    async def _end(self, reason: str, notify: bool):
        self._cancel_tasks()
        call_id, partner_channel = self.call_id, self.partner_channel
        self.call_id = self.partner_channel = self.partner_profile = self.demo = None
        if not call_id:
            return
        if notify and partner_channel:
            await self.channel_layer.send(partner_channel, {'type': 'match.partner.left', 'call_id': call_id})
        await self._close_call(call_id, reason)

    def _spawn(self, coro):
        self.tasks = [t for t in self.tasks if not t.done()]
        self.tasks.append(asyncio.ensure_future(coro))

    def _cancel_tasks(self):
        current = asyncio.current_task()
        for task in self.tasks:
            if task is not current and not task.done():
                task.cancel()
        self.tasks = [t for t in self.tasks if t is current]

    # ------------------------------------------------------------------ database
    @database_sync_to_async
    def _gate(self) -> str | None:
        user = self.user
        user.refresh_from_db()
        if user.age_band != 'adult':
            return 'teen_no_live'
        if is_live_restricted(user):
            return 'restricted'
        if user.trust_level not in ('T1', 'T2', 'T3'):
            return 'verify_required'
        if matcher.in_cooldown(user.id):
            return 'skip_cooldown'
        if live_calls_left(user) == 0:
            return 'live_limit_reached'
        return None

    @database_sync_to_async
    def _member(self, goal: str, level_range: int) -> Member:
        user = self.user
        level = user.cefr or 'B1'
        profile = {
            'id': user.id, 'name': user.name or 'Learner', 'country': user.country or 'UZ', 'flag': flag(user.country or 'UZ'),
            'level': level, 'goal': goal or (user.goals[0] if user.goals else 'conversation'), 'interests': list(user.interests or []),
            'l1': user.l1 or 'uz', 'trust_level': user.trust_level,
        }
        return Member(
            channel=self.channel_name, user_id=user.id, profile=profile, level_index=LEVELS.index(level), level_range=level_range,
            goal=profile['goal'], trust=user.trust_level, blocked=blocked_ids(user),
        )

    @database_sync_to_async
    def _create_call(self, partner_user_id: str | None = None, demo_partner: str = '') -> str:
        return Call.objects.create(user_a=self.user, user_b_id=partner_user_id, demo_partner=demo_partner).id

    @database_sync_to_async
    def _close_call(self, call_id: str, reason: str):
        Call.objects.filter(id=call_id, ended_at__isnull=True).update(ended_at=timezone.now(), end_reason=reason)

    @database_sync_to_async
    def _contact_case(self, text: str):
        ModerationCase.open_case(
            category='contact', reported_id=self.user.id, reported_name=self.user.name or self.user.id, created_at=timezone.now(),
            call_id=self.call_id or '', source='ai', ai_signal='chat.contact_info · message blocked',
        )
