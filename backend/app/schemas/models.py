"""Pydantic v2 schemas for the STOCK-IA API.

Faithful copy of `components/schemas` from openapi.yaml (v1.2.0), using the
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
class Category(StrEnum):
    AUTO = "AUTO"
    MOTO = "MOTO"


class Criticality(StrEnum):
    CRITICAL = "CRITICAL"
    HIGH = "HIGH"
    MODERATE = "MODERATE"


class Reliability(StrEnum):
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"


class ManufacturerType(StrEnum):
    OEM = "OEM"
    AFTERMARKET = "AFTERMARKET"


class Role(StrEnum):
    STORE_MANAGER = "store_manager"
    CENTRAL_MANAGER = "central_manager"


class SuggestedAction(StrEnum):
    REBALANCE_TRANSFER = "rebalancing_transfer"
    SUPPLIER_PREORDER = "supplier_preorder"
    MONITOR = "monitor"


class RecentTrend(StrEnum):
    RISING = "rising"
    STABLE = "stable"
    FALLING = "falling"


class RecommendationOption(StrEnum):
    LOCAL_STOCK = "local_stock"
    TRANSFER = "transfer"
    SUPPLIER_ORDER = "supplier_order"
    NONE = "none"


class ProposalType(StrEnum):
    TRANSFER = "transfer"
    SUPPLIER_ORDER = "supplier_order"


class ProposalStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"


class HistoryEvent(StrEnum):
    CREATED = "created"
    APPROVED = "approved"
    REJECTED = "rejected"


class MessageStatus(StrEnum):
    ANSWERED = "answered"
    OUT_OF_SCOPE = "out_of_scope"
    INSUFFICIENT_DATA = "insufficient_data"


class TargetPage(StrEnum):
    DASHBOARD = "dashboard"
    PART_CASCADE = "part_cascade"


class HealthStatus(StrEnum):
    OK = "ok"
    DEGRADED = "degraded"


class ComponentState(StrEnum):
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


class CalculationDetail(BaseModel):
    formula: str
    inputs: dict[str, Any]
    result: Any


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
    username: str
    password: str


class User(BaseModel):
    id: str
    name: str
    role: Role
    store_id: str | None = None


class LoginResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int
    user: User


class Store(BaseModel):
    store_id: str
    internal_transfer_days: float
    estimated_shipping_cost: float


class StoreList(BaseModel):
    meta: Meta
    items: list[Store]


class FileFreshness(BaseModel):
    file: str
    data_date: date


class Freshness(BaseModel):
    files: list[FileFreshness]


class SupplierScoreWeights(BaseModel):
    price: float
    lead_time: float
    availability: float


class FormulaRule(BaseModel):
    name: str
    expression: str


class RulesConfig(BaseModel):
    version: str
    safety_coefficient: float
    supplier_score_weights: SupplierScoreWeights
    dormant_thresholds_months: list[int]
    formulas: list[FormulaRule]


class Health(BaseModel):
    status: HealthStatus
    database: ComponentState
    oreus_sdk: ComponentState


# ---------- Dashboard ----------
class DashboardScope(BaseModel):
    store_id: str | None = None
    category: Category | None = None


class AlertCounters(BaseModel):
    critical: int
    high: int
    moderate: int


class DormantCounters(BaseModel):
    threshold_months: int
    reference_count: int
    tied_up_value_excl_tax: float


class DashboardSummary(BaseModel):
    meta: Meta
    scope: DashboardScope
    stock_value_excl_tax: float
    alerts: AlertCounters
    dormant_stock: DormantCounters
    potential_savings_excl_tax: float


class Alert(BaseModel):
    alert_id: str
    store_id: str
    part_id: str
    description: str
    category: Category | None = None
    criticality: Criticality
    available_stock: float
    avg_daily_consumption: float
    coverage_days: float
    replenishment_lead_days: float
    suggested_action: SuggestedAction | None = None


class AlertDetail(Alert):
    meta: Meta
    calculation: CalculationDetail
    recent_trend: RecentTrend | None = None
    trace_id: str | None = None


class AlertList(BaseModel):
    meta: Meta
    items: list[Alert]
    pagination: Pagination


class Redistribution(BaseModel):
    target_store_id: str
    reason: str


class DormantItem(BaseModel):
    store_id: str
    part_id: str
    description: str
    category: Category | None = None
    last_outbound_date: date | None = None
    months_without_outbound: int
    quantity: float
    weighted_avg_cost_eur: float
    tied_up_value_excl_tax: float
    redistribution: Redistribution | None = None


class DormantList(BaseModel):
    meta: Meta
    threshold_months: int
    total_value_excl_tax: float
    items: list[DormantItem]
    pagination: Pagination


class ForecastPoint(BaseModel):
    period: str = Field(..., description="Mois au format AAAA-MM.")
    actual: float | None = None
    forecasted: float | None = None
    low: float | None = None
    high: float | None = None


class ForecastScope(BaseModel):
    store_id: str | None = None
    part_id: str | None = None
    category: Category | None = None


HorizonMonths = Literal[1, 3, 6]


class Forecast(BaseModel):
    scope: ForecastScope
    horizon_months: HorizonMonths
    forecasted_quantity: float
    reliability: Reliability
    reliability_reason: str | None = None
    method: str
    series: list[ForecastPoint]


class ForecastList(BaseModel):
    meta: Meta
    items: list[Forecast]


# ---------- Parts ----------
class StoreStock(BaseModel):
    store_id: str
    physical_stock: float
    reserved_stock: float
    available_stock: float
    min_threshold: float
    weighted_avg_cost_eur: float


class PartSummary(BaseModel):
    part_id: str
    description: str
    category: Category | None = None
    equivalence_id: str
    manufacturer_anon: str | None = None
    manufacturer_type: ManufacturerType | None = None
    available_stock: float | None = None


class PartSearchResponse(BaseModel):
    meta: Meta
    items: list[PartSummary]
    pagination: Pagination


class PartDetail(PartSummary):
    meta: Meta
    compatible_vehicle_ids: list[str]
    stock: StoreStock | None = None


class Equivalents(BaseModel):
    meta: Meta
    equivalence_id: str
    parts: list[PartSummary]


class PartStocks(BaseModel):
    meta: Meta
    part_id: str
    items: list[StoreStock]
    total_available_stock: float
    total_value_excl_tax: float


class CatalogOffer(BaseModel):
    supplier_id: str
    part_id: str
    unit_price_excl_tax: float
    delivery_days: float
    min_order_quantity: float
    availability: str
    immediately_available: bool


class PartSuppliers(BaseModel):
    meta: Meta
    part_id: str
    items: list[CatalogOffer]


class MovementItem(BaseModel):
    movement_id: str
    store_id: str
    movement_type: str
    quantity: float
    movement_date: date | None = None


class MonthlyMovements(BaseModel):
    period: str = Field(..., description="Mois au format AAAA-MM.")
    inbound: float
    outbound: float


class PartMovements(BaseModel):
    meta: Meta
    part_id: str
    store_id: str | None = None
    total_inbound: float
    total_outbound: float
    monthly: list[MonthlyMovements]
    items: list[MovementItem]
    pagination: Pagination


# ---------- Cascade ----------
class CascadeRequest(BaseModel):
    store_id: str
    part_id: str
    quantity: int = Field(..., ge=1)


class EvaluatedEquivalent(BaseModel):
    part_id: str
    manufacturer_type: ManufacturerType | None = None
    available_stock: float


class Level1Local(BaseModel):
    level: Literal[1] = 1
    status: Literal["covered", "partial", "insufficient"]
    requested_quantity: float
    exact_available_stock: float
    evaluated_equivalents: list[EvaluatedEquivalent]
    covered_quantity: float
    calculation: CalculationDetail


class TransferCandidate(BaseModel):
    store_id: str
    part_id: str
    manufacturer_type: ManufacturerType | None = None
    available_stock: float | None = None
    safety_stock: float | None = None
    transferable_quantity: float
    proposed_quantity: float
    donor_stockout_risk: bool
    transfer_days: float
    shipping_cost: float
    total_transfer_cost: float
    calculation: CalculationDetail | None = None


class Level2Pooling(BaseModel):
    level: Literal[2] = 2
    status: Literal["covered", "partial", "no_candidate", "not_evaluated"]
    covered_quantity: float
    candidates: list[TransferCandidate]
    # Guard-rail formula and rejected counts (§11: trace why a donor was skipped).
    calculation: CalculationDetail | None = None


class SupplierOffer(BaseModel):
    rank: int
    supplier_id: str
    part_id: str
    manufacturer_type: ManufacturerType | None = None
    unit_price_excl_tax: float
    min_order_quantity: float | None = None
    ordered_quantity: float
    total_price_excl_tax: float
    delivery_days: float
    immediately_available: bool | None = None
    score: float = Field(..., ge=0, le=100)


class ScoreWeights(BaseModel):
    price: float
    lead_time: float
    availability: float


class Level3Suppliers(BaseModel):
    level: Literal[3] = 3
    status: Literal["evaluated", "no_offers"]
    weights: ScoreWeights | None = None
    offers: list[SupplierOffer]
    # Scoring formula and min-max bounds of this request (§9).
    calculation: CalculationDetail | None = None


class TransferVsPurchase(BaseModel):
    reference_supplier_id: str
    transfer_cost_excl_tax: float
    purchase_cost_excl_tax: float
    savings_excl_tax: float
    transfer_days: float
    purchase_lead_days: float
    lead_time_gain_days: float
    calculation: CalculationDetail | None = None


class Recommendation(BaseModel):
    option: RecommendationOption
    source_id: str | None = None
    part_id: str | None = None
    quantity: float | None = None
    total_cost_excl_tax: float | None = None
    comparison: TransferVsPurchase | None = None
    rationale: str


class CascadeRequestData(BaseModel):
    store_id: str
    part_id: str
    quantity: int


CascadeLevel = Level1Local | Level2Pooling | Level3Suppliers


class DecisionTrace(BaseModel):
    trace_id: str
    meta: Meta
    request: CascadeRequestData
    level_reached: Literal[1, 2, 3]
    levels: list[CascadeLevel]
    recommendation: Recommendation
    created_at: datetime
    created_by: str


# ---------- Propositions ----------
class ProposalCreate(BaseModel):
    trace_id: str
    option: ProposalType
    source_id: str
    comment: str | None = Field(default=None, max_length=500)


class DecisionBody(BaseModel):
    comment: str | None = Field(default=None, max_length=500)


class RejectBody(BaseModel):
    comment: str = Field(..., min_length=1, max_length=500)


class HistoryItem(BaseModel):
    timestamp: datetime
    event: HistoryEvent
    user: str
    comment: str | None = None


class Proposal(BaseModel):
    proposal_id: str
    trace_id: str
    type: ProposalType
    status: ProposalStatus
    requesting_store_id: str
    part_id: str
    quantity: float
    source_id: str
    total_cost_excl_tax: float
    savings_vs_purchase_excl_tax: float | None = None
    lead_time_gain_days: float | None = None
    created_by: str
    created_at: datetime
    decided_by: str | None = None
    decided_at: datetime | None = None
    decision_comment: str | None = None
    history: list[HistoryItem]



class ProposalList(BaseModel):
    items: list[Proposal]
    pending_incoming: int = Field(
        ..., description="Demandes de transfert en attente que l'utilisateur peut accepter ou refuser."
    )

# ---------- Assistant ----------
class Conversation(BaseModel):
    conversation_id: str
    created_at: datetime


class MessageRequest(BaseModel):
    content: str = Field(..., min_length=1, max_length=2000)


class ToolCalculation(BaseModel):
    tool: str
    parameters: dict[str, Any]
    formula: str
    result: Any


class UiLink(BaseModel):
    page: TargetPage
    trace_id: str | None = None
    part_id: str | None = None
    store_id: str | None = None


class BackendCall(BaseModel):
    route: str | None = Field(
        default=None, description="Route backend choisie (nulle pour une question générale)."
    )
    function: str | None = Field(
        default=None, description="Fonction Python réellement exécutée (nulle si non appelée)."
    )
    parameters: dict[str, Any]
    status: str = Field(
        description=(
            "backend_data, no_data, needs_parameters, backend_error, "
            "backend_not_implemented ou general_question."
        )
    )
    error_code: str | None = None


class MessageResponse(BaseModel):
    message_id: str
    status: MessageStatus
    answer: str
    meta: Meta
    calculations: list[ToolCalculation]
    figures_verified: bool = Field(
        description=(
            "Vrai si chaque nombre de la réponse est confirmé par les données "
            "backend retournées."
        )
    )
    links: list[UiLink]
    backend_calls: list[BackendCall] = Field(
        default_factory=list,
        description="Appels backend effectués pour produire la réponse, dans l'ordre.",
    )


class HistoryMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str
    timestamp: datetime
    details: MessageResponse | None = None


class ConversationDetail(BaseModel):
    conversation_id: str
    messages: list[HistoryMessage]


class Suggestions(BaseModel):
    suggestions: list[str]
