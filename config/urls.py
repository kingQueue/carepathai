from django.urls import include, path

from carepath.views import workflow_form

urlpatterns = [
    path("", workflow_form, name="home"),
    path("workflow", workflow_form, name="workflow-form"),
    path("api/v1/", include("carepath.urls")),
]
