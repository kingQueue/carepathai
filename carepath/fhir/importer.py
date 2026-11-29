from django.db import transaction

from carepath.domain.entities import DomainPatient
from carepath.fhir.converter import FHIRConverter
from carepath.fhir.validator import FHIRValidationError, FHIRValidator
from carepath.models import Appointment, Medication, Observation, Patient


def import_domain_patient(
    domain_patient: DomainPatient, *, update_existing: bool = True
) -> Patient:
    """Persist a clean DomainPatient into the database without leaking FHIR structures."""
    with transaction.atomic():
        patient, _ = Patient.objects.update_or_create(
            id=domain_patient.id,
            defaults={
                "given_name": domain_patient.given_name,
                "family_name": domain_patient.family_name,
                "birth_date": domain_patient.birth_date,
                "gender": domain_patient.gender,
                "contact_phone": domain_patient.contact_phone,
                "conditions": [c.display for c in domain_patient.conditions],
                "allergies": [a.substance for a in domain_patient.allergies],
                "is_synthetic": domain_patient.is_synthetic,
                "metadata": domain_patient.metadata,
            },
        )

        patient.medications.all().delete()
        patient.appointments.all().delete()
        patient.observations.all().delete()

        med_objs = [
            Medication(
                patient=patient,
                name=m.name,
                dosage=m.dosage,
                status=m.status,
                authored_on=m.authored_on,
                instructions=m.instructions,
            )
            for m in domain_patient.medications
        ]
        if med_objs:
            Medication.objects.bulk_create(med_objs)

        app_objs = [
            Appointment(
                patient=patient,
                specialty=a.specialty,
                starts_at=a.starts_at,
                status=a.status,
            )
            for a in domain_patient.appointments
        ]
        if app_objs:
            Appointment.objects.bulk_create(app_objs)

        obs_objs = [
            Observation(
                patient=patient,
                code=o.code,
                display_name=o.display_name,
                value=o.value,
                unit=o.unit,
                effective_date=o.effective_date,
                status=o.status,
            )
            for o in domain_patient.observations
        ]
        if obs_objs:
            Observation.objects.bulk_create(obs_objs)

        return patient


def ingest_fhir_payload(payload: dict, *, validate: bool = True) -> list[Patient]:
    """Validate, convert, and persist an external FHIR resource or Bundle."""
    validator = FHIRValidator()
    if validate:
        validator.validate_or_raise(payload)

    converter = FHIRConverter()
    resource_type = payload.get("resourceType")

    if resource_type == "Bundle":
        domain_patients = converter.convert_bundle(payload)
    elif resource_type == "Patient":
        domain_patient = converter.convert_patient_resource(payload)
        domain_patients = [domain_patient]
    else:
        raise FHIRValidationError(
            f"Cannot ingest root resource of type '{resource_type}'. "
            "Provide a Bundle or Patient resource."
        )

    saved_patients: list[Patient] = []
    for dp in domain_patients:
        saved_patients.append(import_domain_patient(dp))

    return saved_patients
