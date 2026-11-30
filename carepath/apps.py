from django.apps import AppConfig


class CarepathConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "carepath"

    def ready(self):
        from carepath import checks  # noqa: F401
