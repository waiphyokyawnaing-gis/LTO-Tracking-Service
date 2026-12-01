from fastapi import APIRouter, Depends, HTTPException, Path
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session
from uuid import UUID
from typing import Dict, Any
from app.database import get_db
from app.schemas.route_plan import (
    CreateRoutePlanRequest,
    AddPlanStopsRequest,
    ReviewPlansRequest, 
    RoutePreviewResponse, 
    RouteConfirmRequest,
    RoutePlanCreateResponse,
    PlanAuditRequest
)
from app.services.route_plan.route_plan_service import RoutePlanService
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.security import verify_api_key
from app.models.api_key import ApiKey


router = APIRouter(prefix="/route-plan", tags=["5. Route Plan API"])


#Help
async def get_route_plan_service(
    db: AsyncSession = Depends(get_db),
):
    return RoutePlanService(db=db)

@router.post("", 
             response_model=RoutePlanCreateResponse,
             dependencies=[Depends(verify_api_key)])
async def create_route_plan(request: CreateRoutePlanRequest, 
                            db: AsyncSession = Depends(get_db),
                            ):

        service = RoutePlanService(db)
    
        return await service.create_plan(
            lto_id= request.lto_id, 
            data=request)
# ==========================================
# 1. PREVIEW (No Database Interaction)
# ==========================================
@router.post("/preview", 
             response_model=RoutePreviewResponse,
             dependencies=[Depends(verify_api_key)])
async def preview_route(request: AddPlanStopsRequest,
                        service: RoutePlanService = Depends(
                                get_route_plan_service
                            ),
                        ):
    """
    Step 1: Calculates a route and returns a preview without saving to the database.
    Dynamically calculates aggregates and identifies sequence changes.
    """
    try:
        preview = await service.generate_route_preview(request)
        return preview
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Failed to generate preview: {str(e)}")
# ==========================================
# 2. CONFIRM (Atomic Database Transaction)
# ==========================================
@router.post("/confirm", dependencies=[Depends(verify_api_key)])
async def confirm_route(
    request: RouteConfirmRequest, 
    db: AsyncSession = Depends(get_db)
):
    """
    Step 2: Persists the approved preview into tbl_lto_plan_stops and 
    tbl_lto_plan_route_segment in a single atomic transaction.
    """
    try:

        service = RoutePlanService(
            db=db
        )

        result = await service.confirm_route_plan(
            request=request
        )

        return {
            "status": "success",
            "data": result,
        }
    
    except ValueError as ve:

        raise HTTPException(
            status_code=400,
            detail=str(ve),
        )

    except Exception as e:

        # For debugging, temporarily expose the real error
        print(
            "CONFIRM API ERROR:",
            type(e).__name__,
            str(e),
        )

        raise HTTPException(
            status_code=500,
            detail="Database transaction failed during confirmation.",
        )
# ==========================================
# 3. SUBMIT TO LEADER
# ==========================================
@router.post("/{plan_id}/submit", dependencies=[Depends(verify_api_key)])
async def submit_route_plan(
    plan_id: UUID = Path(
        ...,
        description="The ID of the confirmed plan"
    ),
    db: AsyncSession = Depends(get_db)
):
    try:

        service = RoutePlanService(
            db=db
        )

        result = await service.submit_plan(
            plan_id=plan_id
        )

        return {
            "status": "success",
            "message": (
                f"Plan {plan_id} "
                f"submitted successfully."
            ),
            "result": result
        }

    except ValueError as e:

        raise HTTPException(
            status_code=400,
            detail=str(e)
        )

    except Exception as e:

        raise HTTPException(
            status_code=500,
            detail=str(e)
        )
# ==========================================
# 4. LEADER ACTIONS (Approve / Reject)
# ==========================================
@router.patch("/{plan_id}/stops/{stop_id}/review_stops", dependencies=[Depends(verify_api_key)])
async def review_multiple_stops( request: PlanAuditRequest, 
                                db: AsyncSession = Depends(get_db)):
    # Note: Leader authorization dependency should be applied here
            try:
                service = RoutePlanService(db)
    # We await the service because it now recalculates the route with OSRM
                updated_stop = await service.review_stops(request.leader_id,
                                                         request.plan_id, 
                                                         request.stop_list)
    
                return {
                            "status": "success",
                            "result": updated_stop
                        }
    
            except ValueError as e:
        
                raise HTTPException(
                    status_code=400,
                    detail=str(e)
                )
        
            except Exception as e:
        
                raise HTTPException(
                    status_code=500,
                    detail=str(e)
                )
# ==========================================
# 6. APPROVE ENTIRE PLAN BY LEADER
# ==========================================
@router.post("/{plan_id}/approve", dependencies=[Depends(verify_api_key)])
async def approve_entire_plan(
    leader_id: int,
    plan_id: UUID = Path(...),
    db: Session = Depends(get_db)
):
    """
    Step 5b: Leader approves the entire route plan.
    """
    try:
        service = RoutePlanService(db)

        approve_plan = await service.approve_plan(
                                                    leader_id = leader_id,
                                                    plan_id= plan_id)
    
        return {"status": "success", 
                "message": "Plan approved.",
                "result": approve_plan}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))
# ==========================================
# 7. LEADER REVIEW (Fetch Details)
# ==========================================
@router.post("/review/{lto_ids}", dependencies=[Depends(verify_api_key)])
async def review_route_plans(
    request: ReviewPlansRequest,
    db: AsyncSession = Depends(get_db),
):
    """
    Leader reviews multiple LTO route plans.
    """

    try:

        service = RoutePlanService(
            db=db
        )

        result = await service.review_plans(
            lto_ids=request.lto_ids
        )

        return {
            "status": "success",
            "data": result,
        }

    except ValueError as e:

        raise HTTPException(
            status_code=400,
            detail=str(e)
        )

    except Exception as e:

        raise HTTPException(
            status_code=500,
            detail=str(e)
        )
# ==========================================
# 8. LEADER REVIEW EACH PLAN 
# ==========================================
@router.get("/{plan_id}/map", dependencies=[Depends(verify_api_key)])
async def get_plan_map(
    plan_id: UUID,
    db: AsyncSession = Depends(get_db),
):
    try:

        service = RoutePlanService(
            db=db
        )

        result = await service.get_plan_map(
            plan_id=plan_id
        )

        return {
            "status": "success",
            "data": result,
        }

    except ValueError as e:

        raise HTTPException(
            status_code=404,
            detail=str(e)
        )

    except Exception as e:

        raise HTTPException(
            status_code=500,
            detail=str(e)
        )
# ==========================================
# 9. GET INDIVIDUAL STOPS
# ==========================================
@router.get(
    "/route-plans/{plan_id}/stops/{stop_id}", dependencies=[Depends(verify_api_key)]
)
async def get_route_plan_stop(
    plan_id: UUID,
    stop_id: int,
    db: AsyncSession = Depends(get_db),
):
    """
    Get individual stop information and
    its adjacent route segments.
    """

    try:

        service = RoutePlanService(
            db=db
        )

        result = await service.get_plan_stop(
            plan_id=plan_id,
            stop_id=stop_id,
        )

        return {
            "status": "success",
            "data": result,
        }

    except ValueError as e:

        raise HTTPException(
            status_code=404,
            detail=str(e),
        )

    except Exception as e:

        raise HTTPException(
            status_code=500,
            detail=str(e),
        )