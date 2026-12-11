from rest_framework import serializers

from .models import Appeal, Block, ModerationCase, Restriction


def _blank_to_none(data: dict, keys) -> dict:
    for key in keys:
        if data.get(key) == '':
            data[key] = None
    return data


class AppealSerializer(serializers.ModelSerializer):
    case_number = serializers.CharField(source='case.number')

    class Meta:
        model = Appeal
        fields = ['id', 'case_number', 'text', 'status', 'created_at', 'due_at', 'decision_note']

    def to_representation(self, instance):
        return _blank_to_none(super().to_representation(instance), ['decision_note'])


class ReportSerializer(serializers.ModelSerializer):
    """`Report` for the person who filed it."""

    class Meta:
        model = ModerationCase
        fields = [
            'id', 'number', 'call_id', 'reported_id', 'reported_name', 'category', 'comment', 'level', 'status',
            'created_at', 'decision', 'decided_at', 'has_evidence', 'evidence_expires_at', 'source',
        ]

    def to_representation(self, instance):
        return _blank_to_none(super().to_representation(instance), ['call_id', 'comment', 'decision'])


class ModerationCaseSerializer(ReportSerializer):
    reporter_id = serializers.CharField(source='reporter.id', default=None)
    appeal = serializers.SerializerMethodField()

    class Meta(ReportSerializer.Meta):
        fields = ReportSerializer.Meta.fields + ['reporter_id', 'reporter_name', 'ai_signal', 'sla_due_at', 'audit_viewed', 'appeal']

    def get_appeal(self, case):
        appeal = case.appeals.first()
        return AppealSerializer(appeal).data if appeal else None

    def to_representation(self, instance):
        return _blank_to_none(super().to_representation(instance), ['ai_signal'])


class BlockSerializer(serializers.ModelSerializer):
    user_id = serializers.CharField(source='blocked_id')

    class Meta:
        model = Block
        fields = ['user_id', 'name', 'created_at']


class RestrictionSerializer(serializers.ModelSerializer):
    case_number = serializers.CharField(source='case.number', default=None)

    class Meta:
        model = Restriction
        fields = ['id', 'reason', 'scope', 'created_at', 'expires_at', 'case_number']
