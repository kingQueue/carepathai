from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import ProtectedError

from carepath.fhir.importer import import_domain_patient
from carepath.fhir.synthea import DATA_FILENAME, load_patients
from carepath.models import Patient


class Command(BaseCommand):
    help = "Seed demo patients from the bundled Synthea FHIR R4 NDJSON export."

    def add_arguments(self, parser):
        parser.add_argument(
            "--clean",
            action="store_true",
            help="Delete synthetic patients outside the bundled cohort before seeding.",
        )

    def handle(self, *args, **options):
        try:
            patients = load_patients(settings.BASE_DIR / "data" / DATA_FILENAME)
        except (OSError, ValueError) as exc:
            raise CommandError(f"Cannot load Synthea cohort: {exc}") from exc
        ids = [patient.id for patient in patients]
        try:
            with transaction.atomic():
                if Patient.objects.filter(pk__in=ids, is_synthetic=False).exists():
                    raise CommandError("A Synthea ID matches a patient marked as non-synthetic")
                if options["clean"]:
                    Patient.objects.filter(is_synthetic=True).exclude(pk__in=ids).delete()
                for patient in patients:
                    import_domain_patient(patient)
        except ProtectedError as exc:
            raise CommandError(
                "Existing records refer to older synthetic patients. Run without --clean."
            ) from exc
        self.stdout.write(self.style.SUCCESS(f"Seeded {len(patients)} Synthea patients."))
