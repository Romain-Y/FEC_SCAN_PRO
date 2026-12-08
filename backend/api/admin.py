from django.contrib import admin

from .models import Anomalie, AuditFEC, ConnexionPennylane, DossierClient, EcritureCorrection


@admin.register(DossierClient)
class DossierClientAdmin(admin.ModelAdmin):
    list_display = ("nom", "siren", "proprietaire", "date_creation")
    search_fields = ("nom", "siren")
    list_filter = ("proprietaire",)


@admin.register(AuditFEC)
class AuditFECAdmin(admin.ModelAdmin):
    list_display = ("id", "dossier", "utilisateur", "date_audit", "exercice_annee", "total_anomalies", "statut")
    list_filter = ("statut", "exercice_annee")
    search_fields = ("dossier__nom", "dossier__siren", "fichier_nom")


@admin.register(Anomalie)
class AnomalieAdmin(admin.ModelAdmin):
    list_display = ("audit", "gravite", "type_anomalie", "compte", "debit", "credit")
    list_filter = ("gravite",)
    search_fields = ("compte", "libelle_ecriture", "type_anomalie")


@admin.register(EcritureCorrection)
class EcritureCorrectionAdmin(admin.ModelAdmin):
    list_display = ("audit", "regle", "titre", "statut", "date_ecriture")
    list_filter = ("statut", "regle")


@admin.register(ConnexionPennylane)
class ConnexionPennylaneAdmin(admin.ModelAdmin):
    # Le jeton chiffré n'est jamais affiché.
    list_display = ("utilisateur", "apercu", "date_maj")
    fields = ("utilisateur", "apercu", "date_maj")
    readonly_fields = ("utilisateur", "apercu", "date_maj")

    def has_add_permission(self, request):
        return False
