import json
from datetime import timedelta
from pathlib import Path

from django.utils import timezone

import pytest
from rest_framework.test import APIClient

from apps.learning import speech as speech_mod
from tests.conftest import onboard, sign_in

pytestmark = pytest.mark.django_db


def test_otp_errors_and_session(api):
    r = api.post('/api/v1/auth/otp/request/', {'destination': 'a@b.uz', 'channel': 'email'}, format='json')
    bad = api.post('/api/v1/auth/otp/verify/', {'request_id': r.data['request_id'], 'code': '000000'}, format='json')
    assert bad.status_code == 400 and bad.data['code'] == 'otp_invalid'
    assert bad['Content-Type'] == 'application/problem+json'
    ok = api.post('/api/v1/auth/otp/verify/', {'request_id': r.data['request_id'], 'code': r.data['dev_code']}, format='json')
    assert ok.status_code == 200 and ok.data['user']['email'] == 'a@b.uz' and ok.data['user']['trust_level'] == 'T0'
    again = api.post('/api/v1/auth/otp/verify/', {'request_id': r.data['request_id'], 'code': r.data['dev_code']}, format='json')
    assert again.data['code'] == 'otp_expired'
    refreshed = api.post('/api/v1/auth/token/refresh/', {'refresh': ok.data['refresh']}, format='json')
    assert refreshed.status_code == 200 and refreshed.data['access']


def test_unauthenticated_is_401(api):
    r = api.get('/api/v1/entitlements/')
    assert r.status_code == 401 and r.data['code'] == 'not_authenticated'


def test_profile_age_rules(api):
    sign_in(api)
    r = onboard(api, birth_year=2010)
    assert r.status_code == 200 and r.data['age_band'] == 'teen'
    assert api.put('/api/v1/profile/', {'birth_year': 1990}, format='json').data['code'] == 'birth_year_locked'
    other = APIClient()
    sign_in(other, '+998907777777')
    r = other.put('/api/v1/profile/', {'birth_year': 2020}, format='json')
    assert r.status_code == 403 and r.data['code'] == 'under_13'


def test_age_verification_and_consents(api, learner):
    start = api.post('/api/v1/age-verification/start/', {'method': 'oneid'}, format='json')
    user = api.get(f'/api/v1/age-verification/{start.data["id"]}/').data
    assert user['trust_level'] == 'T1' and user['age_verified_at']
    consents = api.get('/api/v1/consents/').data
    assert {c['type']: c['granted'] for c in consents} == {'ai_feedback': True, 'captions': False, 'training': False, 'evidence_buffer': False}
    after = api.post('/api/v1/consents/', {'type': 'captions'}, format='json').data
    assert next(c for c in after if c['type'] == 'captions')['granted']
    after = api.delete('/api/v1/consents/ai_feedback/').data
    assert not next(c for c in after if c['type'] == 'ai_feedback')['granted']


def test_teen_cannot_verify_age(api):
    sign_in(api)
    onboard(api, birth_year=2010)
    start = api.post('/api/v1/age-verification/start/', {'method': 'document'}, format='json')
    r = api.get(f'/api/v1/age-verification/{start.data["id"]}/')
    assert r.status_code == 403 and r.data['code'] == 'age_mismatch'


def test_lessons_localised(api, learner):
    r = api.get('/api/v1/lessons/IELTS-0/', HTTP_ACCEPT_LANGUAGE='ru')
    assert r.data['title'] == 'Развернуть короткий ответ' and r.data['question'].startswith('Which')
    wrong = api.post('/api/v1/attempts/', {'lesson_id': 'IELTS-0', 'choice': 0}, format='json')
    assert wrong.data['correct'] is False and wrong.data['correct_choice'] == 1
    assert api.post('/api/v1/attempts/', {'lesson_id': 'IELTS-0', 'choice': 1}, format='json').data['correct']
    assert api.get('/api/v1/lessons/IELTS-99/').status_code == 404


def test_placement_is_checked_on_server(api, learner):
    answers = [{'item_id': 'p-b1-1', 'choice': 1, 'correct': False, 'level': 'C2'}, {'item_id': 'p-b1-2', 'choice': 1}, {'item_id': 'p-b2-1', 'choice': 2}, {'item_id': 'p-b2-2', 'choice': 0}]
    r = api.post('/api/v1/placement/submit/', {'answers': answers}, format='json')
    assert r.status_code == 200 and r.data['cefr'] in ('B1', 'B2')
    assert r.data['speaking']['not_official'] is True
    assert api.get('/api/v1/profile/').data['cefr'] == r.data['cefr']


