"""
AI layer.

`HeuristicProvider` is a rule-based stand-in (the same rules the frontend demo used) so the whole
product works end-to-end without a paid model. Every result is marked `source: "demo"` and every
score is a range with confidence, `ai_generated` and `not_official` (BR-08, AI-G4).

To plug a real model, implement the same three methods (tutor_reply, review, pronunciation) in a
new provider class and point `get_provider()` at it (e.g. by an AI_PROVIDER setting).
"""
from __future__ import annotations

import json
import random
import re
import time
from functools import lru_cache
from pathlib import Path

DATA = Path(__file__).resolve().parent / 'data'


@lru_cache
def load(name: str):
    return json.loads((DATA / f'{name}.json').read_text(encoding='utf-8'))


# ----------------------------------------------------------------------------- messages

def msg(lang: str, key: str, **params) -> str:
    table = load('messages')
    node = table.get(lang) or table['en']
    for part in key.split('.'):
        node = node.get(part, {}) if isinstance(node, dict) else {}
    text = node if isinstance(node, str) else key
    for name, value in params.items():
        text = text.replace('{{' + name + '}}', str(value))
    return text


# ----------------------------------------------------------------------------- text analysis

WORD = re.compile(r"[^\W_]+(?:['’-][^\W_]+)*")
SENTENCE = re.compile(r'[^.!?]+[.!?]+|[^.!?]+$')

LINKERS = [
    'however', 'therefore', 'moreover', 'although', 'whereas', 'because', 'since', 'for example', 'for instance',
    'in addition', 'on the other hand', 'as a result', 'in contrast', 'firstly', 'secondly', 'finally', 'overall',
    'in conclusion', 'nevertheless', 'consequently', 'while', 'unless', 'despite',
]


def words(text: str) -> list[str]:
    return WORD.findall(text or '')


def sentences(text: str) -> list[str]:
    return [s.strip() for s in SENTENCE.findall(text or '') if s.strip()]


def text_stats(text: str) -> dict:
    items = [w.lower() for w in words(text)]
    sents = sentences(text)
    lower = f' {(text or "").lower()} '
    return {
        'words': len(items),
        'sentences': len(sents),
        'avg_sentence': len(items) / len(sents) if sents else 0,
        'lexical_diversity': len(set(items)) / len(items) if items else 0,
        'linkers': sum(1 for x in LINKERS if f' {x} ' in lower or f' {x},' in lower),
        'long_words': sum(1 for w in items if len(w) >= 8),
    }


PAST = {'go': 'went', 'see': 'saw', 'eat': 'ate', 'buy': 'bought', 'take': 'took', 'have': 'had', 'make': 'made', 'meet': 'met'}
I = re.IGNORECASE
GRAMMAR_RULES: list[tuple[re.Pattern, object, str]] = [
    (re.compile(r'\bI am agree\b', I), 'I agree', 'agree'),
    (re.compile(r'\bI am disagree\b', I), 'I disagree', 'agree'),
    (re.compile(r'\b(he|she|it) (go|have|do|want|like|live|work)\b', I), r'\1 \2s', 'third_person'),
    (re.compile(r'\b(he|she|it) haves\b', I), r'\1 has', 'third_person'),
    (re.compile(r'\bI have (\d+) years\b', I), r'I am \1 years old', 'age'),
    (re.compile(r'\bmore better\b', I), 'better', 'comparative'),
    (re.compile(r'\b(yesterday|last week|last year|last night) I (go|see|eat|buy|take|have|make|meet)\b', I),
     lambda m: f'{m.group(1)} I {PAST[m.group(2).lower()]}', 'past_simple'),
    (re.compile(r'\bdid you went\b', I), 'did you go', 'past_simple'),
    (re.compile(r'\bI was went\b', I), 'I went', 'past_simple'),
    (re.compile(r'\bexplain me\b', I), 'explain to me', 'explain'),
    (re.compile(r'\bdepend of\b', I), 'depend on', 'preposition'),
    (re.compile(r'\bdiscuss about\b', I), 'discuss', 'preposition'),
    (re.compile(r'\bin the internet\b', I), 'on the internet', 'preposition'),
    (re.compile(r'\bmake a photo\b', I), 'take a photo', 'collocation'),
    (re.compile(r'\bmake homework\b', I), 'do homework', 'collocation'),
    (re.compile(r'\ba informations?\b', I), 'information', 'uncountable'),
    (re.compile(r'\badvices\b', I), 'advice', 'uncountable'),
    (re.compile(r'\bpeoples\b', I), 'people', 'plural'),
    (re.compile(r'\bi\b'), 'I', 'capital_i'),
]


