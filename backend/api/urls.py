from django.urls import path
from rest_framework_simplejwt.views import TokenRefreshView

from . import views

urlpatterns = [
    # Public
    path('test/', views.test_connexion, name='test_connexion'),
    path('token/', views.ConnexionView.as_view(), name='token_obtain_pair'),
    path('token/refresh/', TokenRefreshView.as_view(), name='token_refresh'),
    path('register/', views.register_comptable, name='register_comptable'),

    # Compte et référentiel
    path('moi/', views.moi, name='moi'),
    path('regles/', views.regles, name='regles'),
    path('demo/fec/', views.fec_demo, name='fec_demo'),

    # Audits
    path('upload/', views.upload_fec, name='upload_fec'),
    path('historique/', views.historique_audits, name='historique_audits'),
    path('dossiers/', views.dossiers, name='dossiers'),
    path('audits/<int:audit_id>/', views.audit_detail, name='audit_detail'),
    path('audits/<int:audit_id>/revue/', views.revue_groupee, name='revue_groupee'),
    path('audits/<int:audit_id>/export/<str:format_export>/', views.export_audit, name='export_audit'),
    path('anomalies/<int:anomalie_id>/', views.anomalie_revue, name='anomalie_revue'),

    # Écritures de correction
    path('audits/<int:audit_id>/corrections/export/<str:format_export>/', views.export_corrections, name='export_corrections'),
    path('corrections/<int:correction_id>/', views.correction_detail, name='correction_detail'),

    # Connecteur Pennylane
    path('pennylane/connexion/', views.pennylane_connexion, name='pennylane_connexion'),
    path('audits/<int:audit_id>/pennylane/preparer/', views.pennylane_preparer, name='pennylane_preparer'),
    path('audits/<int:audit_id>/pennylane/envoyer/', views.pennylane_envoyer, name='pennylane_envoyer'),
]
