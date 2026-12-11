"""Rutas HTTP y API REST interna de la app `migrador`."""

from django.urls import path

from migrador import views

urlpatterns = [
    path("", views.index, name="index"),
    path("api/health/", views.api_health, name="api_health"),
    path("api/detect/", views.api_detect_language, name="api_detect_language"),
    path("api/examples/", views.api_examples_list, name="api_examples_list"),
    path("api/examples/<str:filename>/", views.api_example_detail, name="api_example_detail"),
    path("api/runs/", views.api_runs_list, name="api_runs_list"),
    path("api/runs/start/", views.api_run_start, name="api_run_start"),
    path("api/runs/phase/<int:fase>/", views.api_run_phase, name="api_run_phase"),
    path("api/runs/<int:run_id>/", views.api_run_detail, name="api_run_detail"),
    path("runs/<int:run_id>/download-sql/", views.download_corrected_sql, name="download_corrected_sql"),
    path(
        "runs/<int:run_id>/download-target/<str:motor>/",
        views.download_target_script,
        name="download_target_script",
    ),
    path("runs/<int:run_id>/export-audit/", views.export_audit_json, name="export_audit_json"),
]
