from django.apps import AppConfig


class ExamsConfig(AppConfig):
    name = "apps.exams"
    label = "exams"
    verbose_name = "Exams"

    def ready(self):
        from apps.core.registry import register_nav as nav
        nav("Exams", "exams:events", "exams.work", 45, "exams", group="Exams")
        nav("Answer sheets", "exams:designs", "exams.manage", 46, "exams", group="Exams")
