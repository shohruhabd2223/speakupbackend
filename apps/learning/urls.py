from django.urls import path

from . import progress_views, views

urlpatterns = [
    path('progress/', progress_views.ProgressView.as_view()),
    path('lessons/<str:key>/', views.LessonView.as_view()),
    path('attempts/', views.AttemptView.as_view()),
    path('placement/submit/', views.PlacementView.as_view()),
    path('ai-tutor/turns/', views.TutorTurnView.as_view()),
    path('pronunciation/score/', views.PronunciationView.as_view()),
    path('speech/transcribe/', views.SpeechTranscribeView.as_view()),
    path('writing/evaluate/', views.WritingEvaluateView.as_view()),
    path('mocks/', views.MockEvaluateView.as_view()),
    path('content/lessons/', views.ContentListView.as_view()),
    path('content/lessons/<str:pk>/review/', views.ContentReviewView.as_view()),
    path('admin/eval-runs/', views.EvalRunListView.as_view()),
    path('ai/reports/', views.AiErrorReportView.as_view()),
    path('admin/ai-reports/', views.AiErrorReportListView.as_view()),
]
