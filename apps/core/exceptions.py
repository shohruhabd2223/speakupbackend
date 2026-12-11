"""RFC 7807 problem responses. The frontend translates `code` (errors.<code>)."""
from django.core.exceptions import PermissionDenied as DjangoPermissionDenied
from django.http import Http404
from rest_framework import exceptions, status
from rest_framework.response import Response
from rest_framework.views import exception_handler


class ApiError(exceptions.APIException):
    """Raise with a stable machine code: raise ApiError(403, 'age_mismatch')."""

    def __init__(self, status_code: int, code: str, detail: str | None = None):
        self.status_code = status_code
        self.code = code
        super().__init__(detail or code.replace('_', ' ').capitalize(), code)


_DEFAULT_CODES = {
    400: 'validation_error',
    401: 'not_authenticated',
    403: 'forbidden',
    404: 'not_found',
    405: 'method_not_allowed',
    409: 'conflict',
    413: 'too_large',
    415: 'unsupported_media_type',
    429: 'throttled',
}


def problem_exception_handler(exc, context):
    if isinstance(exc, Http404):
        exc = exceptions.NotFound()
    elif isinstance(exc, DjangoPermissionDenied):
        exc = exceptions.PermissionDenied()

    response = exception_handler(exc, context)
    if response is None:
        return None

    status_code = response.status_code
    if isinstance(exc, ApiError):
        code = exc.code
    elif isinstance(exc, (exceptions.NotAuthenticated, exceptions.AuthenticationFailed)):
        code = 'not_authenticated'
        status_code = status.HTTP_401_UNAUTHORIZED
    elif isinstance(exc, exceptions.ValidationError):
        code = 'validation_error'
    else:
        code = _DEFAULT_CODES.get(status_code, 'error')
        # simplejwt: token_not_valid etc.
        if isinstance(response.data, dict) and isinstance(response.data.get('code'), str):
            code = response.data['code'] if status_code != 401 else 'not_authenticated'

    body = {
        'type': f'https://speakup.uz/problems/{code}',
        'title': code.replace('_', ' ').capitalize(),
        'status': status_code,
        'code': code,
        'detail': _detail_text(exc, response.data),
    }
    if isinstance(exc, exceptions.ValidationError):
        body['errors'] = response.data
    return Response(body, status=status_code, headers=_keep_headers(response), content_type='application/problem+json')


def _detail_text(exc, data) -> str:
    detail = getattr(exc, 'detail', None)
    if isinstance(detail, str):
        return detail
    if isinstance(data, dict) and isinstance(data.get('detail'), str):
        return data['detail']
    return 'Request is not valid.'


def _keep_headers(response) -> dict:
    keep = {}
    for name in ('Retry-After', 'WWW-Authenticate'):
        if name in response:
            keep[name] = response[name]
    return keep
