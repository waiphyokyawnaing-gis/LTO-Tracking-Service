
from datetime import date, datetime
from typing import Optional

from sqlalchemy import (
    Integer,
    Float,
    String,
    Date,
    DateTime,
    Boolean,
    UniqueConstraint,
    CheckConstraint,
    Index,
    text,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column
from app.database import Base

class LTOSuspiciousClient(Base):
    __tablename__ = "tbl_LitSuspiciousClients"

    __table_args__ = (
        UniqueConstraint(
            "personId",
            "visitDate",
            "caseId",
            name="uq_LitSuspiciousClients_personId_visitDate_caseId",
        ),

        CheckConstraint(
            '"homeLatitude" IS NULL OR "homeLatitude" BETWEEN -90 AND 90',
            name="ck_suspicious_home_latitude",
        ),

        CheckConstraint(
            '"homeLongitude" IS NULL OR "homeLongitude" BETWEEN -180 AND 180',
            name="ck_suspicious_home_longitude",
        ),

        CheckConstraint(
            '"paymentDueScore" >= 0 AND "visitHistoryScore" >= 0 '
            'AND "suspicion_score" >= 0',
            name="ck_suspicious_nonnegative_scores",
        ),

        CheckConstraint(
            '"reviewStatus" IN '
            "('PENDING', 'UNDER_REVIEW', 'CONFIRMED', 'DISMISSED')",
            name="ck_suspicious_review_status",
        ),

        Index(
            "ix_LitSuspiciousClients_suspicion_score",
            "suspicion_score",
        ),

        Index(
            "ix_LitSuspiciousClients_reviewStatus",
            "reviewStatus",
        ),

        Index(
            "ix_LitSuspiciousClients_level_date",
            "suspicion_level",
            "visitDate",
        ),
    )

    # Primary Key
    suspiciousClientId: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
        autoincrement=True,
    )

    # Client / Employee / Case Identification
    personId: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        index=True,
    )

    visitDate: Mapped[date] = mapped_column(
        Date,
        nullable=False,
        index=True,
    )

    caseId: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        index=True,
    )

    # Client Home Location
    homeLatitude: Mapped[Optional[float]] = mapped_column(
        Float,
        nullable=True,
    )

    homeLongitude: Mapped[Optional[float]] = mapped_column(
        Float,
        nullable=True,
    )

    # Detection Source
    SourceType: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
    )

    SourceId: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    # Visit Analysis
    spentTimeSec: Mapped[Optional[float]] = mapped_column(
        Float,
        nullable=True,
    )

    distanceToCaseLocation: Mapped[Optional[float]] = mapped_column(
        Float,
        nullable=True,
    )

    requiredVisitTimeSec: Mapped[Optional[float]] = mapped_column(
        Float,
        nullable=True,
    )

    isOnRoute: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("FALSE"),
    )

    wasPlanned: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("FALSE"),
    )

    # Individual Scoring Factors
    distanceScore: Mapped[Optional[float]] = mapped_column(
        Float,
        nullable=True,
    )

    durationScore: Mapped[Optional[float]] = mapped_column(
        Float,
        nullable=True,
    )

    paymentDueScore: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default=text("0"),
    )

    visitHistoryScore: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default=text("0"),
    )

    priorityScore: Mapped[Optional[int]] = mapped_column(
        Integer,
        nullable=True,
    )

    # Final Suspicion Assessment
    suspicion_score: Mapped[float] = mapped_column(
        Float,
        nullable=False,
    )

    suspicion_level: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
    )

    # Detection Evidence
    suspicionReason: Mapped[Optional[dict]] = mapped_column(
        JSONB,
        nullable=True,
    )

    # Algorithm Version
    algorithmVersion: Mapped[Optional[str]] = mapped_column(
        String(30),
        nullable=True,
    )

    # Investigation Review
    reviewStatus: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="PENDING",
        server_default=text("'PENDING'"),
    )

    reviewedBy: Mapped[Optional[int]] = mapped_column(
        Integer,
        nullable=True,
    )

    reviewedAt: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=False),
        nullable=True,
    )

    # Audit Fields
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=False),
        nullable=False,
        server_default=func.now(),
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=False),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )