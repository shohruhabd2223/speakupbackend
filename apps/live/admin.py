from django.contrib import admin

from .models import Call, CallRating


@admin.register(Call)
class CallAdmin(admin.ModelAdmin):
    list_display = ('id', 'user_a', 'user_b', 'demo_partner', 'started_at', 'ended_at', 'end_reason')
    list_filter = ('end_reason',)


admin.site.register(CallRating)
