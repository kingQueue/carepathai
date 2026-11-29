from django.contrib import admin

from carepath.models import Appointment, DischargePlan, Medication, Patient, WorkflowRun

admin.site.register(Patient)
admin.site.register(Medication)
admin.site.register(Appointment)
admin.site.register(DischargePlan)
admin.site.register(WorkflowRun)
