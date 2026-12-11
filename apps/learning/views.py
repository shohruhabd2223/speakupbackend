import json

from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.billing.services import ensure_ai_allowed
from apps.core.exceptions import ApiError
from apps.core.models import audit
from apps.core.permissions import IsMethodist, role_required
from apps.core.utils import now, request_lang

from . import speech
from .ai import estimate_level, get_provider, load
from .models import AiErrorReport, AiReviewRecord, ContentItem, EvalRun, LessonAttempt, PlacementRecord, TutorTurnLog

MAX_AUDIO_BYTES = 15 * 1024 * 1024


def _lesson(track: str, index: int) -> dict:
    rows = load('lessons').get(track)
    if rows is None or not (0 <= index < len(rows)):
        raise ApiError(404, 'lesson_not_found')
    return rows[index]


def _parse_lesson_key(key: str) -> tuple[str, int]:
    track, _, raw = key.partition('-')
    if track not in ('IELTS', 'CEFR') or not raw.isdigit():
        raise ApiError(404, 'lesson_not_found')
    return track, int(raw)


class LessonView(APIView):
    """GET /lessons/{track}-{id}/ — explanation in the interface language; the exercise stays English."""

    def get(self, request, key: str):
        track, index = _parse_lesson_key(key)
        row = _lesson(track, index)
        lang = request_lang(request)
        return Response({
            'id': index, 'track': track, 'label': row['label'][lang], 'title': row['title'][lang],
            'explanation': row['explanation'][lang], 'sample': row['sample'], 'question': row['question'], 'choices': row['choices'],
        })


class AttemptView(APIView):
    class Input(serializers.Serializer):
        lesson_id = serializers.CharField(max_length=20)
        choice = serializers.IntegerField(min_value=0, max_value=10)

    def post(self, request):
        data = self.Input(data=request.data)
        data.is_valid(raise_exception=True)
        key = data.validated_data['lesson_id']
        track, index = _parse_lesson_key(key)
        row = _lesson(track, index)
        choice = data.validated_data['choice']
        correct = row['correct'] == choice
        LessonAttempt.objects.create(user=request.user, lesson_key=key, choice=choice, correct=correct)
        body = {'correct': correct, 'feedback': row['feedback'][request_lang(request)]}
        if not correct:
            body['correct_choice'] = row['correct']
        return Response(body)


class PlacementView(APIView):
    """Correctness is checked here against the item bank — the client's `correct` flag is not trusted."""

    class Answer(serializers.Serializer):
        item_id = serializers.CharField(max_length=20)
        choice = serializers.IntegerField(min_value=0, max_value=10)

    class Input(serializers.Serializer):
        answers = serializers.ListField(child=serializers.DictField(), min_length=1, max_length=40)

    def post(self, request):
        data = self.Input(data=request.data)
        data.is_valid(raise_exception=True)
        bank = {i['id']: i for i in load('placement')['items']}
        answers = []
        for raw in data.validated_data['answers']:
            answer = self.Answer(data=raw)
            answer.is_valid(raise_exception=True)
            item = bank.get(answer.validated_data['item_id'])
            if not item:
                raise ApiError(400, 'unknown_item')
            answers.append({'item_id': item['id'], 'level': item['level'], 'skill': item['skill'], 'correct': item['correct'] == answer.validated_data['choice']})
        cefr = estimate_level(answers)

        def skill(name):
            rows = [a for a in answers if a['skill'] == name]
            return estimate_level(rows) if len(rows) >= 2 else cefr

        low, high = load('placement')['cefrToBand'][cefr]
        speaking = {'low': low, 'high': high, 'confidence': 'low', 'scale': 'ielts', 'ai_generated': True, 'not_official': True, 'model_version': 'placement-0.2'}
        wrong = sum(1 for a in answers if not a['correct'])
        result = {
            'cefr': cefr,
            'skills': {'grammar': skill('grammar'), 'vocabulary': skill('vocabulary'), 'reading': skill('reading')},
            'speaking': speaking,
            'weak_areas': ['grammar', 'fluency'] if wrong > 4 else ['fluency', 'pronunciation'],
            'completed_at': now().isoformat(),
        }
        user = request.user
        user.cefr = cefr
        user.speaking_band = speaking
        user.save(update_fields=['cefr', 'speaking_band'])
        PlacementRecord.objects.create(user=user, answers=answers, result=result)
        return Response(result)


