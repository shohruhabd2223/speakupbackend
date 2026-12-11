# SpeakUp AI — backend

Django 5.2 · Django REST Framework · SimpleJWT · Django Channels (Daphne). Ma’lumotlar bazasi: SQLite (standart) yoki PostgreSQL.

## Ishga tushirish

**Windows:** `Start-Backend.cmd` ni ikki marta bosing. U `.venv` yaratadi, paketlarni o‘rnatadi va `python manage.py dev` ni ishga tushiradi.

**PyCharm:** `backend` papkasini loyiha sifatida oching → interpreter: `.venv\Scripts\python.exe` → yuqoridagi ro‘yxatdan **Backend (dev)** ni tanlab ▶ bosing (sozlama `.run/` papkasida tayyor). Testlar uchun — **Backend tests**.

**Qo‘lda:**

```bash
python -m venv .venv
.venv\Scripts\activate            # Linux/macOS: source .venv/bin/activate
pip install -r requirements-dev.txt
python manage.py dev              # migrate + demo ma’lumotlar + tozalash + server (http://127.0.0.1:8010)
python -m pytest                  # 32 ta API, WebSocket va nutqni tanish testi
```

`dev` buyrug‘i har safar avval bazani yangilaydi — alohida `migrate` yozish shart emas.

Admin panel: `python manage.py createsuperuser` → `http://127.0.0.1:8010/admin/`.

`http://127.0.0.1:8010/` — backend holati va foydali havolalar. Frontend yig‘ilgan bo‘lsa (`frontend\Build.cmd`), sayt ham shu manzilda ochiladi.

## Production (bitta server)

```bash
cd frontend && npm run build            # frontend/dist
cd ../backend
set DJANGO_DEBUG=0                      # .env ga yozing: DJANGO_SECRET_KEY (50+ belgi), DJANGO_ALLOWED_HOSTS
python manage.py migrate
python manage.py collectstatic --noinput
daphne -b 0.0.0.0 -p 8000 config.asgi:application
```

Daphne HTTP va WebSocket’ni birga xizmat qiladi; sayt, API va `/ws/match/` bitta domenda. HTTPS’ni oldidagi Nginx/Caddy beradi (`X-Forwarded-Proto` sarlavhasi bilan). Har kuni: `python manage.py purge_expired` (o‘chirilgan akkauntlar, eskirgan dalil va OTP kodlar).

## Tuzilma

```
config/            settings, urls, asgi (HTTP + WebSocket); yig‘ilgan frontendni ham beradi
apps/core/         RFC 7807 xatolar, Idempotency-Key, audit jurnali, rollar, /config/, `dev` va `purge_expired` buyruqlari
apps/accounts/     OTP + JWT, profil, yosh tekshiruvi, roziliklar, bildirishnomalar
apps/learning/     darslar, daraja testi, AI suhbatdosh, talaffuz, writing/speaking baholash, AI xato xabarlari, o‘quv progressi (sinxron), kontent, eval
apps/safety/       shikoyatlar, bloklar, cheklovlar, apellyatsiyalar, moderatsiya
apps/billing/      tariflar, to‘lovlar, obuna, kunlik limitlar
apps/live/         /ws/match/ juftlash, qo‘ng‘iroqlar, baholash
```

Endpointlar: [`../docs/API.md`](../docs/API.md). Frontend `src/api/http.ts` shu endpointlarga ulanadi.

## Server tomonida bajariladigan TZ qoidalari

- 13 yoshdan kichik — ro‘yxatdan o‘tish to‘xtaydi, ma’lumot saqlanmaydi (AC-01); Teen — jonli suhbat yo‘q, sokin soatlar 22:00–07:00 (AC-02, AC-30).
- Ishonch darajalari: T0 → T1 (yosh tasdiqlandi) → T2 (10 ta toza suhbat). Video faqat ikkala tomon T2 bo‘lsa (BR-03).
- Bloklanganlar juftlanmaydi (BR-10); 10 daqiqada 10+ “keyingisi” → 5 daqiqa tanaffus (SR-02); kontakt yuborish bloklanadi va M2 ish ochiladi (AC-15).
- Shikoyat darajasi va SLA: M3 15 daq, M2 2 soat, M1 24 soat. Dalilni ochish va har bir qaror audit jurnaliga yoziladi.
- AI baholari doim oraliq + ishonch + “rasmiy emas” belgisi bilan (BR-08); insho yozib berish so‘rovi rad etiladi (AC-10).
- Bepul tarif: kuniga 15 AI daqiqa va 3 jonli suhbat — server hisoblaydi va cheklaydi.
- To‘lov, hisobot va obunani bekor qilishda `Idempotency-Key` — takroriy so‘rov ikki marta bajarilmaydi.
- O‘quv progressi (XP, ketma-ket kunlar, lug‘at, xatolar, writing, mock natijalari) serverda saqlanadi — boshqa qurilmadan kirsangiz ham hammasi joyida.

## Hozircha sinov (sandbox) rejimidagi qismlar

Bular `DJANGO_DEBUG=1` da avtomatik yoqiq, production’da o‘chiriladi va haqiqiy integratsiya ulanadi:

| Qism | Hozir | Production’da kerak |
| --- | --- | --- |
| SMS / e-mail OTP | kod javobda (`dev_code`) | Eskiz/Playmobile yoki SMTP (`OtpRequestView`) |
| Google / Apple | sinov akkaunti | ID tokenni tekshirish (`SocialView`) |
| OneID / hujjat | darhol tasdiqlanadi | OneID OAuth (`AgeStartView`, `AgeCompleteView`) |
| Payme / Click | darhol “to‘langan” | invoice + webhook (`PaymentsView`) |
| AI suhbatdosh va writing baholash | `.env` da `ANTHROPIC_API_KEY` bo‘lsa — haqiqiy til modeli; bo‘lmasa qoidaga asoslangan (`source: "demo"`). Model ishlamay qolsa avtomatik qoidaga o‘tadi | kalitni qo‘shish |
| Nutqni tanish (STT) | **Whisper serverda** (faster-whisper, CPU, `base.en`): AI suhbatdoshga ovozli javob, Speaking mock va savollar bankida ovozli javob baholanadi (ravonlik, so‘z boyligi, grammatika, talaffuz), talaffuz mashqi. Model birinchi ishga tushishda ~145 MB yuklanadi. Ishlamasa — brauzer STT | aniqroq model: `STT_MODEL=small.en`; fonema darajasidagi talaffuz modeli |
| Jonli suhbatda demo suhbatdosh | navbatda hech kim bo‘lmasa qo‘shiladi | `DEMO_PARTNERS=0` |
| Jonli suhbat (WebRTC) | ovoz + video (ikkalasi T2 va rozi bo‘lsa), mikrofon/kamera holati, gapirish indikatori, aloqa uzilsa avtomatik qayta ulanish | qattiq NAT tarmoqlari uchun TURN server (`RTC_ICE_SERVERS`) |

Bir nechta server jarayoni uchun `REDIS_URL` va umumiy navbat kerak (hozirgi juftlash navbati bitta jarayon xotirasida).