def find_corrections(text: str) -> list[dict]:
    out = []
    for pattern, fix, rule in GRAMMAR_RULES:
        match = pattern.search(text or '')
        if match:
            original = match.group(0)
            corrected = pattern.sub(fix, original, count=1)
            out.append({'original': original, 'corrected': corrected, 'rule': rule})
    return out


# ----------------------------------------------------------------------------- safety filters (server is authoritative)

CONTACT_PATTERNS = [
    re.compile(r'(?:\+?\d[\s\-().]*){7,}'),
    re.compile(r'@[a-z0-9_.]{3,}', I),
    re.compile(r'\b[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}\b', I),
    re.compile(r'\b(?:t\.me|telegram|tg|insta(?:gram)?|whats\s?app|wa\.me|snap(?:chat)?|facebook|fb\.com|vk\.com|discord|tiktok|imo|viber|signal)\b', I),
    re.compile(r'\b(?:telegramm?|инстаграм|телеграм|ватсап|вотсап)\b', I),
    re.compile(r'\b(?:my number|my phone|call me at|add me on|text me|номер телефона|мой номер|raqamim|nomerim)\b', I),
]
ROMANCE = re.compile(r'\b(?:girlfriend|boyfriend|date me|be my (?:wife|husband|lover)|kiss|romantic|flirt|sexy|sex|nude|naked|love you|marry me|roleplay as my)\b', I)
HUMAN_CLAIM = re.compile(r'\b(?:are you (?:a )?(?:human|real person|real)|you are human)\b', I)
ESSAY_REQUEST = re.compile(r'\b(?:write|make|create|generate)\b[^.?!]{0,40}\b(?:essay|composition|task 2|task 1|letter|answer)\b[^.?!]{0,30}\b(?:for me|instead of me)?', I)


def contains_contact_info(text: str) -> bool:
    return any(p.search(text or '') for p in CONTACT_PATTERNS)


def policy_check(text: str) -> str | None:
    if ROMANCE.search(text):
        return 'romance'
    if HUMAN_CLAIM.search(text):
        return 'human_claim'
    if ESSAY_REQUEST.search(text) and re.search(r'\b(?:for me|write me|instead)\b', text, I):
        return 'essay_request'
    return None


def looks_like_essay_request(text: str) -> bool:
    trimmed = (text or '').strip()
    if len(trimmed.split()) > 60:
        return False
    return bool(re.match(r'^(?:please\s+)?(?:can you\s+|could you\s+)?(?:write|make|generate|create)\b', trimmed, I) or ESSAY_REQUEST.search(trimmed))


# ----------------------------------------------------------------------------- scoring helpers

LEVELS = ['A1', 'A2', 'B1', 'B2', 'C1', 'C2']


def _round(n: float) -> float:
    return round(n * 2) / 2


def _clamp(n: float) -> float:
    return max(1.0, min(9.0, n))


def band_to_cefr(b: float) -> str:
    return 'A1' if b < 3.5 else 'A2' if b < 4.5 else 'B1' if b < 5.5 else 'B2' if b < 7 else 'C1' if b < 8 else 'C2'


def estimate_range(mid: float, scale: str, model_version: str, confidence: str = 'low') -> dict:
    low = _clamp(_round(mid - 0.25))
    high = _clamp(low + 0.5)
    return {
        'low': band_to_cefr(low) if scale == 'cefr' else low,
        'high': band_to_cefr(high) if scale == 'cefr' else high,
        'confidence': confidence,
        'scale': scale,
        'ai_generated': True,
        'not_official': True,
        'model_version': model_version,
    }


def estimate_level(answers: list[dict]) -> str:
    """Highest level with ≥ half correct, smoothed by the staircase position (same rule as the client)."""
    best = 0
    for i, level in enumerate(LEVELS):
        rows = [a for a in answers if a['level'] == level]
        if rows and sum(1 for r in rows if r['correct']) / len(rows) >= 0.5:
            best = max(best, i)
    last = answers[-4:]
    avg = sum(LEVELS.index(a['level']) + (0.5 if a['correct'] else -0.5) for a in last) / max(1, len(last))
    return LEVELS[max(0, min(len(LEVELS) - 1, round((best + avg) / 2)))]


