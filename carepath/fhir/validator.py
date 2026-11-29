from dataclasses import asdict, dataclass
from datetime import date, datetime
from typing import Any


@dataclass
class FHIRError:
    path: str
    message: str
    code: str
    resource_type: str | None = None
    resource_id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class FHIRValidationError(Exception):
    """Raised when an external FHIR resource or bundle fails structural validation."""

    default_code = "fhir_validation_error"

    def __init__(self, message: str, errors: list[FHIRError] | None = None):
        super().__init__(message)
        self.message = message
        self.errors = errors or []

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": 400,
            "code": self.default_code,
            "message": self.message,
            "validation_errors": [err.to_dict() for err in self.errors],
        }


@dataclass
class ValidationResult:
    is_valid: bool
    errors: list[FHIRError]
    warnings: list[str]

    @property
    def error_dicts(self) -> list[dict[str, Any]]:
        return [err.to_dict() for err in self.errors]


def _parse_iso_date(
    value: Any, path: str, resource_type: str, resource_id: str | None
) -> FHIRError | None:
    if not isinstance(value, str):
        return FHIRError(
            path=path,
            message=f"Date must be a string in YYYY-MM-DD format, got {type(value).__name__}",
            code="invalid_date_type",
            resource_type=resource_type,
            resource_id=resource_id,
        )
    try:
        date.fromisoformat(value)
    except ValueError:
        return FHIRError(
            path=path,
            message=f"Date value '{value}' does not match ISO-8601 YYYY-MM-DD format",
            code="invalid_date_format",
            resource_type=resource_type,
            resource_id=resource_id,
        )
    return None


def _parse_iso_datetime(
    value: Any, path: str, resource_type: str, resource_id: str | None
) -> FHIRError | None:
    if not isinstance(value, str):
        return FHIRError(
            path=path,
            message=f"Datetime must be a string in ISO-8601 format, got {type(value).__name__}",
            code="invalid_datetime_type",
            resource_type=resource_type,
            resource_id=resource_id,
        )
    try:
        datetime.fromisoformat(value)
    except ValueError:
        return FHIRError(
            path=path,
            message=f"Datetime value '{value}' is not a valid ISO-8601 timestamp",
            code="invalid_datetime_format",
            resource_type=resource_type,
            resource_id=resource_id,
        )
    return None


