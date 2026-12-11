"""python manage.py seed_demo — content, model eval runs and sample moderation cases (safe to run again)."""
from datetime import timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.learning.models import ContentItem, EvalRun
from apps.safety.models import ModerationCase

CONTENT = [
    ('ct-1', 'Present Perfect vs Past Simple', 'CEFR', 'B1', 3, 'approved', 'methodist', 'Metodist Dilnoza', 'Lesson with 6 exercises and audio.'),
    ('ct-2', 'Linking words for Task 2', 'IELTS', 'B2', 1, 'draft', 'ai', '', 'AI draft: 10 gap-fill items on however / whereas / although. CEFR check: B2 (pass).'),
    ('ct-3', 'Speaking Part 2: describe a person', 'IELTS', 'B1', 1, 'draft', 'ai', '', 'AI draft cue card. Flag: source text claims to be “real IELTS questions 2025” — must not be published (BR-09).'),
    ('ct-4', 'Daily routines', 'CEFR', 'A2', 2, 'approved', 'methodist', 'Metodist Jasur', 'Lesson with picture prompts.'),
]
EVALS = [
    ('ev-12', 'ielts-speaking-v0.4', 'calibration-v1 (300)', {'mae': 0.42, 'accent_gap': 0.18, 'm3_recall': 0.993, 'latency_p95': 1.3}, 30),
    ('ev-13', 'ielts-speaking-v0.5', 'calibration-v1 (300)', {'mae': 0.47, 'accent_gap': 0.31, 'm3_recall': 0.995, 'latency_p95': 1.2}, 3),
    ('ev-14', 'moderation-video-v2.1', 'safety-test-v3', {'mae': 0, 'accent_gap': 0, 'm3_recall': 0.981, 'latency_p95': 2.6}, 50),
]
CASES = [
    ('u-x1', 'Guest 4821', 'nudity', 'ai', 'video.nudity p=0.97 · frame blurred in 0.8 s · session stopped', '', True, 6),
    ('u-x2', 'Ravi', 'contact', 'ai', 'speech.contact_info "my instagram is…" · message blocked', '', True, 40),
    ('u-x3', 'Leo', 'harassment', 'user', '', 'Kept insulting my accent after I asked him to stop.', True, 95),
    ('u-x4', 'Nina', 'spam', 'user', '', '', False, 300),
]


class Command(BaseCommand):
    help = 'Seed demo content, eval runs and moderation cases.'

    def handle(self, *args, **options):
        now = timezone.now()
        for cid, title, track, cefr, version, status, origin, by, body in CONTENT:
            ContentItem.objects.get_or_create(id=cid, defaults=dict(title=title, track=track, cefr=cefr, version=version, status=status, origin=origin, approved_by=by, body=body))
        for eid, model, set_, metrics, hours in EVALS:
            EvalRun.objects.get_or_create(id=eid, defaults=dict(model=model, set=set_, metrics=metrics, passed=EvalRun.gate(metrics, model.startswith('moderation')), created_at=now - timedelta(hours=hours)))
        if not ModerationCase.objects.exists():
            for reported_id, name, category, source, signal, comment, evidence, minutes in CASES:
                ModerationCase.open_case(
                    category=category, reported_id=reported_id, reported_name=name, created_at=now - timedelta(minutes=minutes),
                    comment=comment, source=source, ai_signal=signal, with_evidence=evidence,
                )
            ModerationCase.objects.filter(reporter__isnull=True).update(reporter_name='Aziza')
        self.stdout.write(self.style.SUCCESS('Demo data ready.'))
