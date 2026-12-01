from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session
from sqlalchemy.ext.asyncio import AsyncSession
from app.schemas.field_visit import LocationExtractRequest, LocationExtractResponse
from app.services.field_visit.location_service import process_location_extraction
from app.database import get_db  
from app.core.security import verify_api_key
from app.models.api_key import ApiKey
from datetime import date
from app.schemas.field_visit import (
    GeotagPhotoLocationResponse,
    SubmissionLocationResponse,
)
from app.services.field_visit.field_visit_service import FieldVisitService


router = APIRouter(prefix="/collection", tags=["6. Field Visit & Extract Location of Geotagged Photo"])


@router.post("/location-extract", response_model=LocationExtractResponse,
             dependencies=[Depends(verify_api_key)],)

async def extract_and_verify_location(
    request: LocationExtractRequest,
    db: AsyncSession = Depends(get_db),    
):
    """
    Extracts photo metadata and verifies the plausibility of the field agent's movement.
    """
    return await process_location_extraction(request, db)


@router.get(
    "/geotagphoto_location",
    response_model=list[GeotagPhotoLocationResponse],
    dependencies=[Depends(verify_api_key)],
)
async def get_geotagphoto_location(
    submitBy: int = Query(..., description="Field agent user ID"),
    visit_date: date = Query(..., alias="date", description="Date in YYYY-MM-DD"),
    db: AsyncSession = Depends(get_db),
):
    """
    Get geotagged photo coordinates and metadata for a field agent on a given date.
    """
    service = FieldVisitService(db)
    return await service.get_geotag_photo_locations(
        submit_by=submitBy,
        target_date=visit_date,
    )


@router.get(
    "/submission_location",
    response_model=list[SubmissionLocationResponse],
    dependencies=[Depends(verify_api_key)],
)
async def get_submission_location(
    submitBy: int = Query(..., description="Field agent user ID"),
    visit_date: date = Query(..., alias="date", description="Date in YYYY-MM-DD"),
    db: AsyncSession = Depends(get_db),
):
    """
    Get form submission coordinates and metadata for a field agent on a given date.
    """
    service = FieldVisitService(db)
    return await service.get_submission_locations(
        submit_by=submitBy,
        target_date=visit_date,
    )