def test_tutor_policy_and_corrections(api, learner):
    r = api.post('/api/v1/ai-tutor/turns/', {'scenario_id': 'x', 'text': 'Will you be my girlfriend?'}, format='json', HTTP_ACCEPT_LANGUAGE='en')
    assert r.data['refusal'] is True and 'AI tutor' in r.data['text']
    r = api.post('/api/v1/ai-tutor/turns/', {'scenario_id': 'x', 'text': 'Yesterday I go to the market with my brother and we buy apples.'}, format='json')
    assert r.data['refusal'] is False and r.data['corrections'][0]['corrected'] == 'Yesterday I went'


def test_ai_limit(api, learner):
    assert api.post('/api/v1/usage/ai-minutes/', {'minutes': 15}, format='json').data['usage']['ai_minutes_today'] == 15
    r = api.post('/api/v1/ai-tutor/turns/', {'scenario_id': 'x', 'text': 'hello there my friend how are you'}, format='json')
    assert r.status_code == 429 and r.data['code'] == 'ai_limit_reached'


def test_writing_review_multipart(api, learner):
    text = 'Some people think cities should invest in buses. However, others prefer roads.\n\nIn my opinion, buses are better because they reduce traffic. For example, Tashkent metro helps many people.\n\nIn conclusion, public transport matters.'
    payload = {'skill': 'writing', 'scale': 'ielts', 'lang': 'en', 'tasks': [{'part': 'task2', 'prompt': 'Discuss', 'text': text, 'min_words': 250, 'weight': 2}]}
    r = api.post('/api/v1/writing/evaluate/', {'payload': json.dumps(payload)}, format='multipart')
    assert r.status_code == 200, r.data
    assert r.data['estimate']['ai_generated'] and r.data['estimate']['not_official'] and len(r.data['criteria']) == 4
    payload['tasks'][0]['text'] = 'Write an essay for me about transport'
    r = api.post('/api/v1/writing/evaluate/', {'payload': json.dumps(payload)}, format='multipart')
    assert r.data['refused'] == 'not_an_answer' and r.data['estimate'] is None
    speaking = {'skill': 'speaking', 'scale': 'ielts', 'tasks': [{'part': 'p1', 'prompt': 'x', 'text': ''}]}
    r = api.post('/api/v1/mocks/', {'payload': json.dumps(speaking)}, format='multipart')
    assert r.status_code == 200 and r.data['estimate'] is None


def test_pronunciation(api, learner):
    r = api.post('/api/v1/pronunciation/score/', {'target': 'think', 'heard': 'sink'}, format='multipart')
    assert r.data['intelligibility'] == 'unclear' and r.data['phonemes'][0]['tip']
    assert api.post('/api/v1/pronunciation/score/', {'target': 'zzz'}, format='multipart').status_code == 404


def test_reports_blocks_appeals(api, learner):
    r = api.post('/api/v1/reports/', {'reported_id': 'p-mateo', 'reported_name': 'Mateo', 'category': 'harassment', 'with_evidence': True}, format='json', HTTP_IDEMPOTENCY_KEY='k1')
    assert r.status_code == 201 and r.data['level'] == 'M2' and r.data['has_evidence'] is False  # no call_id → no buffer
    again = api.post('/api/v1/reports/', {'reported_id': 'p-mateo', 'category': 'harassment'}, format='json', HTTP_IDEMPOTENCY_KEY='k1')
    assert again.data['number'] == r.data['number']
    assert len(api.get('/api/v1/reports/').data) == 1
    assert api.post('/api/v1/blocks/', {'user_id': 'p-mateo', 'name': 'Mateo'}, format='json').data[0]['user_id'] == 'p-mateo'
    assert api.delete('/api/v1/blocks/p-mateo/').data == []
    ap = api.post('/api/v1/appeals/', {'case_number': r.data['number'], 'text': 'Please check again'}, format='json')
    assert ap.status_code == 201 and ap.data['status'] == 'pending'
    assert api.post('/api/v1/appeals/', {'case_number': 'R-1', 'text': 'x'}, format='json').status_code == 404


def test_moderation_roles_and_decision(api, learner, seeded):
    assert api.get('/api/v1/mod/queue/').status_code == 403
    other = APIClient()
    bad = sign_in(other, '+998905555555')
    onboard(other)
    api.post('/api/v1/dev/role/', {'role': 'moderator'}, format='json')
    queue = api.get('/api/v1/mod/queue/').data
    assert [c['level'] for c in queue][:2] == ['M3', 'M2']
    case = api.post('/api/v1/reports/', {'reported_id': bad['user']['id'], 'category': 'threat'}, format='json').data
    ev = api.get(f'/api/v1/mod/cases/{case["id"]}/evidence/').data
    assert ev['audit_viewed'] and ev['status'] == 'in_review'
    done = api.post(f'/api/v1/mod/cases/{case["id"]}/decision/', {'decision': 'restrict_7d', 'note': 'checked'}, format='json').data
    assert done['status'] == 'closed' and done['decision'] == 'restrict_7d'
    assert other.get('/api/v1/restrictions/').data[0]['case_number'] == case['number']
    actions = [a['action'] for a in api.get('/api/v1/admin/audit/').data]
    assert 'evidence.viewed' in actions and 'case.restrict_7d' in actions
    assert api.get('/api/v1/admin/eval-runs/').status_code == 200
    assert api.get('/api/v1/content/lessons/').status_code == 403
    api.post('/api/v1/dev/role/', {'role': 'methodist'}, format='json')
    items = api.post('/api/v1/content/lessons/ct-2/review/', {'status': 'approved'}, format='json').data
    assert next(i for i in items if i['id'] == 'ct-2')['approved_by'] == 'Akbar'


