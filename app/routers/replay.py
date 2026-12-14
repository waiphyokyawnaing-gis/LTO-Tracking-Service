
from datetime import date
from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Query
)
from sqlalchemy.ext.asyncio import AsyncSession
from app.database import get_db
from app.services.replay.tracking_replay_service import (
    TrackingReplayService
)
from app.core.security import verify_api_key

router = APIRouter(
    prefix="/tracking",
    tags=["3. Route Replay API"]
)


@router.get(
    "/route-replay/{personTracked}/{replayDate}",
    dependencies=[Depends(verify_api_key)],
    summary="Generate Tracking Route Replay with Interpolated GPS Points",
    description="""
    ### Historical Route Replay API

Reconstructs historical field staff movements using GPS tracking records and road-network route geometry.

Generates interpolated GPS tracking points to provide continuous route visualization, even when incoming tracking intervals are irregular or contain missing location updates.

**Features:**
- Retrieve historical GPS tracking records.
- Reconstruct actual travel routes.
- Match GPS locations against road-network geometry.
- Interpolate missing GPS points along route geometry.
- Configure replay intervals and maximum GPS gap thresholds.
- Support smooth historical route playback and visualization.

Designed for historical movement analysis, route reconstruction, and playback of LTO field staff tracking activities.
    """,
)
async def get_tracking_route_replay(

    personTracked: int,

    replayDate: date,

    interval_seconds: int = Query(
        default=10,
        ge=1,
        le=120
    ),

    max_gap_seconds: int = Query(
        default=300,
        ge=1
    ),

    db: AsyncSession = Depends(get_db)

):

    try:

        service = TrackingReplayService(db)

        data = await service.generate_replay(

            person_tracked=personTracked,

            replay_date=replayDate,

            interval_seconds=interval_seconds,

            max_gap_seconds=max_gap_seconds
        )

        if not data["replay"]["points"]:

            raise HTTPException(
                status_code=404,
                detail="No tracking records found."
            )

        return {
            "success": True,
            "message": "Tracking route replay generated successfully",
            "data": data
        }

    except HTTPException:
        raise

    except ValueError as exc:

        raise HTTPException(
            status_code=400,
            detail=str(exc)
        )

    except Exception as exc:

        raise HTTPException(
            status_code=500,
            detail="Failed to generate tracking route replay."
        ) from exc
