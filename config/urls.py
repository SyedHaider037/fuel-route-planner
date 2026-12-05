from django.urls import include, path

from fuel.views import map_page

urlpatterns = [
    path("", map_page, name="map"),
    path("api/", include("fuel.urls")),
]
