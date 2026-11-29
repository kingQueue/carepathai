from rest_framework import serializers

from carepath.models import Appointment, DischargePlan, Medication, Observation, Patient


class MedicationSerializer(serializers.ModelSerializer):
    class Meta:
        model = Medication
        fields = ["id", "name", "dosage", "status", "authored_on", "instructions"]


class AppointmentSerializer(serializers.ModelSerializer):
    class Meta:
        model = Appointment
        fields = ["id", "specialty", "starts_at", "status"]


class ObservationSerializer(serializers.ModelSerializer):
    class Meta:
        model = Observation
        fields = ["id", "code", "display_name", "value", "unit", "effective_date", "status"]


class PatientSerializer(serializers.ModelSerializer):
    class Meta:
        model = Patient
        fields = [
            "id",
            "given_name",
            "family_name",
            "birth_date",
            "gender",
            "contact_phone",
            "conditions",
            "allergies",
            "is_synthetic",
            "metadata",
        ]


class PlanCreateSerializer(serializers.Serializer):
    patient_id = serializers.CharField(max_length=64)
    request_text = serializers.CharField(min_length=10, max_length=2000)

    def validate_patient_id(self, value: str) -> str:
        if not Patient.objects.filter(pk=value, is_synthetic=True).exists():
            raise serializers.ValidationError("Synthetic patient not found.")
        return value


class PlanApprovalSerializer(serializers.Serializer):
    approved_by = serializers.CharField(min_length=2, max_length=150)


class SearchRequestSerializer(serializers.Serializer):
    query = serializers.CharField(min_length=1, max_length=1000)
    top_k = serializers.IntegerField(default=5, min_value=1, max_value=50, required=False)


class SearchResultItemSerializer(serializers.Serializer):
    chunk_id = serializers.CharField()
    document_id = serializers.CharField()
    document_title = serializers.CharField()
    section_title = serializers.CharField()
    citation = serializers.CharField()
    citation_key = serializers.CharField()
    score = serializers.FloatField()
    content = serializers.CharField()


class DischargePlanSerializer(serializers.ModelSerializer):
    patient_id = serializers.CharField(source="patient.id", read_only=True)

    class Meta:
        model = DischargePlan
        fields = [
            "id",
            "patient_id",
            "request_text",
            "summary",
            "recommended_actions",
            "uncertainties",
            "requires_human_review",
            "status",
            "approved_by",
            "approved_at",
            "created_at",
            "updated_at",
        ]
