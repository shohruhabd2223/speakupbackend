from django.urls import path
from rest_framework_simplejwt.views import TokenRefreshView

from . import views

urlpatterns = [
    path('auth/otp/request/', views.OtpRequestView.as_view()),
    path('auth/otp/verify/', views.OtpVerifyView.as_view()),
    path('auth/social/', views.SocialView.as_view()),
    path('auth/token/refresh/', TokenRefreshView.as_view()),
    path('auth/logout/', views.LogoutView.as_view()),
    path('profile/', views.ProfileView.as_view()),
    path('dev/role/', views.DevRoleView.as_view()),
    path('dev/trust/', views.DevTrustView.as_view()),
    path('age-verification/start/', views.AgeStartView.as_view()),
    path('age-verification/<str:pk>/', views.AgeCompleteView.as_view()),
    path('consents/', views.ConsentListView.as_view()),
    path('consents/<str:type_>/', views.ConsentDetailView.as_view()),
    path('notifications/settings/', views.NotificationSettingsView.as_view()),
]
