from django.urls import path

from .views import accounts, home, messaging, reference, searches, settings, stats, students

app_name = "dashboard"
urlpatterns = [
    path("login/", accounts.login_view, name="login"),
    path("logout/", accounts.logout_view, name="logout"),
    path("account/password/", accounts.password_change, name="password_change"),
    path("", home.home, name="home"),
    path("stats/", stats.stats_page, name="stats"),

    path("searches/", searches.search_list, name="searches"),
    path("searches/save/", searches.search_save, name="search_save"),
    path("searches/<int:pk>/delete/", searches.search_delete, name="search_delete"),
    path("students/", students.student_list, name="students"),
    path("students/export.csv", students.student_export, name="students_export"),
    path("students/archived/", students.archived, name="archived"),
    path("students/<str:wsid>/", students.student_detail, name="student"),
    path("students/<str:wsid>/edit/", students.student_edit, name="student_edit"),
    path("students/<str:wsid>/archive/", students.student_archive, name="student_archive"),
    path("students/<str:wsid>/restore/", students.student_restore, name="student_restore"),

    path("messages/", messaging.batch_list, name="batches"),
    path("messages/compose/", messaging.compose, name="compose"),
    path("messages/bounced/", messaging.bounced_emails, name="bounced_emails"),
    path("messages/bounced/<int:pk>/remove/", messaging.bounced_email_remove, name="bounced_email_remove"),
    path("messages/domain-rules/", messaging.domain_rules, name="domain_rules"),
    path("messages/domain-rules/add/", messaging.domain_rule_edit, name="domain_rule_add"),
    path("messages/domain-rules/<int:pk>/", messaging.domain_rule_edit, name="domain_rule_edit"),
    path("messages/domain-rules/<int:pk>/delete/", messaging.domain_rule_delete, name="domain_rule_delete"),
    path("messages/undelivered-confirmations/", messaging.undelivered_confirmations,
         name="undelivered_confirmations"),
    path("messages/undelivered-confirmations/<int:pk>/resend/", messaging.undelivered_confirmation_resend,
         name="undelivered_confirmation_resend"),
    path("messages/<str:code>/", messaging.batch_detail, name="batch"),
    path("messages/<str:code>/recipients.csv", messaging.batch_recipients_csv, name="batch_recipients_csv"),
    path("messages/<str:code>/send/", messaging.send_remaining, name="batch_send"),
    path("messages/<str:code>/resend/", messaging.resend_failed, name="batch_resend"),

    path("schools/", reference.school_list, name="schools"),
    path("schools/export.csv", reference.school_export, name="schools_export"),
    path("schools/add/", reference.school_add, name="school_add"),
    path("schools/import/", reference.school_import, name="school_import"),
    path("schools/import/template.csv", reference.school_import_template, name="school_import_template"),
    path("schools/import/locations.csv", reference.school_import_locations, name="school_import_locations"),
    path("schools/duplicates/", reference.duplicates, name="duplicates"),
    path("schools/merge/", reference.merge, name="merge"),
    path("schools/<int:pk>/", reference.school_detail, name="school"),
    path("locations/", reference.locations, name="locations"),
    path("locations/districts/<int:pk>/", reference.district_detail, name="district"),

    path("audit/", accounts.audit_log, name="audit"),
    path("admins/", accounts.admin_list, name="admins"),
    path("admins/<int:pk>/", accounts.admin_update, name="admin_update"),
    path("settings/email/", settings.email_settings, name="email_settings"),
    path("settings/system-emails/", settings.system_emails, name="system_emails"),
]
