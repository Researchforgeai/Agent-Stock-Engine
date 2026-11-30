"""Domain enumerations for Indian equity research."""

from __future__ import annotations

from enum import Enum


class Exchange(str, Enum):
    NSE = "NSE"
    BSE = "BSE"


class AgentRole(str, Enum):
    FUNDAMENTAL = "fundamental"
    GOVERNANCE = "governance"
    SECTOR = "sector"
    VALUATION = "valuation"
    SYNTHESIZER = "synthesizer"
    RISK_BEAR = "risk_bear"
    EVIDENCE_REVIEWER = "evidence_reviewer"


class AgentStatus(str, Enum):
    COMPLETE = "complete"
    PARTIAL = "partial"
    ABSTAIN = "abstain"


class PublicationStatus(str, Enum):
    PUBLISH = "publish"
    QUALIFIED = "qualified"
    ABSTAIN = "abstain"


class MarketEvidenceStatus(str, Enum):
    AVAILABLE = "available"
    PARTIAL = "partial"
    UNAVAILABLE = "unavailable"