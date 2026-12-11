from django.urls import path

from . import views

urlpatterns = [
    path('calls/<str:pk>/rating/', views.CallRatingView.as_view()),
]
