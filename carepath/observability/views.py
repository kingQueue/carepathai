from django.shortcuts import render
from rest_framework.decorators import api_view
from rest_framework.response import Response

from carepath.observability.metrics import dashboard_summary, trace_detail


def dashboard(request):
    return render(request, "carepath/observability.html")


@api_view(["GET"])
def summary_api(request):
    correlation_id = request.query_params.get("correlation_id")
    if correlation_id:
        return Response(trace_detail(correlation_id))
    return Response(dashboard_summary())