class TutorTurnView(APIView):
    throttle_scope = 'ai'

    class Input(serializers.Serializer):
        scenario_id = serializers.CharField(max_length=40)
        text = serializers.CharField(max_length=1200)
        history = serializers.ListField(child=serializers.DictField(), required=False, max_length=40)

    def post(self, request):
        data = self.Input(data=request.data)
        data.is_valid(raise_exception=True)
        user = request.user
        ensure_ai_allowed(user)
        scenarios = load('scenarios')
        scenario = next((s for s in scenarios if s['id'] == data.validated_data['scenario_id']), scenarios[0])
        reply = get_provider().tutor_reply(
            scenario=scenario, history=data.validated_data.get('history', []), text=data.validated_data['text'],
            lang=request_lang(request), teen=user.is_teen,
        )
        keep_text = user.has_consent('training')
        TutorTurnLog.objects.create(
            user=user, scenario_id=scenario['id'], text=data.validated_data['text'] if keep_text else '',
            reply=reply['text'] if keep_text else '', refusal=reply.get('policy', ''), latency_ms=reply['latency_ms'],
        )
        return Response({
            'id': f'turn-{TutorTurnLog.objects.filter(user=user).count()}-{int(now().timestamp())}',
            'role': 'ai', 'text': reply['text'], 'at': now().isoformat(),
            'corrections': reply.get('corrections', []), 'latency_ms': reply['latency_ms'], 'refusal': bool(reply.get('refusal')),
            'source': reply.get('source', 'demo'),
        })


def _transcribe_upload(file, hint: str | None = None) -> dict | None:
    """Server STT for an uploaded WAV; None when STT is not available (the browser transcript is used then)."""
    if not file or not speech.available():
        return None
    if file.size > MAX_AUDIO_BYTES:
        raise ApiError(413, 'audio_too_large')
    try:
        return speech.transcribe(file.read(), hint=hint)
    except speech.SpeechError as exc:
        if str(exc) in ('bad_audio', 'audio_too_long'):
            raise ApiError(400 if str(exc) == 'bad_audio' else 413, str(exc)) from exc
        return None


class SpeechTranscribeView(APIView):
    """POST /speech/transcribe/ (multipart: audio = 16 kHz mono WAV) → text with word timings and confidence."""

    throttle_scope = 'ai'

    def post(self, request):
        if not speech.available():
            raise ApiError(503, 'stt_unavailable')
        file = request.FILES.get('audio')
        if not file:
            raise ApiError(400, 'no_audio')
        result = _transcribe_upload(file)
        if result is None:
            raise ApiError(503, 'stt_unavailable')
        return Response(result)


class PronunciationView(APIView):
    throttle_scope = 'ai'

    def post(self, request):
        target = (request.data.get('target') or '').strip().lower()
        heard = request.data.get('heard') or ''
        # The audio is not stored: it is transcribed in memory (Whisper) when available, else the browser transcript is used.
        transcript = _transcribe_upload(request.FILES.get('audio'))
        result = get_provider().pronunciation(target=target, heard=heard, lang=request_lang(request), transcript=transcript)
        if result is None:
            raise ApiError(404, 'unknown_word')
        return Response(result)


