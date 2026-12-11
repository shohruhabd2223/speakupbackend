from django.contrib import admin

from .models import AiErrorReport, AiReviewRecord, LearnerProgress, ContentItem, EvalRun, LessonAttempt, PlacementRecord, TutorTurnLog


@admin.register(ContentItem)
class ContentItemAdmin(admin.ModelAdmin):
    list_display = ('id', 'title', 'track', 'cefr', 'version', 'status', 'origin', 'approved_by')
    list_filter = ('status', 'origin', 'track', 'cefr')
    search_fields = ('title', 'body')


@admin.register(EvalRun)
class EvalRunAdmin(admin.ModelAdmin):
    list_display = ('id', 'model', 'set', 'passed', 'created_at')
    list_filter = ('passed',)


admin.site.register(LessonAttempt)
admin.site.register(PlacementRecord)
admin.site.register(AiReviewRecord)
admin.site.register(TutorTurnLog)


@admin.register(LearnerProgress)
class LearnerProgressAdmin(admin.ModelAdmin):
    list_display = ('user', 'version', 'updated_at')
    readonly_fields = ('user', 'version', 'updated_at')


@admin.register(AiErrorReport)
class AiErrorReportAdmin(admin.ModelAdmin):
    list_display = ('created_at', 'kind', 'source', 'model_version', 'status', 'user')
    list_filter = ('kind', 'status', 'source')
    search_fields = ('content', 'comment')
