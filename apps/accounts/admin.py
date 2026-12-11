from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin

from .models import AgeVerification, Consent, NotificationSettings, User


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    ordering = ('-created_at',)
    list_display = ('id', 'name', 'login', 'role', 'age_band', 'trust_level', 'cefr', 'onboarded', 'created_at')
    list_filter = ('role', 'age_band', 'trust_level', 'track', 'onboarded', 'is_staff')
    search_fields = ('id', 'name', 'login', 'email', 'phone')
    readonly_fields = ('id', 'created_at', 'last_login')
    fieldsets = (
        (None, {'fields': ('id', 'login', 'password', 'name', 'email', 'phone')}),
        ('Safety', {'fields': ('birth_year', 'age_band', 'age_verified_at', 'trust_level', 'clean_sessions', 'delete_at')}),
        ('Learning', {'fields': ('track', 'cefr', 'speaking_band', 'goals', 'interests', 'l1', 'ui_lang', 'daily_minutes', 'target_band', 'target_level', 'exam_date', 'country', 'timezone', 'onboarded')}),
        ('Access', {'fields': ('role', 'is_active', 'is_staff', 'is_superuser', 'groups', 'user_permissions', 'last_login', 'created_at')}),
    )
    add_fieldsets = ((None, {'classes': ('wide',), 'fields': ('login', 'name', 'role', 'password1', 'password2')}),)
    filter_horizontal = ('groups', 'user_permissions')


admin.site.register(Consent)
admin.site.register(NotificationSettings)
admin.site.register(AgeVerification)
admin.site.site_header = 'SpeakUp AI — admin'