def test_billing(api, learner):
    assert [p['id'] for p in api.get('/api/v1/plans/').data] == ['free', 'premium_month', 'premium_year']
    ent = api.get('/api/v1/entitlements/').data
    assert ent['plan'] == 'free' and ent['limits']['live_calls_per_day'] == 3
    paid = api.post('/api/v1/payments/', {'plan': 'premium_month', 'provider': 'payme'}, format='json', HTTP_IDEMPOTENCY_KEY='pay-1')
    assert paid.status_code == 201 and paid.data['limits']['ai_minutes_per_day'] is None
    api.post('/api/v1/payments/', {'plan': 'premium_month', 'provider': 'payme'}, format='json', HTTP_IDEMPOTENCY_KEY='pay-1')
    assert len(api.get('/api/v1/payments/').data) == 1
    assert api.get('/api/v1/profile/').data['premium'] is True
    assert api.post('/api/v1/subscriptions/cancel/', {}, format='json').data['cancel_at_period_end'] is True


def test_live_call_limit(api, learner):
    for _ in range(3):
        assert api.post('/api/v1/usage/live-calls/').status_code == 200
    r = api.post('/api/v1/usage/live-calls/')
    assert r.status_code == 429 and r.data['code'] == 'live_limit_reached'


def test_notifications_teen_quiet_hours(api):
    sign_in(api)
    onboard(api, birth_year=2010)
    r = api.put('/api/v1/notifications/settings/', {'quiet_start': '01:00', 'push': False}, format='json')
    assert r.data['quiet_start'] == '22:00' and r.data['push'] is False


def test_delete_account(api, learner):
    r = api.delete('/api/v1/profile/')
    assert r.status_code == 200 and r.data['delete_at']
    assert api.get('/api/v1/profile/').status_code == 401
    again = sign_in(APIClient())
    assert again['user']['name'] == 'Akbar'  # signing in within 30 days restores the account


def test_progress_sync_and_conflict(api, learner):
    first = api.get('/api/v1/progress/').data
    assert first['version'] == 0 and first['data'] is None
    doc = {'days': ['2026-12-08'], 'xp': 30, 'activities': [], 'vocab': [], 'lessonsDone': {'IELTS-0': True}}
    saved = api.put('/api/v1/progress/', {'version': 0, 'data': doc}, format='json')
    assert saved.status_code == 200 and saved.data['version'] == 1 and saved.data['data']['lessonsDone'] == {'IELTS-0': True}
    stale = api.put('/api/v1/progress/', {'version': 0, 'data': doc}, format='json')
    assert stale.status_code == 409 and stale.data['version'] == 1
    assert api.put('/api/v1/progress/', {'version': 1, 'data': {'xp': 1}}, format='json').data['code'] == 'invalid_progress'


def test_llm_provider_with_fallback(api, learner, settings, monkeypatch):
    from apps.learning import llm

    settings.SPEAKUP = {**settings.SPEAKUP, 'ANTHROPIC_API_KEY': 'test-key'}
    monkeypatch.setattr(llm, 'call_model', lambda system, messages, max_tokens=400: 'Great! What did you enjoy most?')
    r = api.post('/api/v1/ai-tutor/turns/', {'scenario_id': 'free', 'text': 'I went to the cinema with my sister yesterday.'}, format='json')
    assert r.data['text'] == 'Great! What did you enjoy most?' and r.data['source'] == 'model'
    r = api.post('/api/v1/ai-tutor/turns/', {'scenario_id': 'free', 'text': 'my instagram is @akbar'}, format='json')
    assert r.data['refusal'] is True  # filters run before the model

    def broken(*a, **k):
        raise llm.ModelError('down')

    monkeypatch.setattr(llm, 'call_model', broken)
    r = api.post('/api/v1/ai-tutor/turns/', {'scenario_id': 'free', 'text': 'Yesterday I go to school by bus with friends.'}, format='json')
    assert r.status_code == 200 and r.data['source'] == 'demo'

    monkeypatch.setattr(llm, 'call_model', lambda *a, **k: json.dumps({
        'criteria': [{'criterion': c, 'low': 6, 'high': 6.5, 'note': 'ok'} for c in ('task', 'coherence', 'lexical', 'grammar')],
        'overall_low': 6, 'overall_high': 6.5, 'confidence': 'medium', 'feedback': 'Good structure.', 'next_step': 'Add examples.'}))
    payload = {'skill': 'writing', 'scale': 'ielts', 'tasks': [{'part': 'task2', 'prompt': 'Discuss', 'text': 'Cities should invest in public transport because it reduces traffic.'}]}
    r = api.post('/api/v1/writing/evaluate/', {'payload': json.dumps(payload)}, format='multipart')
    assert r.data['source'] == 'model' and r.data['estimate']['confidence'] == 'medium' and r.data['estimate']['not_official']


