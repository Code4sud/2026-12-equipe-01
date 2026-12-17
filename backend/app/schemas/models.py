"""Pydantic v2 schemas for the STOCK-IA API.

Faithful copy of `components/schemas` from openapi.yaml (v1.1.0), using the
exact contract names. Any contract change must be mirrored here.

Wire names (class names, field names, enum values, descriptions) stay French
because they are part of the contract; everything else is English.
"""
from __future__ import annotations

from datetime import date, datetime
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


# ---------- Enumerations ----------
class Categorie(StrEnum):
    AUTO = "AUTO"
    MOTO = "MOTO"


class Criticite(StrEnum):
    CRITIQUE = "CRITIQUE"
    ELEVE = "ELEVE"
    MODERE = "MODERE"


class Fiabilite(StrEnum):
    ELEVE = "ELEVE"
    MOYEN = "MOYEN"
    FAIBLE = "FAIBLE"


class TypeFabricant(StrEnum):
    OEM = "OEM"
    EQUIPEMENTIER = "EQUIPEMENTIER"


class Role(StrEnum):
    STORE_MANAGER = "responsable_magasin"
    CENTRAL_MANAGER = "gestionnaire_central"


class ActionSuggeree(StrEnum):
    REBALANCE_TRANSFER = "transfert_equilibrage"
    SUPPLIER_PREORDER = "precommande_fournisseur"
    MONITOR = "surveiller"


class TendanceRecente(StrEnum):
    RISING = "hausse"
    STABLE = "stable"
    FALLING = "baisse"


class OptionRecommandation(StrEnum):
    LOCAL_STOCK = "stock_local"
    TRANSFER = "transfert"
    SUPPLIER_ORDER = "commande_fournisseur"
    NONE = "aucune"


class TypeProposition(StrEnum):
    TRANSFER = "transfert"
    SUPPLIER_ORDER = "commande_fournisseur"


class StatutProposition(StrEnum):
    PENDING = "en_attente"
    APPROVED = "validee"
    REJECTED = "rejetee"


class EvenementHistorique(StrEnum):
    CREATED = "creee"
    APPROVED = "validee"
    REJECTED = "rejetee"


class StatutMessage(StrEnum):
    ANSWERED = "repondu"
    OUT_OF_SCOPE = "hors_perimetre"
    INSUFFICIENT_DATA = "donnees_insuffisantes"


class PageCible(StrEnum):
    DASHBOARD = "dashboard"
    PART_CASCADE = "recherche_cascade"


class StatutHealth(StrEnum):
    OK = "ok"
    DEGRADED = "degraded"


class EtatComposant(StrEnum):
    UP = "up"
    DOWN = "down"


# ---------- Shared building blocks ----------
class Meta(BaseModel):
    """Mandatory transparency block carried by every computed answer."""

    model_config = ConfigDict(
        json_schema_extra={"description": "Transparence obligatoire sur toute réponse calculée."}
    )
    data_date: date
    sources: list[str]
    rules_version: str


class CalculDetail(BaseModel):
    formule: str
    entrees: dict[str, Any]
    resultat: Any


class Error(BaseModel):
    code: str
    message: str
    details: dict[str, Any] | None = None


class Pagination(BaseModel):
    page: int
    page_size: int
    total: int


# ---------- Transverse ----------
class LoginRequest(BaseModel):
    identifiant: str
    mot_de_passe: str


class User(BaseModel):
    id: str
    nom: str
    role: Role
    id_magasin: str | None = None


class LoginResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int
    utilisateur: User


class Magasin(BaseModel):
    id_magasin: str
    delai_transfert_interne_jours: float
    cout_expedition_estime: float


class MagasinList(BaseModel):
    meta: Meta
    items: list[Magasin]


class FichierFraicheur(BaseModel):
    fichier: str
    date_donnees: date


class Freshness(BaseModel):
    fichiers: list[FichierFraicheur]


class PonderationsScoreFournisseur(BaseModel):
    prix: float
    delai: float
    disponibilite: float


class FormuleRegle(BaseModel):
    nom: str
    expression: str


class RulesConfig(BaseModel):
    version: str
    coefficient_securite: float
    ponderations_score_fournisseur: PonderationsScoreFournisseur
    seuils_dormants_mois: list[int]
    formules: list[FormuleRegle]


