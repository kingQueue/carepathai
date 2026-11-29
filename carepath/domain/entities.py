from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any


@dataclass(frozen=True)
class DomainCondition:
    """Internal domain representation of a patient medical condition."""

    code: str
    display: str
    clinical_status: str = "active"
    onset_date: str | None = None


@dataclass(frozen=True)
class DomainAllergy:
    """Internal domain representation of an allergy or intolerance."""

    substance: str
    criticality: str = "unable-to-assess"
    clinical_status: str = "active"
    reaction: str | None = None


@dataclass(frozen=True)
class DomainMedication:
    """Internal domain representation of a prescribed or active medication."""

    name: str
    dosage: str
    status: str = "active"
    authored_on: date | None = None
    instructions: str = ""


@dataclass(frozen=True)
class DomainObservation:
    """Internal domain representation of a clinical observation or lab vital."""

    code: str
    display_name: str
    value: str
    unit: str = ""
    effective_date: datetime | None = None
    status: str = "final"


@dataclass(frozen=True)
class DomainAppointment:
    """Internal domain representation of a scheduled or needed appointment."""

    specialty: str
    starts_at: datetime | None = None
    status: str = "needed"


@dataclass
class DomainPatient:
    """Clean internal domain object representing a patient.

    Shields downstream services, agents, and discharge planners from raw FHIR schemas.
    """

    id: str
    given_name: str = ""
    family_name: str = ""
    birth_date: date | None = None
    gender: str = ""
    contact_phone: str = ""
    conditions: list[DomainCondition] = field(default_factory=list)
    allergies: list[DomainAllergy] = field(default_factory=list)
    medications: list[DomainMedication] = field(default_factory=list)
    observations: list[DomainObservation] = field(default_factory=list)
    appointments: list[DomainAppointment] = field(default_factory=list)
    is_synthetic: bool = True
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def full_name(self) -> str:
        names = [n for n in (self.given_name, self.family_name) if n]
        return " ".join(names) if names else "Unknown Patient"

    @property
    def is_demographic_complete(self) -> bool:
        """Flags incomplete demographic records."""
        return bool(self.given_name and self.family_name and self.birth_date)

    @property
    def condition_summaries(self) -> list[str]:
        return [c.display or c.code for c in self.conditions]

    @property
    def allergy_substances(self) -> list[str]:
        return [a.substance for a in self.allergies]
