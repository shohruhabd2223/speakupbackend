from django.contrib import admin

from .models import Entitlement, Payment, UsageDay


@admin.register(Payment)
class PaymentAdmin(admin.ModelAdmin):
    list_display = ('id', 'user', 'plan', 'provider', 'amount', 'currency', 'status', 'created_at')
    list_filter = ('status', 'provider', 'plan')


@admin.register(Entitlement)
class EntitlementAdmin(admin.ModelAdmin):
    list_display = ('user', 'plan', 'provider', 'renews_at', 'cancel_at_period_end')
    list_filter = ('plan',)


admin.site.register(UsageDay)
