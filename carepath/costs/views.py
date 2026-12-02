from django.shortcuts import render
from rest_framework.decorators import api_view
from rest_framework.response import Response

from carepath.costs.metrics import cost_summary


def dashboard(request):
    return render(request, "carepath/cost_engineering.html", {"summary": cost_summary()})


@api_view(["GET"])
def summary_api(request):
    return Response(cost_summary())
