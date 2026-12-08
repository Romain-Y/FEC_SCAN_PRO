from django.db import models
from django.contrib.auth.models import User

class DossierClient(models.Model):
    proprietaire = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        null=True,
        related_name='dossiers',
        verbose_name="Comptable propriétaire",
    )
    nom = models.CharField(max_length=255, verbose_name="Nom du client")
    siren = models.CharField(max_length=9, blank=True, default="", db_index=True, verbose_name="Numéro SIREN")
    pennylane_company_id = models.CharField(max_length=20, blank=True, default="", verbose_name="ID de la société dans Pennylane")
    date_creation = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Dossier Client"
        verbose_name_plural = "Dossiers Clients"
        ordering = ['nom']
        constraints = [
            models.UniqueConstraint(
                fields=['proprietaire', 'siren'],
                condition=~models.Q(siren=''),
                name='unique_siren_par_proprietaire',
            ),
        ]

    def __str__(self):
        return f"{self.nom} ({self.siren or 'sans SIREN'})"


class AuditFEC(models.Model):
    STATUT_CHOICES = [
        ('CONFORME', 'Conforme'),
        ('AVERTISSEMENT', 'Anomalies détectées'),
        ('NON_CONFORME', 'Rejet fiscal potentiel'),
    ]

    dossier = models.ForeignKey(
        DossierClient, 
        on_delete=models.CASCADE, 
        related_name='audits'
    )
    utilisateur = models.ForeignKey(
        User, 
        on_delete=models.SET_NULL, 
        null=True, 
        blank=True, 
        related_name='audits_effectues'
    )
    date_audit = models.DateTimeField(auto_now_add=True)
    fichier_nom = models.CharField(max_length=255)
    exercice_annee = models.IntegerField(null=True, blank=True, verbose_name="Millésime / Année")
    
    # Indicateurs d'intégrité DGFiP
    nb_lignes_total = models.PositiveIntegerField(default=0)
    equilibre_debit_credit = models.BooleanField(default=True)
    structure_18_colonnes_valide = models.BooleanField(default=True)
    
    # KPIs d'analyse
    statut = models.CharField(max_length=20, choices=STATUT_CHOICES, default='CONFORME')
    total_anomalies = models.PositiveIntegerField(default=0)
    montant_risque = models.DecimalField(max_digits=15, decimal_places=2, default=0.00)

    # Exercice et contrôles d'intégrité détaillés
    date_debut_exercice = models.DateField(null=True, blank=True)
    date_fin_exercice = models.DateField(null=True, blank=True)
    total_debit = models.DecimalField(max_digits=17, decimal_places=2, default=0.00)
    total_credit = models.DecimalField(max_digits=17, decimal_places=2, default=0.00)
    metadonnees = models.JSONField(default=dict, blank=True)
    stats = models.JSONField(default=dict, blank=True)

    class Meta:
        verbose_name = "Audit FEC"
        verbose_name_plural = "Audits FEC"
        ordering = ['-date_audit']

    def __str__(self):
        return f"Audit #{self.id} - {self.dossier.nom} ({self.date_audit.strftime('%d/%m/%Y')})"


class Anomalie(models.Model):
    GRAVITE_CHOICES = [
        ('CRITIQUE', 'Critique'),
        ('HAUTE', 'Haute'),
        ('MOYENNE', 'Moyenne'),
    ]
    
    audit = models.ForeignKey(
        AuditFEC, 
        on_delete=models.CASCADE, 
        related_name='anomalies'
    )
    gravite = models.CharField(max_length=20, choices=GRAVITE_CHOICES, db_index=True)
    type_anomalie = models.CharField(max_length=255)
    
    # Données extraites du FEC
    date_ecriture = models.DateField(null=True, blank=True)
    journal = models.CharField(max_length=50, null=True, blank=True)
    piece = models.CharField(max_length=100, null=True, blank=True)
    compte = models.CharField(max_length=50, db_index=True)
    libelle_ecriture = models.CharField(max_length=255, null=True, blank=True)
    debit = models.DecimalField(max_digits=15, decimal_places=2, default=0.00)
    credit = models.DecimalField(max_digits=15, decimal_places=2, default=0.00)

    # Informations complémentaires du moteur d'audit
    regle = models.CharField(max_length=40, blank=True, default="", db_index=True)
    detail = models.CharField(max_length=500, blank=True, default="")
    ecriture_num = models.CharField(max_length=50, blank=True, default="")
    compte_lib = models.CharField(max_length=255, blank=True, default="")
    montant = models.DecimalField(max_digits=15, decimal_places=2, default=0.00)
    ligne_fichier = models.PositiveIntegerField(null=True, blank=True)

    # Revue par l'expert-comptable
    REVUE_CHOICES = [
        ('A_REVOIR', 'À revoir'),
        ('JUSTIFIEE', 'Justifiée'),
        ('A_CORRIGER', 'À corriger'),
        ('CORRIGEE', 'Corrigée'),
    ]
    statut_revue = models.CharField(max_length=20, choices=REVUE_CHOICES, default='A_REVOIR', db_index=True)
    commentaire = models.TextField(blank=True, default="")
    date_revue = models.DateTimeField(null=True, blank=True)
    revu_par = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')

    class Meta:
        verbose_name = "Anomalie"
        verbose_name_plural = "Anomalies"
        # Les anomalies sont enregistrées déjà triées par gravité.
        ordering = ['id']

    def __str__(self):
        return f"{self.gravite} - {self.type_anomalie} (Compte {self.compte})"

class EcritureCorrection(models.Model):
    """Écriture proposée pour corriger une anomalie, à valider puis importer dans le logiciel comptable."""

    STATUT_CHOICES = [
        ('A_COMPLETER', 'À compléter'),
        ('PROPOSEE', 'Proposée'),
        ('VALIDEE', 'Validée'),
        ('REJETEE', 'Rejetée'),
    ]

    audit = models.ForeignKey(AuditFEC, on_delete=models.CASCADE, related_name='corrections')
    regle = models.CharField(max_length=40, db_index=True)
    titre = models.CharField(max_length=255)
    explication = models.TextField(blank=True, default="")
    source = models.CharField(max_length=255, blank=True, default="")
    date_ecriture = models.DateField()
    libelle = models.CharField(max_length=255)
    # [{compte, compte_lib, aux_num, aux_lib, libelle, debit, credit}]
    lignes = models.JSONField(default=list)
    statut = models.CharField(max_length=20, choices=STATUT_CHOICES, default='PROPOSEE', db_index=True)
    commentaire = models.TextField(blank=True, default="")
    date_validation = models.DateTimeField(null=True, blank=True)
    valide_par = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    # Envoi dans Pennylane : une écriture n'est envoyée qu'une fois.
    pennylane_id = models.CharField(max_length=40, blank=True, default="")
    date_envoi = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "Écriture de correction"
        verbose_name_plural = "Écritures de correction"
        ordering = ['id']

    def __str__(self):
        return f"{self.titre} ({self.get_statut_display()})"


class ConnexionPennylane(models.Model):
    """Jeton d'API Pennylane du comptable (jeton cabinet ou jeton société), conservé chiffré."""

    utilisateur = models.OneToOneField(User, on_delete=models.CASCADE, related_name='pennylane')
    jeton_chiffre = models.TextField()
    apercu = models.CharField(max_length=12, blank=True, default="")
    date_maj = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Connexion Pennylane"
        verbose_name_plural = "Connexions Pennylane"

    def __str__(self):
        return f"Pennylane - {self.utilisateur} (…{self.apercu})"
