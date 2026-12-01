from fastapi import APIRouter, HTTPException, status, Depends
from sqlalchemy.ext.asyncio import AsyncSession
from app.schemas.service_area import ServiceAreaRequest
from app.schemas.service_area import FeatureCollection
from app.services.service_area.service_area_service import ServiceAreaService
from app.database import get_db
from app.core.security import verify_api_key
from app.models.api_key import ApiKey

router = APIRouter(prefix="/service-area", tags=["4. Nearest Client Seggestions"])

@router.post("", response_model=FeatureCollection, summary="Isochrone and Isodistance polygon generation using OSRM Table API",
              status_code=status.HTTP_200_OK,
              dependencies=[Depends(verify_api_key)])
async def calculate_service_area(
    request: ServiceAreaRequest,
    db: AsyncSession = Depends(get_db)
):
    """
    Generate concentric GeoJSON service area polygons
    based on OSRM distance or duration.
    """
    try:
        service = ServiceAreaService(db)

        geojson = await service.generate_service_areas(request)

        return geojson

    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to calculate service area: {str(e)}"
        ) from e

