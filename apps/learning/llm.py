"""
Real language-model provider (Anthropic Messages API) for the AI tutor and writing review.

Turned on by ANTHROPIC_API_KEY in backend/.env. Safety filters (policy, contact details, essay requests)
always run on the server first; if the model call fails, the rule-based provider answers instead.
"""
from __future__ import annotations

import json
import logging
import re
import time
import urllib.error
import urllib.request

from django.conf import settings

from .ai import HeuristicProvider, _ms, contains_contact_info, estimate_range, looks_like_essay_request, msg, policy_check

log = logging.getLogger(__name__)
API_URL = 'https://api.anthropic.com/v1/messages'
LANG_NAME = {'uz': 'Uzbek (Latin script)', 'ru': 'Russian', 'en': 'English'}


class ModelError(Exception):
    pass


def call_model(system: str, messages: list[dict], max_tokens: int = 400) -> str:
    cfg = settings.SPEAKUP
    body = json.dumps({'model': cfg['AI_MODEL'], 'max_tokens': max_tokens, 'system': system, 'messages': messages}).encode()
    request = urllib.request.Request(API_URL, data=body, method='POST', headers={
        'content-type': 'application/json', 'x-api-key': cfg['ANTHROPIC_API_KEY'], 'anthropic-version': '2023-06-01',
    })
    try:
        with urllib.request.urlopen(request, timeout=cfg['AI_TIMEOUT_SECONDS']) as response:
            data = json.loads(response.read().decode())
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        raise ModelError(str(exc)) from exc
    text = ''.join(part.get('text', '') for part in data.get('content', []) if part.get('type') == 'text').strip()
    if not text:
        raise ModelError('empty response')
    return text


def _json_block(text: str) -> dict:
    match = re.search(r'\{.*\}', text, re.S)
    if not match:
        raise ModelError('no JSON in response')
    try:
        return json.loads(match.group(0))
    except json.JSONDecodeError as exc:
        raise ModelError('bad JSON') from exc


class AnthropicProvider(HeuristicProvider):
    source = 'model'

    @property
    def model_version(self) -> str:  # type: ignore[override]
        return settings.SPEAKUP['AI_MODEL']

    def tutor_reply(self, *, scenario: dict, history: list[dict], text: str, lang: str, teen: bool) -> dict:
        started = time.perf_counter()
        if policy_check(text) or contains_contact_info(text):
            return HeuristicProvider().tutor_reply(scenario=scenario, history=history, text=text, lang=lang, teen=teen)
        system = (
            f'You are SpeakUp AI, an English speaking tutor. Scenario: {scenario["title"]["en"]}. Your role: {scenario["role"]["en"]}. '
            'Reply in simple, natural English (max 3 short sentences) and end with one question that keeps the learner talking. '
            'If the learner made a clear grammar mistake, add one short tip in the form: Small tip: say “X” instead of “Y”. '
            'You are an AI, never claim to be human, never flirt, never ask for or share contact details or personal data, '
            'and never write essays for the learner.' + (' The learner is a teenager: keep topics age-appropriate.' if teen else '')
        )
        turns = []
        for item in history[-10:]:
            role = 'assistant' if item.get('role') == 'ai' else 'user'
            content = str(item.get('text') or '')[:1000]
            if content and (not turns or turns[-1]['role'] != role):
                turns.append({'role': role, 'content': content})
        if turns and turns[0]['role'] == 'assistant':
            turns.insert(0, {'role': 'user', 'content': '(start)'})
        if not turns or turns[-1]['role'] != 'user' or turns[-1]['content'] != text:
            if turns and turns[-1]['role'] == 'user':
                turns[-1] = {'role': 'user', 'content': text}
            else:
                turns.append({'role': 'user', 'content': text})
        reply = call_model(system, turns, max_tokens=220)
        if contains_contact_info(reply):
            raise ModelError('contact details in model output')
        from .ai import find_corrections

        return {'text': reply, 'corrections': find_corrections(text), 'latency_ms': _ms(started), 'source': 'model'}

    def review(self, *, skill: str, scale: str, tasks: list[dict], lang: str, audio_parts: int = 0, transcripts: list[dict] | None = None) -> dict:
        texts = [(t.get('text') or '').strip() for t in tasks]
        if skill != 'writing' or any(x and looks_like_essay_request(x) for x in texts) or not any(texts):
            return HeuristicProvider().review(skill=skill, scale=scale, tasks=tasks, lang=lang, audio_parts=audio_parts, transcripts=transcripts)
        system = (
            'You are an experienced IELTS/CEFR writing examiner. Assess the learner text against the task. '
            f'Write notes, feedback and next_step in {LANG_NAME.get(lang, "English")}. Return ONLY JSON: '
            '{"criteria":[{"criterion":"task|coherence|lexical|grammar","low":n,"high":n,"note":"..."}],'
            '"overall_low":n,"overall_high":n,"confidence":"low|medium|high","feedback":"...","next_step":"..."} '
            'Bands 1-9 in steps of 0.5; high = low + 0.5 or low + 1. Be honest; never rewrite the whole text.'
        )
        prompt = '\n\n'.join(
            f'Task {i + 1} ({t.get("part") or "task"}, minimum {t.get("min_words") or "—"} words): {t.get("prompt") or ""}\n\nAnswer:\n{t.get("text") or ""}'
            for i, t in enumerate(tasks)
        )
        data = _json_block(call_model(system, [{'role': 'user', 'content': prompt[:20000]}], max_tokens=900))
        criteria = []
        for c in data.get('criteria', [])[:4]:
            low, high = float(c['low']), float(c['high'])
            criteria.append({'criterion': str(c['criterion']), 'low': max(1, min(9, low)), 'high': max(1, min(9, high)), 'note': str(c.get('note', ''))[:400]})
        if len(criteria) != 4:
            raise ModelError('criteria missing')
        mid = (float(data['overall_low']) + float(data['overall_high'])) / 2
        confidence = data.get('confidence') if data.get('confidence') in ('low', 'medium', 'high') else 'low'
        return {
            'source': self.source,
            'estimate': estimate_range(mid, scale, self.model_version, confidence),
            'criteria': criteria,
            'feedback': str(data.get('feedback', ''))[:1500] or msg(lang, 'writingNext'),
            'next_step': str(data.get('next_step', ''))[:600] or msg(lang, 'writingNext'),
        }


class SafeProvider:
    """Uses the model when configured and falls back to rules on any model error."""

    def __init__(self, primary: AnthropicProvider, fallback: HeuristicProvider):
        self.primary, self.fallback = primary, fallback

    def __getattr__(self, name):
        primary_fn, fallback_fn = getattr(self.primary, name), getattr(self.fallback, name)
        if not callable(primary_fn):
            return primary_fn

        def run(**kwargs):
            try:
                return primary_fn(**kwargs)
            except (ModelError, KeyError, ValueError, TypeError) as exc:
                log.warning('AI model failed (%s), using rule-based answer', exc)
                return fallback_fn(**kwargs)

        return run
