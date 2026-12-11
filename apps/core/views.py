from django.conf import settings
from django.http import FileResponse, HttpResponse, JsonResponse
from django.views.decorators.http import require_GET
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.learning import speech

VERSION = '1.0.0'


@require_GET
def health(_request):
    return JsonResponse({'status': 'ok', 'service': 'speakup-api', 'version': VERSION})


class ConfigView(APIView):
    """What runs for real and what is a sandbox — the app shows honest notes for sandbox parts."""

    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request):
        cfg = settings.SPEAKUP
        return Response({
            'version': VERSION,
            'debug': settings.DEBUG,
            'ai_model': bool(cfg['ANTHROPIC_API_KEY']) and cfg['AI_PROVIDER'] != 'heuristic',
            'role_switch': cfg['ALLOW_ROLE_SWITCH'],
            'stt': speech.available(),
            'sandbox': {
                'otp': cfg['OTP_DEV_CODE'],
                'social': cfg['SOCIAL_SANDBOX'],
                'age_verification': cfg['AGE_VERIFICATION_SANDBOX'],
                'payments': cfg['PAYMENTS_SANDBOX'],
                'demo_partners': cfg['DEMO_PARTNERS'],
            },
        })


DEV_PAGE = """<!doctype html><html lang="uz"><head><meta charset="utf-8"><title>SpeakUp AI — backend</title>
<style>body{font-family:system-ui,sans-serif;max-width:640px;margin:60px auto;padding:0 20px;color:#2a1420;line-height:1.5}
h1{color:#76203b}a{color:#76203b}code{background:#f8e9ee;padding:2px 6px;border-radius:5px}li{margin:6px 0}</style></head>
<body><h1>SpeakUp AI — backend ishlayapti ✓</h1>
<p>Bu server sayt uchun ma’lumot beradi (API). Saytni ochish uchun frontend ishlab turgan bo‘lishi kerak:</p>
<p><a href="http://localhost:5180"><b>http://localhost:5180</b></a> — sayt (frontend\\Start-SpeakUp.cmd)</p>
<ul>
<li><a href="/api/v1/health/">/api/v1/health/</a> — server holati</li>
<li><a href="/api/v1/config/">/api/v1/config/</a> — sinov (sandbox) rejimlari</li>
<li><a href="/admin/">/admin/</a> — admin panel (<code>python manage.py createsuperuser</code>)</li>
</ul>
<p>Saytni ham shu manzilda (8010) ochish uchun: <code>cd frontend</code> → <code>npm run build</code>, keyin backendni qayta ishga tushiring.</p>
</body></html>"""


def spa(request, path: str = ''):
    """Serves the built frontend (frontend/dist/index.html) for app routes; a help page when it is not built."""
    index = settings.FRONTEND_DIST / 'index.html'
    if index.exists():
        response = FileResponse(open(index, 'rb'), content_type='text/html; charset=utf-8')
        response['Cache-Control'] = 'no-cache'
        return response
    if path:
        return HttpResponse(status=404)
    return HttpResponse(DEV_PAGE)