class _ReviewBase(APIView):
    throttle_scope = 'ai'
    skill = 'writing'

    class Task(serializers.Serializer):
        part = serializers.CharField(max_length=40, allow_blank=True, required=False)
        prompt = serializers.CharField(max_length=4000, allow_blank=True, required=False)
        text = serializers.CharField(max_length=20000, allow_blank=True, required=False)
        min_words = serializers.IntegerField(required=False, min_value=0)
        max_words = serializers.IntegerField(required=False, min_value=0)
        weight = serializers.FloatField(required=False, min_value=0)

    def post(self, request):
        raw = request.data.get('payload')
        try:
            payload = json.loads(raw) if isinstance(raw, str) else (raw or request.data)
        except json.JSONDecodeError as exc:
            raise ApiError(400, 'invalid_payload') from exc
        scale = payload.get('scale') if payload.get('scale') in ('ielts', 'cefr') else 'ielts'
        tasks = []
        for item in (payload.get('tasks') or [])[:6]:
            task = self.Task(data=item)
            task.is_valid(raise_exception=True)
            tasks.append(task.validated_data)
        if not tasks:
            raise ApiError(400, 'no_tasks')
        audio = {name: file for name, file in request.FILES.items() if name.startswith('audio_')}
        for file in audio.values():
            if file.size > MAX_AUDIO_BYTES:
                raise ApiError(413, 'audio_too_large')
        user = request.user
        if not user.has_consent('ai_feedback'):
            raise ApiError(403, 'consent_required')
        ensure_ai_allowed(user)
        transcripts = None
        if self.skill == 'speaking' and audio and speech.available():
            # Each recorded part is transcribed in memory; recordings are not stored.
            transcripts = [r for r in (_transcribe_upload(audio[k]) for k in sorted(audio, key=lambda n: int(n.split('_')[1]))) if r is not None]
            transcripts = [t for t in transcripts if t['text']]
        result = get_provider().review(skill=self.skill, scale=scale, tasks=tasks, lang=request_lang(request), audio_parts=len(audio), transcripts=transcripts)
        AiReviewRecord.objects.create(user=user, skill=self.skill, scale=scale, request={'tasks': tasks, 'audio_parts': len(audio)}, result=result)
        return Response(result)


class WritingEvaluateView(_ReviewBase):
    skill = 'writing'


class MockEvaluateView(_ReviewBase):
    skill = 'speaking'


class ContentItemSerializer(serializers.ModelSerializer):
    class Meta:
        model = ContentItem
        fields = ['id', 'title', 'track', 'cefr', 'version', 'status', 'origin', 'approved_by', 'body']

    def to_representation(self, instance):
        data = super().to_representation(instance)
        if not data['approved_by']:
            data['approved_by'] = None
        return data


class ContentListView(APIView):
    permission_classes = [IsMethodist]

    def get(self, request):
        return Response(ContentItemSerializer(ContentItem.objects.all(), many=True).data)


class ContentReviewView(APIView):
    permission_classes = [IsMethodist]

    class Input(serializers.Serializer):
        status = serializers.ChoiceField(choices=['approved', 'rejected'])

    def post(self, request, pk: str):
        data = self.Input(data=request.data)
        data.is_valid(raise_exception=True)
        item = ContentItem.objects.filter(id=pk).first()
        if not item:
            raise ApiError(404, 'content_not_found')
        item.status = data.validated_data['status']
        item.approved_by = (request.user.name or 'Metodist') if item.status == 'approved' else ''
        item.save()
        audit(request.user, f'content.{item.status}', item.title)
        return Response(ContentItemSerializer(ContentItem.objects.all(), many=True).data)


class EvalRunSerializer(serializers.ModelSerializer):
    class Meta:
        model = EvalRun
        fields = ['id', 'model', 'created_at', 'set', 'metrics', 'passed']


class EvalRunListView(APIView):
    permission_classes = [role_required('admin', 'methodist', 'moderator')]

    def get(self, request):
        return Response(EvalRunSerializer(EvalRun.objects.all(), many=True).data)


class AiErrorReportSerializer(serializers.ModelSerializer):
    class Meta:
        model = AiErrorReport
        fields = ['id', 'kind', 'source', 'model_version', 'content', 'comment', 'status', 'created_at']


class AiErrorReportView(APIView):
    """POST /ai/reports/ — the learner flags a wrong AI answer (AC-36)."""

    class Input(serializers.Serializer):
        kind = serializers.ChoiceField(choices=[k for k, _ in AiErrorReport.KINDS])
        source = serializers.CharField(max_length=10, required=False, allow_blank=True)
        model_version = serializers.CharField(max_length=80, required=False, allow_blank=True)
        content = serializers.CharField(max_length=4000)
        comment = serializers.CharField(max_length=500, required=False, allow_blank=True)

    def post(self, request):
        data = self.Input(data=request.data)
        data.is_valid(raise_exception=True)
        report = AiErrorReport.objects.create(user=request.user, **data.validated_data)
        return Response(AiErrorReportSerializer(report).data, status=201)


class AiErrorReportListView(APIView):
    permission_classes = [role_required('admin', 'methodist')]

    def get(self, request):
        return Response(AiErrorReportSerializer(AiErrorReport.objects.all()[:100], many=True).data)
