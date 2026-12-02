from django.shortcuts import render
from rest_framework.decorators import api_view
from rest_framework.response import Response

from carepath.deployment.metrics import deployment_summary


def dashboard(request):
    return render(request, "carepath/deployment.html", {"summary": deployment_summary()})


@api_view(["GET"])
def summary_api(request):
    return Response(deployment_summary())
