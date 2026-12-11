from django.urls import path

from . import views

urlpatterns = [
    path('reports/', views.ReportsView.as_view()),
    path('blocks/', views.BlocksView.as_view()),
    path('blocks/<str:user_id>/', views.BlockDetailView.as_view()),
    path('restrictions/', views.RestrictionsView.as_view()),
    path('appeals/', views.AppealsView.as_view()),
    path('mod/queue/', views.ModQueueView.as_view()),
    path('mod/cases/<str:pk>/', views.ModCaseView.as_view()),
    path('mod/cases/<str:pk>/evidence/', views.ModEvidenceView.as_view()),
    path('mod/cases/<str:pk>/decision/', views.ModDecisionView.as_view()),
    path('admin/audit/', views.AuditView.as_view()),
]
