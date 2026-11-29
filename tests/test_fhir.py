import pytest

from carepath.domain.entities import DomainPatient
from carepath.fhir.converter import FHIRConverter
from carepath.fhir.importer import ingest_fhir_payload
from carepath.fhir.synthetic_data import (
    generate_synthetic_cohort_fhir,
    get_malformed_bundle_payload,
    get_malformed_patient_payload,
)
from carepath.fhir.validator import FHIRValidationError, FHIRValidator
from carepath.models import Medication, Patient


def test_fhir_validator_on_synthetic_cohort():
    bundles = generate_synthetic_cohort_fhir()
    assert len(bundles) >= 50
    validator = FHIRValidator()
    for bundle in bundles:
        result = validator.validate(bundle)
        assert result.is_valid, f"Bundle failed validation: {[e.to_dict() for e in result.errors]}"


def test_fhir_converter_anti_corruption_layer():
    bundles = generate_synthetic_cohort_fhir()
    converter = FHIRConverter()
    domain_patients = []
    for b in bundles:
        domain_patients.extend(converter.convert_bundle(b))

    assert len(domain_patients) >= 50
    for dp in domain_patients:
        assert isinstance(dp, DomainPatient)
        # Ensure external FHIR schemas (e.g. coding systems) did not leak into domain types
        for m in dp.medications:
            assert isinstance(m.name, str)
            assert isinstance(m.dosage, str)
            assert not isinstance(m.name, dict)
        for c in dp.conditions:
            assert isinstance(c.display, str)
            assert not isinstance(c.display, dict)
        for a in dp.allergies:
            assert isinstance(a.substance, str)


def test_edge_case_medication_allergy_conflict():
    converter = FHIRConverter()
    bundles = generate_synthetic_cohort_fhir()
    p45_bundle = next(b for b in bundles if "synthetic-045-allergy-conflict" in b["id"])
    dp = converter.convert_bundle(p45_bundle)[0]

    assert dp.id == "synthetic-045-allergy-conflict"
    allergy_substances = dp.allergy_substances
    med_names = [m.name for m in dp.medications if m.status == "active"]

    assert "Penicillin" in allergy_substances
    assert any("Amoxicillin" in m for m in med_names)


def test_edge_case_missing_followup():
    converter = FHIRConverter()
    bundles = generate_synthetic_cohort_fhir()
    p46_bundle = next(b for b in bundles if "synthetic-046-missing-followup" in b["id"])
    dp = converter.convert_bundle(p46_bundle)[0]

    assert dp.id == "synthetic-046-missing-followup"
    # No active/booked appointment
    active_apps = [a for a in dp.appointments if a.status in {"booked", "needed"}]
    assert len(active_apps) == 0
    # Patient has decompensated heart failure
    assert any("Heart Failure" in c.display for c in dp.conditions)


def test_edge_case_conflicting_medications():
    converter = FHIRConverter()
    bundles = generate_synthetic_cohort_fhir()
    p47_bundle = next(b for b in bundles if "synthetic-047-med-conflict" in b["id"])
    dp = converter.convert_bundle(p47_bundle)[0]

    assert dp.id == "synthetic-047-med-conflict"
    lisinopril_meds = [m for m in dp.medications if "Lisinopril" in m.name and m.status == "active"]
    assert len(lisinopril_meds) == 2
    dosages = {m.dosage for m in lisinopril_meds}
    assert "10 mg oral tablet daily in morning" in dosages
    assert "20 mg oral tablet daily in morning" in dosages


def test_edge_case_incomplete_demographics():
    converter = FHIRConverter()
    bundles = generate_synthetic_cohort_fhir()
    p48_bundle = next(b for b in bundles if "synthetic-048-incomplete-demographics" in b["id"])
    dp = converter.convert_bundle(p48_bundle)[0]

    assert dp.id == "synthetic-048-incomplete-demographics"
    assert dp.birth_date is None
    assert dp.family_name == ""
    assert dp.contact_phone == ""
    assert dp.is_demographic_complete is False


def test_edge_case_recently_changed_prescription():
    converter = FHIRConverter()
    bundles = generate_synthetic_cohort_fhir()
    p49_bundle = next(b for b in bundles if "synthetic-049-recent-change" in b["id"])
    dp = converter.convert_bundle(p49_bundle)[0]

    assert dp.id == "synthetic-049-recent-change"
    stopped = [m for m in dp.medications if m.status == "stopped"]
    active = [m for m in dp.medications if m.status == "active"]
    assert any("Metformin" in m.name for m in stopped)
    assert any("Insulin Glargine" in m.name for m in active)


def test_edge_case_duplicate_records():
    converter = FHIRConverter()
    bundles = generate_synthetic_cohort_fhir()
    p50a = next(b for b in bundles if "synthetic-050-duplicate-a" in b["id"])
    p50b = next(b for b in bundles if "synthetic-050-duplicate-b" in b["id"])
    dp_a = converter.convert_bundle(p50a)[0]
    dp_b = converter.convert_bundle(p50b)[0]

    assert dp_a.full_name == dp_b.full_name == "Eleanor Vance"
    assert dp_a.birth_date == dp_b.birth_date
    assert dp_a.contact_phone == dp_b.contact_phone
    assert dp_a.id != dp_b.id


# =========================================================================
# Challenge: Malformed patient record handling
# =========================================================================


def test_malformed_patient_record_validation_error_without_crash():
    """Challenge: Verify that a malformed patient record produces informative

    validation errors and does not crash the service.
    """
    malformed_patient = get_malformed_patient_payload()
    validator = FHIRValidator()
    result = validator.validate(malformed_patient)

    assert result.is_valid is False
    assert len(result.errors) > 0

    error_codes = {err.code for err in result.errors}
    assert "missing_id" in error_codes
    assert "invalid_date_format" in error_codes
    assert "invalid_name_type" in error_codes
    assert "invalid_telecom_type" in error_codes

    # Raising validate_or_raise generates a structured FHIRValidationError
    with pytest.raises(FHIRValidationError) as exc_info:
        validator.validate_or_raise(malformed_patient)

    exc_dict = exc_info.value.to_dict()
    assert exc_dict["status"] == 400
    assert exc_dict["code"] == "fhir_validation_error"
    assert len(exc_dict["validation_errors"]) >= 4


def test_malformed_bundle_validation_error():
    malformed_bundle = get_malformed_bundle_payload()
    validator = FHIRValidator()
    result = validator.validate(malformed_bundle)

    assert result.is_valid is False
    error_paths = [err.path for err in result.errors]
    assert any("birthDate" in p for p in error_paths)
    assert any("subject.reference" in p or "medicationCodeableConcept" in p for p in error_paths)


@pytest.mark.django_db
def test_ingest_malformed_patient_raises_without_crashing_db():
    malformed = get_malformed_patient_payload()
    with pytest.raises(FHIRValidationError) as exc_info:
        ingest_fhir_payload(malformed, validate=True)

    assert "FHIR resource validation failed" in str(exc_info.value)
    # DB remains unpolluted
    assert not Patient.objects.filter(id="").exists()


@pytest.mark.django_db
def test_ingest_valid_bundle():
    bundles = generate_synthetic_cohort_fhir()
    patients = ingest_fhir_payload(bundles[0], validate=True)
    assert len(patients) == 1
    assert Patient.objects.filter(pk=patients[0].id).exists()
    assert Medication.objects.filter(patient=patients[0]).count() >= 1
