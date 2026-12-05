from django.apps import AppConfig


class RegistrationConfig(AppConfig):
    name = "apps.registration"
    label = "registration"
    verbose_name = "Registration"

    def ready(self):
        from apps.notifications import services as notify

        from . import emails, services
        emails.register()  # OTP + confirmation wording, editable on Dashboard -> System emails
        notify.register_retry(services.retry_confirmations)  # confirmation emails that didn't arrive
        notify.register_retry(services.retry_blocked_codes)  # codes Gmail blocked: resent via the backup
