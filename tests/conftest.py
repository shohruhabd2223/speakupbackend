import pytest
from django.core.management import call_command
from rest_framework.test import APIClient


@pytest.fixture(autouse=True)
def _fast(settings):
    from django.core.cache import cache

    cache.clear()
    settings.SPEAKUP = {**settings.SPEAKUP, 'DEMO_PARTNER_WAIT_SECONDS': 0.2}
    settings.REST_FRAMEWORK = {**settings.REST_FRAMEWORK, 'DEFAULT_THROTTLE_CLASSES': []}


@pytest.fixture
def seeded(db):
    call_command('seed_demo')


def sign_in(client: APIClient, destination='+998901234567', channel='phone'):
    r = client.post('/api/v1/auth/otp/request/', {'destination': destination, 'channel': channel}, format='json')
    assert r.status_code == 201, r.content
    r = client.post('/api/v1/auth/otp/verify/', {'request_id': r.data['request_id'], 'code': r.data['dev_code']}, format='json')
    assert r.status_code == 200, r.content
    client.credentials(HTTP_AUTHORIZATION=f'Bearer {r.data["access"]}')
    return r.data


def onboard(client: APIClient, birth_year=1995, **extra):
    body = {'name': 'Akbar', 'birth_year': birth_year, 'goals': ['ielts'], 'interests': ['travel'], 'l1': 'uz', 'track': 'IELTS', 'daily_minutes': 20, 'onboarded': True, **extra}
    return client.put('/api/v1/profile/', body, format='json')


@pytest.fixture
def api(db):
    return APIClient(HTTP_ACCEPT_LANGUAGE='uz')


@pytest.fixture
def learner(api):
    session = sign_in(api)
    assert onboard(api).status_code == 200
    return session
