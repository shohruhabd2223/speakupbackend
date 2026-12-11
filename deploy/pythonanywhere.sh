#!/bin/bash
# SpeakUp AI backend — PythonAnywhere'ga o'rnatish (Bash konsolida bir marta, yangilashda ham shu):
#   git clone https://github.com/shohruhabd2223/speakupbackend ~/speakupbackend
#   bash ~/speakupbackend/deploy/pythonanywhere.sh
# Oldin: Web bo'limida "Manual configuration" (Python 3.10+) bilan veb-ilova yaratilgan bo'lsin.
# Natija: https://<username>.pythonanywhere.com/api/v1/ — API, /admin/ — admin panel.
# Eslatma: PythonAnywhere WebSocket'ni qo'llamaydi, shuning uchun jonli suhbat (/ws/match/) bu serverda ishlamaydi.
set -e
APP="$(cd "$(dirname "$0")/.." && pwd)"
VENV="$HOME/.virtualenvs/speakup"
HOST="$USER.pythonanywhere.com"
FRONTEND_ORIGIN="${FRONTEND_ORIGIN:-https://shohruhabd2223.github.io}"
PY=$(command -v python3.13 || command -v python3.12 || command -v python3.11 || command -v python3.10 || command -v python3)
cd "$APP"

echo "1/5 Virtual muhit ($PY)…"
[ -x "$VENV/bin/python" ] || "$PY" -m venv "$VENV"
"$VENV/bin/pip" install -q --upgrade pip
# Nutqni tanish modeli (faster-whisper) bepul tarif diskiga sig'maydi: brauzerning o'z tanish tizimi ishlatiladi
grep -v "faster-whisper" requirements.txt > /tmp/speakup-requirements.txt
"$VENV/bin/pip" install -q -r /tmp/speakup-requirements.txt

echo "2/5 .env…"
if [ ! -f .env ]; then
  KEY=$("$VENV/bin/python" -c "import secrets;print(secrets.token_urlsafe(50))")
  cat > .env <<ENV
DJANGO_DEBUG=0
DJANGO_SECRET_KEY=$KEY
DJANGO_ALLOWED_HOSTS=$HOST
DJANGO_TIME_ZONE=Asia/Tashkent
# HTTPS'ni PythonAnywhere'ning o'zi beradi (Web → Force HTTPS)
SECURE_SSL_REDIRECT=0
CORS_ALLOWED_ORIGINS=$FRONTEND_ORIGIN
CSRF_TRUSTED_ORIGINS=$FRONTEND_ORIGIN,https://$HOST
# Taqdimot uchun sinov rejimi: SMS kodi ekranda, OneID va to'lov darhol tasdiqlanadi.
# Haqiqiy foydalanishda hammasini 0 qiling va haqiqiy kalitlarni ulang.
OTP_DEV_CODE=1
SOCIAL_SANDBOX=1
AGE_VERIFICATION_SANDBOX=1
PAYMENTS_SANDBOX=1
DEMO_PARTNERS=1
ALLOW_ROLE_SWITCH=1
STT_ENABLED=0
ENV
fi

echo "3/5 Baza…"
"$VENV/bin/python" manage.py migrate --noinput
"$VENV/bin/python" manage.py seed_demo
"$VENV/bin/python" manage.py purge_expired || true

echo "4/5 Statik fayllar…"
"$VENV/bin/python" manage.py collectstatic --noinput -v0

echo "5/5 WSGI…"
WSGI="/var/www/${USER}_pythonanywhere_com_wsgi.py"
cat > "$WSGI" <<PYEOF
import os, sys
path = "$APP"
if path not in sys.path:
    sys.path.insert(0, path)
os.chdir(path)
os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings"
from django.core.wsgi import get_wsgi_application
application = get_wsgi_application()
PYEOF
touch "$WSGI"
echo ""
echo "Tayyor: https://$HOST/api/v1/health/"
echo "Web bo'limida Virtualenv maydoniga yozing: $VENV  — so'ng Reload tugmasini bosing."
