from django.core.management.base import BaseCommand

from carepath.fhir.converter import FHIRConverter
from carepath.fhir.importer import import_domain_patient
from carepath.fhir.synthetic_data import generate_synthetic_cohort_fhir
from carepath.fhir.validator import FHIRValidator
from carepath.models import Appointment, Medication, Observation, Patient


class Command(BaseCommand):
    help = "Seed 50 synthetic FHIR-shaped patients via Anti-Corruption Layer into domain models."

    def add_arguments(self, parser):
        parser.add_argument(
            "--clean",
            action="store_true",
            help="Delete existing synthetic patients before seeding.",
        )

    def handle(self, *args, **options):
        if options.get("clean"):
            self.stdout.write("Cleaning existing synthetic patients...")
            Patient.objects.filter(is_synthetic=True).delete()

        bundles = generate_synthetic_cohort_fhir()
        validator = FHIRValidator()
        converter = FHIRConverter()

        total_ingested = 0
        edge_cases = []

        for bundle in bundles:
            # 1. Structural validation
            validator.validate_or_raise(bundle)

            # 2. Convert external FHIR bundle into internal domain patient(s)
            domain_patients = converter.convert_bundle(bundle)

            # 3. Persist internal domain patient(s)
            for dp in domain_patients:
                patient = import_domain_patient(dp)
                total_ingested += 1
                edge_tag = dp.metadata.get("https://carepath.ai/fhir/edge-case")
                if edge_tag:
                    edge_cases.append((patient.id, edge_tag))

        patient_count = Patient.objects.filter(is_synthetic=True).count()
        med_count = Medication.objects.filter(patient__is_synthetic=True).count()
        app_count = Appointment.objects.filter(patient__is_synthetic=True).count()
        obs_count = Observation.objects.filter(patient__is_synthetic=True).count()

        self.stdout.write(
            self.style.SUCCESS(f"Successfully ingested {total_ingested} synthetic FHIR patients.")
        )
        self.stdout.write(
            f"Database totals: {patient_count} patients, {med_count} medications, "
            f"{app_count} appointments, {obs_count} observations."
        )

        self.stdout.write(self.style.WARNING("\nDeliberate Edge Cases Initialized:"))
        for pid, tag in edge_cases:
            self.stdout.write(f"  * {pid} -> {tag}")
