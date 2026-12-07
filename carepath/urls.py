from django.urls import path

from carepath import views

urlpatterns = [
    path("health", views.health, name="health"),
    path("workflows", views.workflow_collection, name="workflow-collection"),
    path("workflows/<uuid:workflow_id>", views.workflow_detail, name="workflow-detail"),
    path(
        "workflows/<uuid:workflow_id>/document",
        views.workflow_document,
        name="workflow-document",
    ),
    path(
        "workflows/<uuid:workflow_id>/resume",
        views.workflow_resume,
        name="workflow-resume",
    ),
]
