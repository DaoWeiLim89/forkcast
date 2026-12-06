"""
URL configuration for main project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/6.1/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.conf import settings
from django.urls import include, path, re_path
from django.views.static import serve
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""
from django.contrib import admin
from django.conf import settings
from django.urls import include, path, re_path
from django.views.static import serve
from users.views import survey
from dining import api as dining_api
from feedback import api as feedback_api
from giphy import api as giphy_api
from recommendations.views import index as recommendations
from plates import api as plates_api

urlpatterns = [
    path("api/dining/metadata/", dining_api.metadata),
    path("api/menus/", dining_api.menus),
    path("api/dishes/", dining_api.dishes),
    path("api/dishes/<int:pk>/", dining_api.dish_detail),
    path("api/dishes/<int:pk>/trend-vote/", feedback_api.trend_vote),
    path("api/reviews/", feedback_api.reviews),
    path("api/reviews/<int:pk>/", feedback_api.delete_review),
    path("api/suggestions/", feedback_api.suggestions),
    path("api/suggestions/<int:pk>/", feedback_api.suggestion_detail),
    path("api/suggestions/<int:pk>/vote/", feedback_api.vote),
    path("api/giphy/v1/<path:endpoint>", giphy_api.proxy),
    path("api/recommendations/", recommendations),
    path("api/plates/", plates_api.plates),
    path("api/plates/watchlist/", plates_api.watchlist),
    path("api/plates/analyze-photo/", plates_api.analyze_photo),
    path("api/plates/<int:pk>/", plates_api.plate_detail),
    path("api/plates/<int:pk>/save/", plates_api.save_plate),
    path("api/plates/<int:pk>/availability/", plates_api.plate_availability),
    # Uploaded photos. Served by Django (also with DEBUG off) so the Apache /app/api/ proxy covers them.
    re_path(r"^api/media/(?P<path>.*)$", serve, {"document_root": settings.MEDIA_ROOT}),
    path("api/survey/", survey, name="survey"),
    path("api/auth/", include("users.urls")),
    path("users/", include("users.urls")),
    path("dining/", include("dining.urls")),
    path("feedback/", include("feedback.urls")),
    path("recommendations/", include("recommendations.urls")),
    path('admin/', admin.site.urls),
]
