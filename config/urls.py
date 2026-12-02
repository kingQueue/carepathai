from django.contrib import admin
from django.urls import include, path

from carepath.costs.views import dashboard as cost_dashboard
from carepath.deployment.views import dashboard as deployment_dashboard
from carepath.observability.views import dashboard as observability_dashboard
from carepath.views import generate_form, mcp_tools_page, search_view, workflow_form

urlpatterns = [
    path("admin/", admin.site.urls),
    path("search", search_view, name="root-search"),
    path("generate/form", generate_form, name="generate-form"),
    path("workflow", workflow_form, name="workflow-form"),
    path("mcp/tools", mcp_tools_page, name="mcp-tools-page"),
    path("observability", observability_dashboard, name="observability-dashboard"),
    path("cost-engineering", cost_dashboard, name="cost-engineering-dashboard"),
    path("deployment", deployment_dashboard, name="deployment-dashboard"),
    path("api/v1/", include("carepath.urls")),
]