class FHIRValidator:
    """Validates external FHIR-shaped payloads before internal conversion."""

    KNOWN_RESOURCE_TYPES = {
        "Patient",
        "Condition",
        "MedicationRequest",
        "AllergyIntolerance",
        "Observation",
        "Appointment",
        "Bundle",
    }

    def validate(self, payload: Any) -> ValidationResult:
        errors: list[FHIRError] = []
        warnings: list[str] = []

        if not isinstance(payload, dict):
            errors.append(
                FHIRError(
                    path="$",
                    message=f"Expected JSON object / dict, got {type(payload).__name__}",
                    code="malformed_payload",
                )
            )
            return ValidationResult(is_valid=False, errors=errors, warnings=warnings)

        resource_type = payload.get("resourceType")
        if not resource_type or not isinstance(resource_type, str):
            errors.append(
                FHIRError(
                    path="$.resourceType",
                    message="Missing or invalid required 'resourceType' string",
                    code="missing_resource_type",
                )
            )
            return ValidationResult(is_valid=False, errors=errors, warnings=warnings)

        if resource_type not in self.KNOWN_RESOURCE_TYPES:
            types_str = sorted(self.KNOWN_RESOURCE_TYPES)
            errors.append(
                FHIRError(
                    path="$.resourceType",
                    message=f"Unsupported resourceType '{resource_type}'. Supported: {types_str}",
                    code="unsupported_resource_type",
                    resource_type=resource_type,
                )
            )
            return ValidationResult(is_valid=False, errors=errors, warnings=warnings)

        if resource_type == "Bundle":
            self._validate_bundle(payload, errors, warnings)
        else:
            self._validate_single_resource(payload, "$", errors, warnings)

        return ValidationResult(is_valid=len(errors) == 0, errors=errors, warnings=warnings)

    def validate_or_raise(self, payload: Any) -> None:
        result = self.validate(payload)
        if not result.is_valid:
            summary = "; ".join(f"{e.path}: {e.message}" for e in result.errors[:3])
            if len(result.errors) > 3:
                summary += f" (...and {len(result.errors) - 3} more errors)"
            raise FHIRValidationError(
                message=f"FHIR resource validation failed: {summary}",
                errors=result.errors,
            )

    def _validate_bundle(
        self, bundle: dict[str, Any], errors: list[FHIRError], warnings: list[str]
    ) -> None:
        bundle_type = bundle.get("type")
        if bundle_type and not isinstance(bundle_type, str):
            errors.append(
                FHIRError(
                    path="$.type",
                    message="'type' in Bundle must be a string",
                    code="invalid_bundle_type",
                    resource_type="Bundle",
                )
            )

        entries = bundle.get("entry")
        if entries is None:
            warnings.append("Bundle has no 'entry' field")
            return
        if not isinstance(entries, list):
            errors.append(
                FHIRError(
                    path="$.entry",
                    message="Bundle 'entry' must be a list of resource wrappers",
                    code="invalid_bundle_entries",
                    resource_type="Bundle",
                )
            )
            return

        for idx, entry in enumerate(entries):
            path = f"$.entry[{idx}]"
            if not isinstance(entry, dict):
                errors.append(
                    FHIRError(
                        path=path,
                        message=f"Bundle entry at index {idx} must be a JSON object",
                        code="malformed_entry",
                        resource_type="Bundle",
                    )
                )
                continue
            resource = entry.get("resource")
            if not resource or not isinstance(resource, dict):
                errors.append(
                    FHIRError(
                        path=f"{path}.resource",
                        message="Missing or invalid 'resource' in bundle entry",
                        code="missing_entry_resource",
                        resource_type="Bundle",
                    )
                )
                continue
            self._validate_single_resource(resource, f"{path}.resource", errors, warnings)

    def _validate_single_resource(
        self, resource: dict[str, Any], path: str, errors: list[FHIRError], warnings: list[str]
    ) -> None:
        r_type = resource.get("resourceType")
        r_id = resource.get("id")

        if not r_id or not isinstance(r_id, str):
            errors.append(
                FHIRError(
                    path=f"{path}.id",
                    message="Missing or empty required string 'id' on FHIR resource",
                    code="missing_id",
                    resource_type=r_type,
                )
            )

        if r_type == "Patient":
            self._validate_patient(resource, path, errors, warnings)
        elif r_type == "Condition":
            self._validate_condition(resource, path, errors, warnings)
        elif r_type == "MedicationRequest":
            self._validate_medication_request(resource, path, errors, warnings)
        elif r_type == "AllergyIntolerance":
            self._validate_allergy_intolerance(resource, path, errors, warnings)
        elif r_type == "Observation":
            self._validate_observation(resource, path, errors, warnings)
        elif r_type == "Appointment":
            self._validate_appointment(resource, path, errors, warnings)

    def _validate_patient(
        self, resource: dict[str, Any], path: str, errors: list[FHIRError], warnings: list[str]
    ) -> None:
        r_id = resource.get("id")
        # birthDate validation
        if "birthDate" in resource and resource["birthDate"] is not None:
            err = _parse_iso_date(resource["birthDate"], f"{path}.birthDate", "Patient", r_id)
            if err:
                errors.append(err)

        # name validation
        if "name" in resource and resource["name"] is not None:
            names = resource["name"]
            if not isinstance(names, list):
                errors.append(
                    FHIRError(
                        path=f"{path}.name",
                        message="'name' must be an array of HumanName objects",
                        code="invalid_name_type",
                        resource_type="Patient",
                        resource_id=r_id,
                    )
                )
            else:
                for idx, n in enumerate(names):
                    if not isinstance(n, dict):
                        errors.append(
                            FHIRError(
                                path=f"{path}.name[{idx}]",
                                message="HumanName item must be an object",
                                code="malformed_human_name",
                                resource_type="Patient",
                                resource_id=r_id,
                            )
                        )

        # gender validation
        if "gender" in resource and resource["gender"] is not None:
            gender = resource["gender"]
            if not isinstance(gender, str) or gender.lower() not in {
                "male",
                "female",
                "other",
                "unknown",
            }:
                warnings.append(f"Non-standard gender code '{gender}' in Patient {r_id}")

        # telecom validation
        if "telecom" in resource and resource["telecom"] is not None:
            if not isinstance(resource["telecom"], list):
                errors.append(
                    FHIRError(
                        path=f"{path}.telecom",
                        message="'telecom' must be an array of ContactPoint objects",
                        code="invalid_telecom_type",
                        resource_type="Patient",
                        resource_id=r_id,
                    )
                )

    def _validate_condition(
        self, resource: dict[str, Any], path: str, errors: list[FHIRError], warnings: list[str]
    ) -> None:
        r_id = resource.get("id")
        subject = resource.get("subject")
        if not subject or not isinstance(subject, dict) or not subject.get("reference"):
            errors.append(
                FHIRError(
                    path=f"{path}.subject.reference",
                    message="Condition must specify subject.reference (e.g. 'Patient/<id>')",
                    code="missing_subject_reference",
                    resource_type="Condition",
                    resource_id=r_id,
                )
            )
        code = resource.get("code")
        if (
            not code
            or not isinstance(code, dict)
            or (not code.get("text") and not code.get("coding"))
        ):
            errors.append(
                FHIRError(
                    path=f"{path}.code",
                    message="Condition must contain code.text or code.coding",
                    code="missing_code",
                    resource_type="Condition",
                    resource_id=r_id,
                )
            )

    def _validate_medication_request(
        self, resource: dict[str, Any], path: str, errors: list[FHIRError], warnings: list[str]
    ) -> None:
        r_id = resource.get("id")
        subject = resource.get("subject")
        if not subject or not isinstance(subject, dict) or not subject.get("reference"):
            errors.append(
                FHIRError(
                    path=f"{path}.subject.reference",
                    message="MedicationRequest must specify subject.reference",
                    code="missing_subject_reference",
                    resource_type="MedicationRequest",
                    resource_id=r_id,
                )
            )
        has_code = "medicationCodeableConcept" in resource and isinstance(
            resource["medicationCodeableConcept"], dict
        )
        has_ref = "medicationReference" in resource and isinstance(
            resource["medicationReference"], dict
        )
        if not has_code and not has_ref:
            errors.append(
                FHIRError(
                    path=f"{path}.medicationCodeableConcept",
                    message="MedicationRequest must specify medicationCodeableConcept or reference",
                    code="missing_medication",
                    resource_type="MedicationRequest",
                    resource_id=r_id,
                )
            )
        if "authoredOn" in resource and resource["authoredOn"] is not None:
            err = _parse_iso_date(
                resource["authoredOn"], f"{path}.authoredOn", "MedicationRequest", r_id
            )
            if err:
                # also try datetime
                dt_err = _parse_iso_datetime(
                    resource["authoredOn"], f"{path}.authoredOn", "MedicationRequest", r_id
                )
                if dt_err:
                    errors.append(err)

    def _validate_allergy_intolerance(
        self, resource: dict[str, Any], path: str, errors: list[FHIRError], warnings: list[str]
    ) -> None:
        r_id = resource.get("id")
        patient_ref = resource.get("patient") or resource.get("subject")
        if not patient_ref or not isinstance(patient_ref, dict) or not patient_ref.get("reference"):
            errors.append(
                FHIRError(
                    path=f"{path}.patient.reference",
                    message="AllergyIntolerance must specify patient or subject reference",
                    code="missing_patient_reference",
                    resource_type="AllergyIntolerance",
                    resource_id=r_id,
                )
            )
        code = resource.get("code")
        if (
            not code
            or not isinstance(code, dict)
            or (not code.get("text") and not code.get("coding"))
        ):
            errors.append(
                FHIRError(
                    path=f"{path}.code",
                    message="AllergyIntolerance must specify allergen code.text or code.coding",
                    code="missing_code",
                    resource_type="AllergyIntolerance",
                    resource_id=r_id,
                )
            )

    def _validate_observation(
        self, resource: dict[str, Any], path: str, errors: list[FHIRError], warnings: list[str]
    ) -> None:
        r_id = resource.get("id")
        subject = resource.get("subject")
        if not subject or not isinstance(subject, dict) or not subject.get("reference"):
            errors.append(
                FHIRError(
                    path=f"{path}.subject.reference",
                    message="Observation must specify subject.reference",
                    code="missing_subject_reference",
                    resource_type="Observation",
                    resource_id=r_id,
                )
            )
        code = resource.get("code")
        if (
            not code
            or not isinstance(code, dict)
            or (not code.get("text") and not code.get("coding"))
        ):
            errors.append(
                FHIRError(
                    path=f"{path}.code",
                    message="Observation must specify code.text or code.coding",
                    code="missing_code",
                    resource_type="Observation",
                    resource_id=r_id,
                )
            )
        if "effectiveDateTime" in resource and resource["effectiveDateTime"] is not None:
            err = _parse_iso_datetime(
                resource["effectiveDateTime"], f"{path}.effectiveDateTime", "Observation", r_id
            )
            if err:
                d_err = _parse_iso_date(
                    resource["effectiveDateTime"], f"{path}.effectiveDateTime", "Observation", r_id
                )
                if d_err:
                    errors.append(err)

    def _validate_appointment(
        self, resource: dict[str, Any], path: str, errors: list[FHIRError], warnings: list[str]
    ) -> None:
        r_id = resource.get("id")
        participants = resource.get("participant")
        if not participants or not isinstance(participants, list):
            errors.append(
                FHIRError(
                    path=f"{path}.participant",
                    message="Appointment must specify at least one participant array",
                    code="missing_participant",
                    resource_type="Appointment",
                    resource_id=r_id,
                )
            )
        if "start" in resource and resource["start"] is not None:
            err = _parse_iso_datetime(resource["start"], f"{path}.start", "Appointment", r_id)
            if err:
                errors.append(err)