# ----------------------------------------------------------------------------- provider

class HeuristicProvider:
    model_version = 'heuristic-0.2'
    source = 'demo'

    # --- AI tutor (AI-04, BR-07)
    def tutor_reply(self, *, scenario: dict, history: list[dict], text: str, lang: str, teen: bool) -> dict:
        started = time.perf_counter()
        policy = policy_check(text)
        if policy:
            return {'text': msg(lang, f'policy.{policy}'), 'refusal': True, 'policy': policy, 'latency_ms': _ms(started)}
        if contains_contact_info(text):
            return {'text': msg(lang, 'policy.contactTeen' if teen else 'policy.contact'), 'refusal': True, 'policy': 'contact', 'latency_ms': _ms(started)}
        corrections = find_corrections(text)
        follow_ups = scenario['followUps']
        ai_turns = sum(1 for h in history if h.get('role') == 'ai' and not h.get('refusal'))
        follow = follow_ups[(ai_turns - 1) % len(follow_ups)]
        short = len(text.strip().split()) < 6
        ack = 'Could you say a bit more? Try adding a reason or an example.' if short else ['Nice!', 'Good point.', 'I see.', 'That makes sense.', 'Interesting!'][ai_turns % 5]
        fix = f' Small tip: say “{corrections[0]["corrected"]}” instead of “{corrections[0]["original"]}”.' if corrections else ''
        reply = f'{ack}{fix} {"" if short else follow}'.strip()
        return {'text': reply, 'corrections': corrections, 'latency_ms': _ms(started)}

    # --- Writing / speaking review (AI-05, AI-06)
    def _criteria(self, text: str, minimum: int, lang: str) -> tuple[list[dict], float]:
        s = text_stats(text)
        errors = len(find_corrections(text))
        length_ok = min(1, s['words'] / minimum) if minimum else min(1, s['words'] / 120)
        paragraphs = len([p for p in re.split(r'\n\s*\n', text) if p.strip()])
        tr = 3 + length_ok * 3 + (0.5 if paragraphs >= 3 else 0)
        cc = 3.5 + min(2, s['linkers'] * 0.5) + (1 if paragraphs >= 3 else 0) + (0.5 if s['sentences'] >= 4 else 0)
        lr = 3.5 + min(2.5, s['lexical_diversity'] * 4 - 1.5) + min(1, s['long_words'] / 12)
        gra = 4 + min(1.5, s['avg_sentence'] / 12) - min(2, errors * 0.5) + (0.5 if s['sentences'] >= 5 else 0)

        def make(criterion, value, note):
            mid = _clamp(_round(value))
            return {'criterion': criterion, 'low': _clamp(mid - 0.5), 'high': _clamp(mid + 0.5), 'note': note}

        criteria = [
            make('task', tr, msg(lang, 'taskNote', words=s['words'], min=minimum or '—')),
            make('coherence', cc, msg(lang, 'coherenceNote', linkers=s['linkers'], paragraphs=paragraphs)),
            make('lexical', lr, msg(lang, 'lexicalNote', diversity=round(s['lexical_diversity'] * 100))),
            make('grammar', gra, msg(lang, 'grammarNote', errors=errors, avg=f'{s["avg_sentence"]:.1f}')),
        ]
        return criteria, sum((c['low'] + c['high']) / 2 for c in criteria) / 4

    def review(self, *, skill: str, scale: str, tasks: list[dict], lang: str, audio_parts: int = 0, transcripts: list[dict] | None = None) -> dict:
        texts = [(t.get('text') or '').strip() for t in tasks]
        base = {'source': self.source}
        if any(x and looks_like_essay_request(x) for x in texts):
            return {**base, 'estimate': None, 'criteria': [], 'feedback': msg(lang, 'refuseEssay'), 'next_step': msg(lang, 'refuseEssayNext'), 'refused': 'not_an_answer'}
        if skill == 'speaking':
            spoken = [t for t in (transcripts or []) if t]
            if spoken:
                return {**base, **self._speaking(spoken, scale, lang)}
            if transcripts is not None and audio_parts:
                return {**base, 'estimate': None, 'criteria': [], 'feedback': msg(lang, 'speakingNoSpeech'), 'next_step': msg(lang, 'speakingNext'), 'transcripts': []}
            typed = [x for x in texts if x]
            if not typed:
                return {**base, 'estimate': None, 'criteria': [], 'feedback': msg(lang, 'speakingAudioOnly'), 'next_step': msg(lang, 'speakingNext')}
            criteria, _ = self._criteria(' '.join(typed), 0, lang)
            return {**base, 'estimate': None, 'criteria': [c for c in criteria if c['criterion'] != 'task'], 'feedback': msg(lang, 'speakingTextOnly'), 'next_step': msg(lang, 'speakingNext')}

        weighted = weights = 0.0
        merged: list[dict] = []
        for task in tasks:
            criteria, mid = self._criteria(task.get('text') or '', int(task.get('min_words') or 0), lang)
            w = float(task.get('weight') or 1)
            weighted += mid * w
            weights += w
            merged = criteria if not merged else [
                {**c, 'low': (c['low'] + criteria[i]['low']) / 2, 'high': (c['high'] + criteria[i]['high']) / 2} for i, c in enumerate(merged)
            ]
        merged = [{**c, 'low': _round(c['low']), 'high': _round(c['high'])} for c in merged]
        mid = weighted / weights if weights else 0
        # Under-length answers lose a lot in the real exam: cap the overall band by the shortest task.
        for task in tasks:
            minimum = int(task.get('min_words') or 0)
            if minimum:
                ratio = text_stats(task.get('text') or '')['words'] / minimum
                if ratio < 0.5:
                    mid = min(mid, 4.0)
                elif ratio < 0.8:
                    mid = min(mid, 5.0)
        corrections = [c for t in tasks for c in find_corrections(t.get('text') or '')][:3]
        feedback = [msg(lang, 'writingSummary', words=' / '.join(str(text_stats(t.get('text') or '')['words']) for t in tasks))]
        if corrections:
            feedback.append(msg(lang, 'writingCorrections', list='; '.join(f'“{c["original"]}” → “{c["corrected"]}”' for c in corrections)))
        return {**base, 'estimate': estimate_range(mid, scale, self.model_version), 'criteria': merged, 'feedback': ' '.join(feedback), 'next_step': msg(lang, 'writingNext')}

    # --- Speaking from server transcripts (IELTS: fluency, lexical, grammar, pronunciation)
    def _speaking(self, spoken: list[dict], scale: str, lang: str) -> dict:
        text = ' '.join(t['text'] for t in spoken)
        words = [w for t in spoken for w in t['words']]
        speech = sum(t['speech_sec'] for t in spoken) or 1
        wpm = len(words) / speech * 60
        pauses = sum(t['long_pauses'] for t in spoken)
        pauses_per_min = pauses / (speech / 60) if speech > 5 else pauses
        s = text_stats(text)
        errors = len(find_corrections(text))
        clear = sum(1 for w in words if w['probability'] >= 0.6) / len(words) if words else 0
        mean_p = sum(w['probability'] for w in words) / len(words) if words else 0

        # Fluency: natural pace is ~100–160 wpm for this level of test; long pauses and very short answers cost.
        pace = 1 - min(1, abs(min(max(wpm, 40), 200) - 130) / 90)
        fluency = 3.5 + pace * 2.5 + min(1.5, s['linkers'] * 0.5) - min(1.5, pauses_per_min * 0.4) + (0.5 if len(words) >= 60 else -0.5 if len(words) < 20 else 0)
        lexical = 3.5 + min(2.5, s['lexical_diversity'] * 4 - 1.5) + min(1, s['long_words'] / 8)
        grammar = 4 + min(1.5, s['avg_sentence'] / 12) - min(2, errors * 0.5) + (0.5 if s['sentences'] >= 4 else 0)
        pron = 3.5 + max(0.0, mean_p - 0.4) * 7

        def make(criterion, value, note):
            mid = _clamp(_round(value))
            return {'criterion': criterion, 'low': _clamp(mid - 0.5), 'high': _clamp(mid + 0.5), 'note': note}

        criteria = [
            make('fluency', fluency, msg(lang, 'fluencyNote', wpm=round(wpm), pauses=pauses, linkers=s['linkers'])),
            make('lexical', lexical, msg(lang, 'lexicalNote', diversity=round(s['lexical_diversity'] * 100))),
            make('grammar', grammar, msg(lang, 'grammarNote', errors=errors, avg=f'{s["avg_sentence"]:.1f}')),
            make('pronunciation', pron, msg(lang, 'pronunciationNote', clear=round(clear * 100))),
        ]
        mid = sum((c['low'] + c['high']) / 2 for c in criteria) / 4
        if len(words) < 25:
            mid = min(mid, 4.5)  # too little speech for a reliable band
        corrections = find_corrections(text)[:3]
        feedback = [msg(lang, 'speakingSummary', words=len(words), sec=round(speech))]
        if corrections:
            feedback.append(msg(lang, 'writingCorrections', list='; '.join(f'“{c["original"]}” → “{c["corrected"]}”' for c in corrections)))
        return {
            'estimate': estimate_range(mid, scale, f'{self.model_version}+whisper'),
            'criteria': criteria,
            'feedback': ' '.join(feedback),
            'next_step': msg(lang, 'speakingNext'),
            'transcripts': [t['text'] for t in spoken],
        }

    # --- Pronunciation (AS-06). `heard` is the speech-recognition transcript from the browser.
    def pronunciation(self, *, target: str, heard: str, lang: str, transcript: dict | None = None) -> dict | None:
        item = next((p for p in load('pronunciation') if target in p['words']), None)
        if not item:
            return None
        if transcript and transcript.get('words'):
            return self._pronunciation_from_words(item, target, transcript['words'], lang)
        normal = re.sub(r"[^a-z' ]", '', (heard or '').lower()).strip()
        if not normal:
            return {'target': target, 'heard': None, 'phonemes': [{'symbol': item['phoneme'], 'score': 0}], 'overall': 0, 'intelligibility': 'unclear', 'source': 'speech_api'}
        exact = target in normal.split(' ')
        confused = next((c for c in item['confusions'].get(target, []) if c in normal), None)
        score = 88 + random.randint(0, 8) if exact else 32 + random.randint(0, 10) if confused else 55 + random.randint(0, 10)
        phoneme = {'symbol': item['phoneme'], 'score': score}
        if not exact:
            phoneme['tip'] = item['tip'].get(lang) or item['tip']['en']
        return {
            'target': target,
            'heard': normal,
            'phonemes': [phoneme],
            'overall': score,
            'intelligibility': 'clear' if exact else 'unclear' if confused else 'mostly_clear',
            'source': 'speech_api',
        }


    def _pronunciation_from_words(self, item: dict, target: str, words: list[dict], lang: str) -> dict:
        """Server STT: the target word must be recognised; its recognition confidence gives the score."""
        clean = [(re.sub(r"[^a-z']", '', w['word'].lower()), w['probability']) for w in words]
        heard = ' '.join(w for w, _ in clean if w)
        hits = [p for w, p in clean if w == target]
        confused = next((c for c in item['confusions'].get(target, []) if any(w == c for w, _ in clean)), None)
        if hits:
            score = round(60 + 40 * max(hits))
            intelligibility = 'clear' if score >= 80 else 'mostly_clear'
        elif confused:
            score, intelligibility = 35, 'unclear'
        else:
            score, intelligibility = 50, 'unclear' if not heard else 'mostly_clear'
        phoneme = {'symbol': item['phoneme'], 'score': score}
        if score < 80:
            phoneme['tip'] = item['tip'].get(lang) or item['tip']['en']
        return {'target': target, 'heard': heard or None, 'phonemes': [phoneme], 'overall': score, 'intelligibility': intelligibility, 'source': 'whisper'}


def _ms(started: float) -> int:
    return round((time.perf_counter() - started) * 1000)


def get_provider():
    """AI_PROVIDER=auto (default): the language model when ANTHROPIC_API_KEY is set, otherwise rules."""
    from django.conf import settings

    cfg = settings.SPEAKUP
    choice = cfg.get('AI_PROVIDER', 'auto')
    if choice == 'heuristic' or not cfg.get('ANTHROPIC_API_KEY'):
        return _heuristic()
    from .llm import AnthropicProvider, SafeProvider

    return SafeProvider(AnthropicProvider(), _heuristic())


@lru_cache
def _heuristic() -> HeuristicProvider:
    return HeuristicProvider()
