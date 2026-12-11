from django.contrib import admin

from .models import Appeal, Block, ModerationCase, Restriction


@admin.register(ModerationCase)
class ModerationCaseAdmin(admin.ModelAdmin):
    list_display = ('number', 'level', 'category', 'status', 'reported_name', 'reporter_name', 'source', 'sla_due_at', 'decision')
    list_filter = ('level', 'status', 'category', 'source', 'decision')
    search_fields = ('number', 'reported_id', 'reported_name', 'reporter_name')


@admin.register(Appeal)
class AppealAdmin(admin.ModelAdmin):
    list_display = ('id', 'case', 'user', 'status', 'created_at', 'due_at')
    list_filter = ('status',)


admin.site.register(Block)
admin.site.register(Restriction)
