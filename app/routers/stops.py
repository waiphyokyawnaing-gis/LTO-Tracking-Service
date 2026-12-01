from fastapi import APIRouter, Depends, Query, status, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.database import get_db
from app.services.stop_detection.stop_detection_service import StopDetectionService
from app.models.stops import Stop
from app.schemas.stops import StopResponse
from app.core.security import verify_api_key
from app.models.api_key import ApiKey

router = APIRouter(prefix="/stops", tags=["2. Stop Detection API"])


@router.post("/detect", status_code=status.HTTP_200_OK,
              dependencies=[Depends(verify_api_key)])
async def trigger_stop_detection(db: AsyncSession = Depends(get_db)):
    service = StopDetectionService(db)
    await service.detect_active_stops()
    return {"status": "success", "message": "Stop detection completed"}

@router.get("/{stop_id}", 
            response_model=StopResponse,
            dependencies=[Depends(verify_api_key)])
async def get_stop_by_id(stop_id: int, db: AsyncSession = Depends(get_db)):
    """
    Get detailed information for a single detected stop by its stop_id.
    """
    stmt = select(Stop).where(Stop.id == stop_id)
    result = await db.execute(stmt)
    stop = result.scalar_one_or_none()
    
    if not stop:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, 
            detail=f"Stop with ID {stop_id} not found"
        )
    return stop