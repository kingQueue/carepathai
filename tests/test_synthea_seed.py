from io import StringIO

import pytest
from django.core.management import call_command

from carepath.fhir.synthea import DEMO_PATIENT_ID
from carepath.models import Medication, Observation, Patient


@pytest.mark.django_db
def test_seed_synthea_demo_cohort_is_idempotent():
    existing = Patient.objects.create(id="separate-record", is_synthetic=False)
    for _ in range(2):
        call_command("seed_synthetic", stdout=StringIO())
        assert Patient.objects.filter(is_synthetic=True).count() == 50
        assert Medication.objects.count() == 221
        assert Observation.objects.count() == 1261

    sample = Patient.objects.get(pk=DEMO_PATIENT_ID)
    assert sample.is_synthetic and sample.birth_date and sample.allergies
    assert sample.medications.count() == 11
    assert existing.pk == Patient.objects.get(pk=existing.pk, is_synthetic=False).pk