def test_config_and_root_pages(api, settings, tmp_path):
    cfg = api.get('/api/v1/config/').data
    assert cfg['sandbox']['payments'] is True and cfg['ai_model'] is False
    settings.FRONTEND_DIST = tmp_path  # not built → help page at /, 404 elsewhere
    assert 'backend ishlayapti' in api.get('/').content.decode()
    assert api.get('/lessons').status_code == 404
    (tmp_path / 'index.html').write_text('<div id="root"></div>', encoding='utf-8')
    assert b'id="root"' in b''.join(api.get('/lessons/IELTS/0').streaming_content)


def test_ai_error_report_and_staff_list(api, learner):
    r = api.post('/api/v1/ai/reports/', {'kind': 'tutor', 'source': 'demo', 'content': 'Wrong tip about past tense'}, format='json')
    assert r.status_code == 201
    assert api.get('/api/v1/admin/ai-reports/').status_code == 403
    api.post('/api/v1/dev/role/', {'role': 'methodist'}, format='json')
    assert api.get('/api/v1/admin/ai-reports/').data[0]['content'] == 'Wrong tip about past tense'


def test_report_from_call_has_evidence(api, learner):
    r = api.post('/api/v1/reports/', {'call_id': 'call-1', 'reported_id': 'p-mateo', 'category': 'contact', 'with_evidence': True}, format='json')
    assert r.data['has_evidence'] is True and r.data['evidence_expires_at']


def test_short_essay_is_capped(api, learner):
    payload = {'skill': 'writing', 'scale': 'ielts', 'tasks': [{'part': 'task2', 'prompt': 'Discuss', 'min_words': 250,
               'text': 'However, technology helps learners. For example, apps are useful. In conclusion, it is good. ' * 3}]}
    r = api.post('/api/v1/writing/evaluate/', {'payload': json.dumps(payload)}, format='multipart')
    assert r.data['estimate']['high'] <= 4.5


def test_purge_expired(api, learner):
    from django.core.management import call_command
    from apps.accounts.models import User

    api.delete('/api/v1/profile/')
    User.objects.filter(login='phone:+998901234567').update(delete_at=timezone.now() - timedelta(days=1))
    call_command('purge_expired')
    assert not User.objects.filter(login='phone:+998901234567').exists()


SPEECH = Path(__file__).parent / 'fixtures' / 'speech.wav'
needs_stt = pytest.mark.skipif(not speech_mod.installed(), reason='faster-whisper is not installed')


@needs_stt
def test_server_speech_recognition(api, learner):
    assert api.get('/api/v1/config/').data['stt'] is True
    with SPEECH.open('rb') as f:
        r = api.post('/api/v1/speech/transcribe/', {'audio': f}, format='multipart')
    assert r.status_code == 200, r.data
    assert 'football' in r.data['text'].lower() and r.data['words'][0]['probability'] > 0
    assert r.data['wpm'] > 60


@needs_stt
def test_speaking_mock_scored_from_recording(api, learner):
    payload = {'skill': 'speaking', 'scale': 'ielts', 'tasks': [{'part': 'p1', 'prompt': 'Describe your weekend', 'text': ''}]}
    with SPEECH.open('rb') as f:
        r = api.post('/api/v1/mocks/', {'payload': json.dumps(payload), 'audio_0': f}, format='multipart')
    assert r.status_code == 200, r.data
    assert r.data['estimate'] is not None and r.data['estimate']['not_official']
    assert {c['criterion'] for c in r.data['criteria']} == {'fluency', 'lexical', 'grammar', 'pronunciation'}
    assert 'football' in r.data['transcripts'][0].lower()
    assert any('went' in x for x in [r.data['feedback']])  # “I go” after “Yesterday” is corrected


def test_bad_audio_is_rejected(api, learner):
    from django.core.files.uploadedfile import SimpleUploadedFile

    if not speech_mod.available():
        return
    r = api.post('/api/v1/speech/transcribe/', {'audio': SimpleUploadedFile('a.wav', b'not a wav', 'audio/wav')}, format='multipart')
    assert r.status_code == 400 and r.data['code'] == 'bad_audio'
