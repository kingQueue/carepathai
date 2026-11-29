from typing import Any

from carepath.fhir.converter import FHIRConverter
from carepath.fhir.validator import FHIRError, FHIRValidationError, FHIRValidator, ValidationResult

__all__ = [
    "FHIRConverter",
    "FHIRError",
    "FHIRValidationError",
    "FHIRValidator",
    "ValidationResult",
    "import_domain_patient",
    "ingest_fhir_payload",
]


def __getattr__(name: str) -> Any:
    if name in {"import_domain_patient", "ingest_fhir_payload"}:
        import carepath.fhir.importer as importer

        return getattr(importer, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
