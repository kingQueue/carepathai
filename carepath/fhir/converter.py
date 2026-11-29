from datetime import date, datetime
from typing import Any

from carepath.domain.entities import (
    DomainAllergy,
    DomainAppointment,
    DomainCondition,
    DomainMedication,
    DomainObservation,
    DomainPatient,
)


def _safe_date(val: Any) -> date | None:
    if not val or not isinstance(val, str):
        return None
    try:
        # Support YYYY-MM-DD or ISO timestamp
        return date.fromisoformat(val[:10])
    except (ValueError, TypeError):
        return None


def _safe_datetime(val: Any) -> datetime | None:
    if not val or not isinstance(val, str):
        return None
    try:
        dt = datetime.fromisoformat(val.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            from django.utils import timezone

            return timezone.make_aware(dt)
        return dt
    except (ValueError, TypeError):
        return None


def _extract_reference_id(ref_val: Any) -> str | None:
    """Extract patient ID from reference string like 'Patient/123' or dict."""
    if isinstance(ref_val, dict):
        ref_val = ref_val.get("reference", "")
    if isinstance(ref_val, str):
        parts = ref_val.split("/")
        return parts[-1].strip() if parts else None
    return None


class FHIRConverter:
    """Anti-Corruption Layer (ACL): Translates FHIR resources into internal domain objects."""

    def convert_patient_resource(
        self,
        patient_res: dict[str, Any],
        related_resources: list[dict[str, Any]] | None = None,
    ) -> DomainPatient:
        """Convert a single FHIR Patient and its related resources into a DomainPatient."""
        p_id = str(patient_res.get("id", "")).strip()

        # Demographics
        given_name = ""
        family_name = ""
        names = patient_res.get("name", [])
        if isinstance(names, list) and names:
            official_name = names[0]
            if isinstance(official_name, dict):
                given = official_name.get("given", [])
                if isinstance(given, list) and given:
                    given_name = str(given[0]).strip()
                elif isinstance(given, str):
                    given_name = given.strip()
                family = official_name.get("family", "")
                if isinstance(family, str):
                    family_name = family.strip()

        birth_date = _safe_date(patient_res.get("birthDate"))
        gender = str(patient_res.get("gender", "")).strip()

        # Contact
        contact_phone = ""
        telecoms = patient_res.get("telecom", [])
        if isinstance(telecoms, list):
            for t in telecoms:
                if isinstance(t, dict) and t.get("system") == "phone":
                    contact_phone = str(t.get("value", "")).strip()
                    break

        # Metadata / extensions
        metadata: dict[str, Any] = {}
        if "extension" in patient_res and isinstance(patient_res["extension"], list):
            for ext in patient_res["extension"]:
                if isinstance(ext, dict) and "url" in ext:
                    metadata[ext["url"]] = (
                        ext.get("valueString") or ext.get("valueBoolean") or ext.get("valueCode")
                    )

        conditions: list[DomainCondition] = []
        allergies: list[DomainAllergy] = []
        medications: list[DomainMedication] = []
        observations: list[DomainObservation] = []
        appointments: list[DomainAppointment] = []

        for res in related_resources or []:
            if not isinstance(res, dict):
                continue
            r_type = res.get("resourceType")

            if r_type == "Condition":
                c = self.convert_condition(res)
                if c:
                    conditions.append(c)
            elif r_type == "AllergyIntolerance":
                a = self.convert_allergy(res)
                if a:
                    allergies.append(a)
            elif r_type == "MedicationRequest":
                m = self.convert_medication_request(res)
                if m:
                    medications.append(m)
            elif r_type == "Observation":
                o = self.convert_observation(res)
                if o:
                    observations.append(o)
            elif r_type == "Appointment":
                app = self.convert_appointment(res)
                if app:
                    appointments.append(app)

        return DomainPatient(
            id=p_id,
            given_name=given_name,
            family_name=family_name,
            birth_date=birth_date,
            gender=gender,
            contact_phone=contact_phone,
            conditions=conditions,
            allergies=allergies,
            medications=medications,
            observations=observations,
            appointments=appointments,
            is_synthetic=True,
            metadata=metadata,
        )

    def convert_condition(self, res: dict[str, Any]) -> DomainCondition | None:
        code_obj = res.get("code") or {}
        text = code_obj.get("text", "")
        code_val = ""
        codings = code_obj.get("coding", [])
        if isinstance(codings, list) and codings:
            first_coding = codings[0]
            if isinstance(first_coding, dict):
                code_val = first_coding.get("code", "")
                if not text:
                    text = first_coding.get("display", "")

        display = text or code_val or "Unknown Condition"
        code = code_val or text or "unknown"

        clinical_status = "active"
        cs_obj = res.get("clinicalStatus")
        if isinstance(cs_obj, dict):
            cs_codings = cs_obj.get("coding", [])
            if isinstance(cs_codings, list) and cs_codings:
                clinical_status = cs_codings[0].get("code", "active")
        elif isinstance(cs_obj, str):
            clinical_status = cs_obj

        onset = res.get("onsetDateTime") or res.get("onsetString")
        return DomainCondition(
            code=str(code),
            display=str(display),
            clinical_status=str(clinical_status),
            onset_date=str(onset) if onset else None,
        )

    def convert_allergy(self, res: dict[str, Any]) -> DomainAllergy | None:
        code_obj = res.get("code") or {}
        substance = code_obj.get("text", "")
        codings = code_obj.get("coding", [])
        if not substance and isinstance(codings, list) and codings:
            first_coding = codings[0]
            if isinstance(first_coding, dict):
                substance = first_coding.get("display") or first_coding.get("code", "")

        if not substance:
            substance = "Unspecified Allergen"

        criticality = str(res.get("criticality", "unable-to-assess"))
        clinical_status = "active"
        cs_obj = res.get("clinicalStatus")
        if isinstance(cs_obj, dict):
            cs_codings = cs_obj.get("coding", [])
            if isinstance(cs_codings, list) and cs_codings:
                clinical_status = cs_codings[0].get("code", "active")

        reaction_str = None
        reactions = res.get("reaction", [])
        if isinstance(reactions, list) and reactions:
            r0 = reactions[0]
            if isinstance(r0, dict):
                manifestations = r0.get("manifestation", [])
                if isinstance(manifestations, list) and manifestations:
                    m0 = manifestations[0]
                    if isinstance(m0, dict):
                        reaction_str = m0.get("text") or (m0.get("coding", [{}])[0].get("display"))

        return DomainAllergy(
            substance=str(substance),
            criticality=criticality,
            clinical_status=clinical_status,
            reaction=reaction_str,
        )

    def convert_medication_request(self, res: dict[str, Any]) -> DomainMedication | None:
        med_obj = res.get("medicationCodeableConcept") or {}
        name = med_obj.get("text", "")
        codings = med_obj.get("coding", [])
        if not name and isinstance(codings, list) and codings:
            first = codings[0]
            if isinstance(first, dict):
                name = first.get("display") or first.get("code", "")

        if not name:
            ref = res.get("medicationReference", {})
            name = ref.get("display", "Unknown Medication")

        dosage = "As directed"
        instructions = ""
        dosage_list = res.get("dosageInstruction", [])
        if isinstance(dosage_list, list) and dosage_list:
            d0 = dosage_list[0]
            if isinstance(d0, dict):
                dosage = d0.get("text") or dosage
                instructions = d0.get("patientInstruction", "")

        status = str(res.get("status", "active"))
        authored_on = _safe_date(res.get("authoredOn"))

        return DomainMedication(
            name=str(name),
            dosage=str(dosage),
            status=status,
            authored_on=authored_on,
            instructions=str(instructions),
        )

    def convert_observation(self, res: dict[str, Any]) -> DomainObservation | None:
        code_obj = res.get("code") or {}
        display_name = code_obj.get("text", "")
        code_str = ""
        codings = code_obj.get("coding", [])
        if isinstance(codings, list) and codings:
            c0 = codings[0]
            if isinstance(c0, dict):
                code_str = c0.get("code", "")
                if not display_name:
                    display_name = c0.get("display", "")

        display_name = display_name or code_str or "Observation"
        code = code_str or display_name

        value = ""
        unit = ""
        if "valueQuantity" in res and isinstance(res["valueQuantity"], dict):
            vq = res["valueQuantity"]
            val_num = vq.get("value")
            unit = str(vq.get("unit", "")).strip()
            value = f"{val_num} {unit}".strip() if val_num is not None else ""
        elif "valueString" in res:
            value = str(res["valueString"])
        elif "valueCodeableConcept" in res and isinstance(res["valueCodeableConcept"], dict):
            value = res["valueCodeableConcept"].get("text", "")

        effective_date = _safe_datetime(res.get("effectiveDateTime"))
        status = str(res.get("status", "final"))

        return DomainObservation(
            code=str(code),
            display_name=str(display_name),
            value=str(value),
            unit=unit,
            effective_date=effective_date,
            status=status,
        )

    def convert_appointment(self, res: dict[str, Any]) -> DomainAppointment | None:
        specialty = "General"
        spec_list = res.get("specialty", [])
        if isinstance(spec_list, list) and spec_list:
            s0 = spec_list[0]
            if isinstance(s0, dict):
                specialty = s0.get("text") or specialty
        if specialty == "General" and "serviceType" in res:
            st_list = res.get("serviceType", [])
            if isinstance(st_list, list) and st_list and isinstance(st_list[0], dict):
                specialty = st_list[0].get("text") or specialty

        starts_at = _safe_datetime(res.get("start"))
        status = str(res.get("status", "needed"))

        return DomainAppointment(
            specialty=str(specialty),
            starts_at=starts_at,
            status=status,
        )

    def convert_bundle(self, bundle: dict[str, Any]) -> list[DomainPatient]:
        """Convert a FHIR Bundle into a list of internal DomainPatients."""
        entries = bundle.get("entry", [])
        if not isinstance(entries, list):
            return []

        patients_by_id: dict[str, dict[str, Any]] = {}
        related_by_patient_id: dict[str, list[dict[str, Any]]] = {}

        for entry in entries:
            if not isinstance(entry, dict):
                continue
            res = entry.get("resource")
            if not isinstance(res, dict):
                continue
            r_type = res.get("resourceType")
            r_id = res.get("id")

            if r_type == "Patient" and r_id:
                patients_by_id[r_id] = res
                if r_id not in related_by_patient_id:
                    related_by_patient_id[r_id] = []
            else:
                # Find patient reference
                patient_ref = (
                    res.get("subject")
                    or res.get("patient")
                    or (
                        res.get("participant", [{}])[0].get("actor")
                        if res.get("participant")
                        else None
                    )
                )
                target_pid = _extract_reference_id(patient_ref)
                if target_pid:
                    related_by_patient_id.setdefault(target_pid, []).append(res)

        result: list[DomainPatient] = []
        for pid, patient_res in patients_by_id.items():
            related = related_by_patient_id.get(pid, [])
            domain_patient = self.convert_patient_resource(patient_res, related)
            result.append(domain_patient)

        return result
