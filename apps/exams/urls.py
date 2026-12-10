from django.urls import path

from . import views

app_name = "exams"
urlpatterns = [
    path("", views.event_list, name="events"),
    path("new/", views.event_edit, name="event_new"),
    path("questions-template.xlsx", views.paper_template, name="paper_template"),

    path("sheets-design/", views.designs, name="designs"),
    path("sheets-design/new/", views.design_edit, name="design_new"),
    path("sheets-design/<int:pk>/", views.design_edit, name="design"),
    path("sheets-design/<int:pk>/sheet.<str:kind>", views.design_file, name="design_file"),
    path("sheets-design/<int:pk>/test/", views.design_test, name="design_test"),

    path("<int:pk>/", views.event_home, name="event"),
    path("<int:pk>/edit/", views.event_edit, name="event_edit"),
    path("<int:pk>/archive/", views.event_archive, name="event_archive"),
    path("<int:pk>/candidates/", views.candidates, name="candidates"),
    path("<int:pk>/register.pdf", views.register_pdf, name="register_pdf"),
    path("<int:pk>/attendance/", views.attendance, name="attendance"),
    path("<int:pk>/examiners/", views.staff, name="staff"),
    path("<int:pk>/paper/", views.paper, name="paper"),
    path("<int:pk>/paper/questions.pdf", views.paper_pdf, name="paper_pdf"),
    path("<int:pk>/paper/questions-set-<int:number>.pdf", views.paper_pdf, name="paper_set_pdf"),
    path("<int:pk>/paper/key/", views.answer_key, name="answer_key"),
    path("<int:pk>/scan/", views.scan, name="scan"),
    path("<int:pk>/scan/upload/", views.scan_upload, name="scan_upload"),
    path("<int:pk>/scan/stats/", views.scan_stats, name="scan_stats"),
    path("<int:pk>/sheets/", views.sheets, name="sheets"),
    path("<int:pk>/sheets/next/", views.next_sheet, name="next_sheet"),
    path("<int:pk>/sheets/<int:sid>/", views.sheet, name="sheet"),
    path("<int:pk>/sheets/<int:sid>/image.jpg", views.sheet_image, name="sheet_image"),
    path("<int:pk>/message/", views.message, name="message"),
    path("<int:pk>/submit/", views.submit, name="submit"),
    path("<int:pk>/results/", views.results, name="results"),
    path("<int:pk>/results/download.<str:kind>", views.results_download, name="results_download"),
]