class Health(BaseModel):
    status: StatutHealth
    database: EtatComposant
    oreus_sdk: EtatComposant


# ---------- Dashboard ----------
class PerimetreDashboard(BaseModel):
    id_magasin: str | None = None
    categorie: Categorie | None = None


class CompteursAlertes(BaseModel):
    critique: int
    eleve: int
    modere: int


class CompteursDormants(BaseModel):
    seuil_mois: int
    nb_references: int
    valeur_immobilisee_ht: float


class DashboardSummary(BaseModel):
    meta: Meta
    perimetre: PerimetreDashboard
    valeur_stock_ht: float
    alertes: CompteursAlertes
    dormants: CompteursDormants
    economies_potentielles_ht: float


class Alerte(BaseModel):
    id_alerte: str
    id_magasin: str
    id_piece: str
    designation: str
    categorie: Categorie | None = None
    criticite: Criticite
    stock_disponible: float
    consommation_moyenne_jour: float
    couverture_jours: float
    delai_appro_jours: float
    action_suggeree: ActionSuggeree | None = None


class AlerteDetail(Alerte):
    meta: Meta
    calcul: CalculDetail
    tendance_recente: TendanceRecente | None = None
    trace_id: str | None = None


class AlerteList(BaseModel):
    meta: Meta
    items: list[Alerte]
    pagination: Pagination


class Redistribution(BaseModel):
    id_magasin_cible: str
    motif: str


class Dormant(BaseModel):
    id_magasin: str
    id_piece: str
    designation: str
    categorie: Categorie | None = None
    derniere_sortie: date | None = None
    mois_sans_sortie: int
    quantite: float
    pmp_euro: float
    valeur_immobilisee_ht: float
    redistribution: Redistribution | None = None


class DormantList(BaseModel):
    meta: Meta
    seuil_mois: int
    valeur_totale_ht: float
    items: list[Dormant]
    pagination: Pagination


class PrevisionPoint(BaseModel):
    periode: str = Field(..., description="Mois au format AAAA-MM.")
    reel: float | None = None
    prevu: float | None = None
    bas: float | None = None
    haut: float | None = None


class PerimetrePrevision(BaseModel):
    id_magasin: str | None = None
    id_piece: str | None = None
    categorie: Categorie | None = None


HorizonMonths = Literal[1, 3, 6]


class Prevision(BaseModel):
    perimetre: PerimetrePrevision
    horizon_mois: HorizonMonths
    quantite_prevue: float
    fiabilite: Fiabilite
    motif_fiabilite: str | None = None
    methode: str
    serie: list[PrevisionPoint]


class ForecastList(BaseModel):
    meta: Meta
    items: list[Prevision]


# ---------- Parts ----------
class StockMagasin(BaseModel):
    id_magasin: str
    stock_physique: float
    stock_reserve: float
    stock_disponible: float
    seuil_min: float
    pmp_euro: float


class PieceResume(BaseModel):
    id_piece: str
    designation: str
    categorie: Categorie | None = None
    id_equivalence: str
    fabricant_anon: str | None = None
    type_fabricant: TypeFabricant | None = None
    stock_disponible: float | None = None


class PartSearchResponse(BaseModel):
    meta: Meta
    items: list[PieceResume]
    pagination: Pagination


class PartDetail(PieceResume):
    meta: Meta
    ids_vehicules_compatibles: list[str]
    stock: StockMagasin | None = None


class Equivalents(BaseModel):
    meta: Meta
    id_equivalence: str
    pieces: list[PieceResume]


# ---------- Cascade ----------
class CascadeRequest(BaseModel):
    id_magasin: str
    id_piece: str
    quantite: int = Field(..., ge=1)


class EquivalentsEvalue(BaseModel):
    id_piece: str
    type_fabricant: TypeFabricant | None = None
    stock_disponible: float


class Niveau1Local(BaseModel):
    niveau: Literal[1] = 1
    statut: Literal["couvert", "partiel", "insuffisant"]
    quantite_demandee: float
    stock_disponible_exact: float
    equivalents_evalues: list[EquivalentsEvalue]
    quantite_couverte: float
    calcul: CalculDetail


class CandidatTransfert(BaseModel):
    id_magasin: str
    id_piece: str
    type_fabricant: TypeFabricant | None = None
    stock_disponible: float | None = None
    stock_securite: float | None = None
    qte_cessible: float
    quantite_proposee: float
    risque_rupture_cedant: bool
    delai_transfert_jours: float
    cout_expedition: float
    cout_total_transfert: float
    calcul: CalculDetail | None = None


