"""Read CarePath's bundled Synthea FHIR R4 bulk export."""

import json
from collections import defaultdict
from pathlib import Path

from carepath.domain.entities import DomainPatient
from carepath.fhir.converter import FHIRConverter
from carepath.fhir.validator import FHIRValidationError, FHIRValidator

DATA_FILENAME = "synthea_fhir_patients.ndjson"
DEMO_PATIENT_ID = "17dbab2b-d080-945a-9f89-f7d1dd916d79"


def load_patients(path: Path) -> list[DomainPatient]:
    patients = {}
    related = defaultdict(list)
    validator = FHIRValidator()
    with path.open(encoding="utf-8") as stream:
        for line_number, line in enumerate(stream, 1):
            if not line.strip():
                continue
            try:
                resource = json.loads(line)
                if not isinstance(resource, dict):
                    raise ValueError("Expected a FHIR resource object")
                resource_type = resource.get("resourceType")
                # Retained in the export for FHIR references. CarePath has no Encounter model.
                if resource_type == "Encounter":
                    continue
                if resource_type == "Bundle":
                    raise ValueError("Expected one FHIR resource per line")
                validator.validate_or_raise(resource)
                if resource_type == "Patient":
                    patient_id = resource["id"]
                    if patient_id in patients:
                        raise ValueError(f"Duplicate patient {patient_id}")
                    patients[patient_id] = resource
                else:
                    reference = resource.get("subject") or resource.get("patient")
                    if resource_type == "Appointment":
                        reference = next(
                            (
                                item["actor"]
                                for item in resource.get("participant", [])
                                if item.get("actor", {}).get("reference", "").startswith("Patient/")
                            ),
                            None,
                        )
                    target = (reference or {}).get("reference", "")
                    if not target.startswith("Patient/") or not target.removeprefix("Patient/"):
                        raise ValueError("Expected a relative Patient reference")
                    related[target.removeprefix("Patient/")].append(resource)
            except (ValueError, FHIRValidationError) as exc:
                raise ValueError(f"{path.name}:{line_number}: {exc}") from exc

    if not patients:
        raise ValueError(f"{path.name} has no Patient resources")
    if related.keys() - patients.keys():
        raise ValueError(f"{path.name} references patients outside the cohort")
    converter = FHIRConverter()
    return [
        converter.convert_patient_resource(patient, related[patient_id])
        for patient_id, patient in patients.items()
    ]
