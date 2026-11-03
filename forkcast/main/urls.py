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
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""
from django.contrib import admin
from django.urls import include, path
from users.views import survey
from dining import api as dining_api
from feedback import api as feedback_api
from recommendations.views import index as recommendations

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
    path("api/recommendations/", recommendations),
    path("api/survey/", survey, name="survey"),
    path("api/auth/", include("users.urls")),
    path("users/", include("users.urls")),
    path("dining/", include("dining.urls")),
    path("feedback/", include("feedback.urls")),
    path("recommendations/", include("recommendations.urls")),
    path('admin/', admin.site.urls),
]
