from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, Query, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import verify_api_key
from app.database import get_db
from app.schemas.suspicious_client import LTOSuspiciousClientResponse, LTOSuspiciousClientReviewRequest
from app.services.suspicious_clients_service.data_service import SuspiciousClientService

router = APIRouter(
    prefix="/suspicious-clients",
    tags=["9. Suspicious Clients"],
    dependencies=[Depends(verify_api_key)],
)

ReviewStatusType = Literal["PENDING", "UNDER_REVIEW", "CONFIRMED", "DISMISSED"]


@router.get(
    "",
    response_model=list[LTOSuspiciousClientResponse],
)
async def get_suspicious_clients(
    personTracked: list[int] = Query(
        ...,
        min_length=1,
        description="List of tracked employee IDs (maps to personId)",
    ),
    visit_date: date = Query(
        ...,
        description="Visit date in YYYY-MM-DD",
    ),
    reviewStatus: ReviewStatusType | None = Query(
        default=None,
        description="Optional review status filter",
    ),
    suspicion_level: str | None = Query(
        default=None,
        description="Optional suspicion level filter",
    ),
    db: AsyncSession = Depends(get_db),
):
    """
    Retrieve suspicious client records for a list of tracked employees on a given visit_date.
    """
    service = SuspiciousClientService(db)
    return await service.get_by_persons_and_date(
        person_ids=personTracked,
        visit_date=visit_date,
        review_status=reviewStatus,
        suspicion_level=suspicion_level,
    )

@router.patch(
    "/by-case/{caseId}/review",
    response_model=list[LTOSuspiciousClientResponse],
)
async def review_suspicious_client_by_case_id(
    caseId: int,
    payload: LTOSuspiciousClientReviewRequest,
    personId: int | None = Query(
        default=None,
        description="Optional employee ID filter if the same caseId spans multiple agents",
    ),
    visitDate: date | None = Query(
        default=None,
        description="Optional visit date filter (YYYY-MM-DD)",
    ),
    db: AsyncSession = Depends(get_db),
):
    """
    Update reviewStatus, reviewedBy, and reviewedAt for suspicious client record(s) matching caseId.
    """
    service = SuspiciousClientService(db)
    updated_records = await service.review_by_case_id(
        case_id=caseId,
        review_status=payload.reviewStatus,
        reviewed_by=payload.reviewedBy,
        person_id=personId,
        visit_date=visitDate,
    )

    if not updated_records:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No suspicious client record found for caseId={caseId}",
        )

    return updated_records