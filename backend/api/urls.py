from django.urls import path
from rest_framework_simplejwt.views import TokenRefreshView

from .views import (
    ConnexionView,
    export_excel,
    export_pdf,
    historique_audits,
    register_comptable,
    test_connexion,
    upload_fec,
)

urlpatterns = [
    path('test/', test_connexion, name='test_connexion'),
    path('token/', ConnexionView.as_view(), name='token_obtain_pair'),
    path('token/refresh/', TokenRefreshView.as_view(), name='token_refresh'),
    path('register/', register_comptable, name='register_comptable'),
    path('upload/', upload_fec, name='upload_fec'),
    path('historique/', historique_audits, name='historique_audits'),
    path('export/excel/', export_excel, name='export_excel'),
    path('export/pdf/', export_pdf, name='export_pdf'),
]