class Niveau2Mutualisation(BaseModel):
    niveau: Literal[2] = 2
    statut: Literal["couvert", "partiel", "aucun_candidat", "non_evalue"]
    quantite_couverte: float
    candidats: list[CandidatTransfert]


class OffreFournisseur(BaseModel):
    rang: int
    id_fournisseur: str
    id_piece: str
    type_fabricant: TypeFabricant | None = None
    prix_unitaire_ht: float
    quantite_min_commande: float | None = None
    quantite_commandee: float
    prix_total_ht: float
    delai_livraison_jours: float
    disponible_immediatement: bool | None = None
    score: float = Field(..., ge=0, le=100)


class PoidsScore(BaseModel):
    prix: float
    delai: float
    disponibilite: float


class Niveau3Fournisseurs(BaseModel):
    niveau: Literal[3] = 3
    statut: Literal["evalue", "aucune_offre"]
    poids: PoidsScore | None = None
    offres: list[OffreFournisseur]


class ComparaisonTransfertAchat(BaseModel):
    id_fournisseur_reference: str
    cout_transfert_ht: float
    cout_achat_ht: float
    economie_ht: float
    delai_transfert_jours: float
    delai_achat_jours: float
    gain_delai_jours: float
    calcul: CalculDetail | None = None


class Recommandation(BaseModel):
    option: OptionRecommandation
    id_source: str | None = None
    id_piece: str | None = None
    quantite: float | None = None
    cout_total_ht: float | None = None
    comparaison: ComparaisonTransfertAchat | None = None
    justification: str


class DemandeCascade(BaseModel):
    id_magasin: str
    id_piece: str
    quantite: int


CascadeLevel = Niveau1Local | Niveau2Mutualisation | Niveau3Fournisseurs


class DecisionTrace(BaseModel):
    trace_id: str
    meta: Meta
    demande: DemandeCascade
    niveau_atteint: Literal[1, 2, 3]
    niveaux: list[CascadeLevel]
    recommandation: Recommandation
    cree_le: datetime
    cree_par: str


# ---------- Propositions ----------
class ProposalCreate(BaseModel):
    trace_id: str
    option: TypeProposition
    id_source: str
    commentaire: str | None = Field(default=None, max_length=500)


class DecisionBody(BaseModel):
    commentaire: str | None = Field(default=None, max_length=500)


class RejectBody(BaseModel):
    commentaire: str = Field(..., min_length=1, max_length=500)


class HistoriqueItem(BaseModel):
    horodatage: datetime
    evenement: EvenementHistorique
    utilisateur: str
    commentaire: str | None = None


class Proposal(BaseModel):
    id_proposition: str
    trace_id: str
    type: TypeProposition
    statut: StatutProposition
    id_magasin_demandeur: str
    id_piece: str
    quantite: float
    id_source: str
    cout_total_ht: float
    economie_vs_achat_ht: float | None = None
    gain_delai_jours: float | None = None
    cree_par: str
    cree_le: datetime
    decide_par: str | None = None
    decide_le: datetime | None = None
    commentaire_decision: str | None = None
    historique: list[HistoriqueItem]


# ---------- Assistant ----------
class Conversation(BaseModel):
    id_conversation: str
    cree_le: datetime


class MessageRequest(BaseModel):
    contenu: str = Field(..., min_length=1, max_length=2000)


class CalculOutil(BaseModel):
    outil: str
    parametres: dict[str, Any]
    formule: str
    resultat: Any


class LienUI(BaseModel):
    page: PageCible
    trace_id: str | None = None
    id_piece: str | None = None
    id_magasin: str | None = None


class MessageResponse(BaseModel):
    id_message: str
    statut: StatutMessage
    reponse: str
    meta: Meta
    calculs: list[CalculOutil]
    chiffres_verifies: bool
    liens: list[LienUI]


class MessageHistorique(BaseModel):
    role: Literal["utilisateur", "assistant"]
    contenu: str
    horodatage: datetime
    details: MessageResponse | None = None


class ConversationDetail(BaseModel):
    id_conversation: str
    messages: list[MessageHistorique]


class Suggestions(BaseModel):
    suggestions: list[str]
