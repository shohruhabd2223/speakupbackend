from django.contrib import admin
from django.urls import include, path, re_path

from apps.core import views as core

api_v1 = [
    path('health/', core.health),
    path('config/', core.ConfigView.as_view()),
    path('', include('apps.accounts.urls')),
    path('', include('apps.learning.urls')),
    path('', include('apps.safety.urls')),
    path('', include('apps.billing.urls')),
    path('', include('apps.live.urls')),
]

urlpatterns = [
    path('admin/', admin.site.urls),
    path('api/v1/', include(api_v1)),
    # Everything else is the single-page app (built frontend), or a help page in development.
    re_path(r'^(?!api/|admin/|static/|ws/)(?P<path>.*)$', core.spa),
]
