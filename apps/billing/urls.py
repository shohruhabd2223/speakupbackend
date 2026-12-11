from django.urls import path

from . import views

urlpatterns = [
    path('plans/', views.PlanListView.as_view()),
    path('entitlements/', views.EntitlementsView.as_view()),
    path('payments/', views.PaymentsView.as_view()),
    path('subscriptions/cancel/', views.CancelView.as_view()),
    path('usage/ai-minutes/', views.AiMinutesUsageView.as_view()),
    path('usage/live-calls/', views.LiveCallUsageView.as_view()),
]
