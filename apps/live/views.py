from django.conf import settings
from django.db import IntegrityError
from rest_framework import serializers, status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.exceptions import ApiError
from apps.core.models import audit

from .models import Call, CallRating


class CallRatingView(APIView):
    """A rated call without an upheld report counts as a clean session; 10 clean sessions → T2."""

    class Input(serializers.Serializer):
        rating = serializers.IntegerField(min_value=1, max_value=5)

    def post(self, request, pk: str):
        data = self.Input(data=request.data)
        data.is_valid(raise_exception=True)
        user = request.user
        call = Call.objects.filter(id=pk).first()
        if not call or not call.has_member(user):
            raise ApiError(404, 'call_not_found')
        try:
            CallRating.objects.create(call=call, user=user, rating=data.validated_data['rating'])
        except IntegrityError as exc:
            raise ApiError(409, 'already_rated') from exc
        user.clean_sessions += 1
        if user.trust_level == 'T1' and user.clean_sessions >= settings.SPEAKUP['T2_CLEAN_SESSIONS']:
            user.trust_level = 'T2'
            audit(user, 'trust.t2', user.id)
        user.save(update_fields=['clean_sessions', 'trust_level'])
        audit(user, 'call.rated', call.id)
        return Response(status=status.HTTP_204_NO_CONTENT)
