from sqlalchemy import select, func, update, delete
from sqlalchemy.ext.asyncio import AsyncSession
from datetime import date, datetime
import json
from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError
from uuid import uuid4, UUID
from app.models.route_plan import LtoPlanStop, LtoPlanRouteSegment
from app.repositories.route_plan_repo.proposal_repository import ProposalRepository
from app.core.constants import (
                                                StopType, RouteMode, TravelMode,
                                                PlanStopStatus, PlanStatus,
                                                HomeLocationStatus)
from app.schemas.route_plan import (
                                                AddPlanStopsRequest, RoutePreviewResponse,
                                                RouteConfirmRequest, StopStatus
                                            )
from app.route_engines.travel_mode.factory import get_route_finder
from app.repositories.route_plan_repo.proposal_repository import (
                                                    ProposalRepository, 
                                                    calculate_visit_duration
                                                    )
from app.repositories.route_plan_repo.plan_stop_repository import PlanStopRepository
from app.repositories.route_plan_repo.plan_segment_repository import PlanSegmentRepository
from app.config import settings



class RoutePlanService:
    def __init__(self, db: AsyncSession):
        self.db = db
        self.proposal_repository = ProposalRepository(db=db)
        self.plan_stop_repository = PlanStopRepository(db=db)
        self.plan_segment_repository = PlanSegmentRepository(db=db)
    
    async def get_plan(
        self,
        plan_id: UUID,
    ):
        """
        Get a single route plan by plan_id.

        Returns:
            LtoRoutePlan | None
        """

        stmt = (
            select(LtoPlanStop)
            .where(
                LtoPlanStop.plan_id == plan_id
            )
        )

        result = await self.db.execute(stmt)

        return result.scalar_one_or_none()


    async def get_plan_stops(self, plan_id):

        stmt = (
            select(
                LtoPlanStop.lto_id,
                LtoPlanStop.sequence_no,
                LtoPlanStop.selection_order,
                LtoPlanStop.travel_mode,
                LtoPlanStop.latitude,
                LtoPlanStop.longitude,
            )
            .where(
                LtoPlanStop.plan_id == plan_id
            )
            .order_by(
                LtoPlanStop.sequence_no
            )
        )

        result = await self.db.execute(stmt)

        rows = result.all()

        return [
            {   
                "lto_id": row.lto_id,
                "sequence_no": row.sequence_no,
                "selection_order": row.selection_order,
                "travel_mode": row.travel_mode,
                "latitude": row.latitude,
                "longitude": row.longitude,
            }
            for row in rows
        ]
#                _                               _   _               _     
#      /\  /\___| |_ __   ___ _ __    /\/\   ___| |_| |__   ___   __| |___ 
#     / /_/ / _ \ | '_ \ / _ \ '__|  /    \ / _ \ __| '_ \ / _ \ / _` / __|
#    / __  /  __/ | |_) |  __/ |    / /\/\ \  __/ |_| | | | (_) | (_| \__ \
#    \/ /_/ \___|_| .__/ \___|_|    \/    \/\___|\__|_| |_|\___/ \__,_|___/
#                 |_|                                                         
    async def get_last_sequence_no(
            self,
            plan_id,
        ) -> int:

            stmt = (
                select(
                    func.max(
                        LtoPlanStop.sequence_no
                    )
                )
                .where(
                    LtoPlanStop.plan_id == plan_id
                )
            )

            result = await self.db.execute(stmt)

            last_sequence_no = result.scalar_one_or_none()

            return (
                last_sequence_no
                if last_sequence_no is not None
                else -1
            )

    def _combine_segment_geometry(
        self,
        segments: list[dict],
    ) -> str:

        if not segments:
            return "SRID=4326;LINESTRING EMPTY"

        if len(segments) == 1:
            return segments[0]["geom_wkt"]

        # If a routing finder returns multiple pieces,
        # combine them here.
        return segments[0]["geom_wkt"]
#       ___               _           ___ _             
#      / __\ __ ___  __ _| |_ ___    / _ \ | __ _ _ __  
#     / / | '__/ _ \/ _` | __/ _ \  / /_)/ |/ _` | '_ \ 
#    / /__| | |  __/ (_| | ||  __/ / ___/| | (_| | | | |
#    \____/_|  \___|\__,_|\__\___| \/    |_|\__,_|_| |_|
#                                                                                                                    
    async def create_plan(
                            self,
                            lto_id: int,
                            data,
                        ):

        # ==========================================
        # 1. Check whether today's plan already exists
        # ==========================================

        result = await self.db.execute(
            select(LtoPlanStop)
            .where(
                LtoPlanStop.lto_id == lto_id,
                LtoPlanStop.plan_date == data.plan_date,
            )
        )

        existing_plan = result.scalar_one_or_none()


        if existing_plan:
            raise HTTPException(
                status_code=409,
                detail=(
                    f"You already created a plan "
                    f"for {data.plan_date}."
                ),
            )

        # ==========================================
        # 2. Create START point
        # ==========================================

        new_plan = LtoPlanStop(
            lto_id=lto_id,
            plan_id=uuid4(),
            plan_date=data.plan_date,
            stop_type=StopType.START,
            sequence_no=0,
            selection_order=0,
            latitude=data.start_location.latitude,
            longitude=data.start_location.longitude,
            travel_mode=data.travel_mode,
            stop_status=PlanStopStatus.PENDING,
            route_mode=RouteMode.LTO_ORDER,
            plan_status=PlanStatus.DRAFT,
        )

        self.db.add(new_plan)

        # ==========================================
        # 3. Save
        # ==========================================

        try:
            await self.db.commit()
            await self.db.refresh(new_plan)

        except IntegrityError:
            await self.db.rollback()

            raise HTTPException(
                status_code=409,
                detail=(
                    f"You already created a plan "
                    f"for {data.plan_date}."
                ),
            )

        return new_plan
#       __             _           ___                _               
#      /__\ ___  _   _| |_ ___    / _ \_ __ _____   _(_) _____      __
#     / \/// _ \| | | | __/ _ \  / /_)/ '__/ _ \ \ / / |/ _ \ \ /\ / /
#    / _  \ (_) | |_| | ||  __/ / ___/| | |  __/\ V /| |  __/\ V  V / 
#    \/ \_/\___/ \__,_|\__\___| \/    |_|  \___| \_/ |_|\___| \_/\_/  
#                                                                                                                                                                                                                                       
    async def generate_route_preview(
            self,
            request: AddPlanStopsRequest,
        ) -> RoutePreviewResponse:

            # =========================================================
            # 1. Get existing route plan
            # =========================================================

            route_plan = await self.get_plan_stops(
                request.plan_id
            )

            if not route_plan:
                raise ValueError(
                    f"Route plan {request.plan_id} not found"
                )

            # Existing plan's LTO
            lto_id = route_plan[0]["lto_id"]

            # Existing travel mode
            travel_mode = route_plan[0]["travel_mode"]

            # Last existing point
            last_point = max(
                route_plan,
                key=lambda x: x["sequence_no"]
            )

            # =========================================================
            # 2. Prepare selected contracts
            # =========================================================

            if not request.contract_list:
                raise ValueError(
                    "At least one contract is required"
                )

            contracts = []

            for selected_stop in request.contract_list:

                contract_id = selected_stop.contract_id

                location = await self.proposal_repository.get_contract_location(
                            lto_id=lto_id,
                            contract_id=contract_id,
                        )

                if location is None:
                    raise ValueError(
                        f"Contract {contract_id} not found"
                    )

                latitude = location["contract_lat"]
                longitude = location["contract_lon"]
                loc_status = location["home_status"]

                if latitude is None or longitude is None:
                    raise ValueError(
                        f"Contract {contract_id} "
                        "has no valid home location"
                    )

                contracts.append(
                    {
                        "contract_id": contract_id,

                        # User-selected order
                        "selection_order":
                            selected_stop.selection_order,

                        "latitude": latitude,
                        "longitude": longitude,

                        "home_location_status":
                            loc_status,
                    }
                )

            # =========================================================
            # 3. Prepare coordinates
            #
            # OSRM uses:
            # (longitude, latitude)
            #
            # Index 0 = existing last plan point
            # Index 1..N = selected contracts
            # =========================================================

            coordinates = [
                (
                    last_point["longitude"],
                    last_point["latitude"],
                )
            ]

            for contract in contracts:

                coordinates.append(
                    (
                        contract["longitude"],
                        contract["latitude"],
                    )
                )

            # =========================================================
            # 4. Get route finder
            # =========================================================

            route_finder = get_route_finder(
                travel_mode
            )

            optimize = (
                request.route_mode
                == RouteMode.OPTIMIZED
            )

            # =========================================================
            # 5. Calculate route
            # =========================================================

            # BusWalkRouteFinder needs DB.
            # Other route finders don't.
            if travel_mode == "BUS_WALKING":
                route_result = (
                    await route_finder.calculate_route(
                        db=self.db,
                        coordinates=coordinates,
                        optimize=optimize,
                    )
                )

            else:
                route_result = (
                    await route_finder.calculate_route(
                        coordinates=coordinates,
                        optimize=optimize,
                    )
                )

            # =========================================================
            # 6. Build stops
            # =========================================================

            stops = []

            total_visit_duration = 0

            sequence_changed = False

            # ---------------------------------------------------------
            # START
            # ---------------------------------------------------------

            stops.append({
                "stop_type": StopType.START,
                "selection_order": last_point["selection_order"],
                "sequence_no": last_point["sequence_no"],
                "latitude": last_point["latitude"],
                "longitude": last_point["longitude"],
                "visit_duration_sec": 0,
            })
            # =========================================================
            # 7. Map optimized indices back to contracts
            # =========================================================

            optimized_indices = route_result.get(
                "optimized_indices",
                list(range(len(coordinates)))
            )

            # Example:
            #
            # coordinates:
            #
            # 0 = START
            # 1 = Contract A
            # 2 = Contract B
            # 3 = Contract C
            #
            # optimized_indices:
            #
            # [0, 2, 1, 3]
            #
            # means:
            #
            # START
            # Contract B
            # Contract A
            # Contract C

            for sequence_no, original_index in enumerate(
                optimized_indices[1:],
                start=1,
            ):

                # coordinates index 1 corresponds
                # to contracts[0]
                contract_index = original_index - 1

                if (
                    contract_index < 0
                    or contract_index >= len(contracts)
                ):
                    raise ValueError(
                        f"Invalid optimized index: "
                        f"{original_index}"
                    )

                contract = contracts[
                    contract_index
                ]

                selection_order = (
                    contract["selection_order"]
                )

                # -----------------------------------------------------
                # Check whether optimization changed order
                # -----------------------------------------------------

                if selection_order != sequence_no:
                    sequence_changed = True

                # -----------------------------------------------------
                # Visit duration
                # -----------------------------------------------------

                visit_duration = (
                    calculate_visit_duration(
                        contract[
                            "home_location_status"
                        ]
                    )
                )

                total_visit_duration += (
                    visit_duration
                )

                # -----------------------------------------------------
                # Stop
                # -----------------------------------------------------

                stops.append({
                    "stop_type": StopType.CONTRACT,

                    "contract_id": contract["contract_id"],

                    "selection_order": selection_order,

                    "sequence_no": sequence_no,

                    "latitude": contract["latitude"],

                    "longitude": contract["longitude"],

                    "home_location_status": loc_status,

                    "visit_duration_sec": visit_duration,
                })

            # =========================================================
            # 8. Calculate route totals
            # =========================================================

            segments = route_result.get(
                "segments",
                []
            )

            total_distance_m = sum(
                float(
                    segment.get(
                        "distance_m",
                        0
                    )
                )
                for segment in segments
            )

            total_travel_duration_sec = sum(
                int(
                    segment.get(
                        "duration_sec",
                        0
                    )
                )
                for segment in segments
            )

            total_duration_sec = (
                total_travel_duration_sec
                + total_visit_duration
            )

            # =========================================================
            # 9. Response
            # =========================================================

            return RoutePreviewResponse(
                lto_id= lto_id,

                plan_id=str(request.plan_id),

                travel_mode= travel_mode,

                route_mode=request.route_mode,

                sequence_changed=sequence_changed,

                total_distance_m=total_distance_m,

                total_travel_duration_sec=(
                    total_travel_duration_sec
                ),

                total_visit_duration_sec=(
                    total_visit_duration
                ),

                total_duration_sec=(
                    total_duration_sec
                ),

                stops=stops,

                segments=segments,
            )
#       __             _           ___             __ _                
#      /__\ ___  _   _| |_ ___    / __\___  _ __  / _(_)_ __ _ __ ___  
#     / \/// _ \| | | | __/ _ \  / /  / _ \| '_ \| |_| | '__| '_ ` _ \ 
#    / _  \ (_) | |_| | ||  __/ / /__| (_) | | | |  _| | |  | | | | | |
#    \/ \_/\___/ \__,_|\__\___| \____/\___/|_| |_|_| |_|_|  |_| |_| |_|
#                                                                                                                                   
    async def confirm_route_plan(
        self,
        request: RouteConfirmRequest,
    ):
        """
        Confirm a route preview and save the new route stops
        and route segments.

        Existing START stop is reused.
        New CONTRACT stops are inserted.
        """

        try:

            # =====================================================
            # 1. Determine START sequence
            # =====================================================

            if not request.stops:
                raise ValueError(
                    "No stops were provided."
                )

            start_stop = request.stops[0]

            if start_stop.stop_type != StopType.START:
                raise ValueError(
                    "First stop must be START."
                )

            start_sequence = start_stop.sequence_no

            # =====================================================
            # 2. Find existing START stop
            # =====================================================

            stmt = (
                select(LtoPlanStop)
                .where(
                    LtoPlanStop.plan_id == request.plan_id,
                    LtoPlanStop.sequence_no == start_sequence,
                    # LtoPlanStop.stop_type == StopType.START,
                )
            )

            result = await self.db.execute(stmt)

            existing_start = result.scalar_one_or_none()

            if existing_start is None:
                raise ValueError(
                    f"Existing START stop with sequence "
                    f"{start_sequence} was not found for "
                    f"plan {request.plan_id}"
                )

            # =====================================================
            # 3. Prepare NEW contract stops
            # =====================================================

            stop_models = []

            for stop in request.stops:

                # -----------------------------------------------
                # Existing START
                # -----------------------------------------------

                if stop.stop_type == StopType.START:
                    continue

                # -----------------------------------------------
                # Calculate new sequence
                # -----------------------------------------------

                new_sequence = (
                    start_sequence
                    + stop.sequence_no
                )

                # -----------------------------------------------
                # Home location status
                # -----------------------------------------------

                home_status = None

                if stop.home_location_status is not None:

                    if isinstance(
                        stop.home_location_status,
                        HomeLocationStatus,
                    ):
                        home_status = (
                            stop.home_location_status.value
                        )
                    else:
                        home_status = (
                            HomeLocationStatus(
                                stop.home_location_status
                            ).value
                        )

                # -----------------------------------------------
                # Create stop model
                # -----------------------------------------------

                stop_model = LtoPlanStop(

                    plan_id=request.plan_id,

                    lto_id=request.lto_id,

                    plan_date=date.today(),

                    stop_type=stop.stop_type,

                    selection_order=(
                        stop.selection_order
                    ),

                    sequence_no=new_sequence,

                    contract_id=stop.contract_id,

                    latitude=stop.latitude,

                    longitude=stop.longitude,

                    home_location_status=home_status,

                    visit_duration_sec=(
                        stop.visit_duration_sec
                    ),

                    stop_status=PlanStopStatus.PENDING,

                    travel_mode=request.travel_mode,

                    route_mode=request.route_mode,

                    plan_status=PlanStatus.DRAFT,
                )

                stop_models.append(
                    stop_model
                )

            # =====================================================
            # 4. Insert NEW stops
            # =====================================================

            if stop_models:

                stop_repo = PlanStopRepository(
                    db=self.db
                )

                await stop_repo.bulk_create(
                    stop_models
                )

            # =====================================================
            # 5. Build COMPLETE sequence → stop_id map
            # =====================================================

            # IMPORTANT:
            # Start with EXISTING START stop.

            stop_id_map = {
                existing_start.sequence_no:
                    existing_start.plan_stop_id
            }

            # Add newly created contract stops.

            for stop in stop_models:

                stop_id_map[
                    stop.sequence_no
                ] = stop.plan_stop_id

            # Example:
            #
            # {
            #     0: 1001,   # existing START
            #     1: 1002,   # new contract
            #     2: 1003,   # new contract
            #     3: 1004    # new contract
            # }

            # =====================================================
            # 6. Prepare route segments
            # =====================================================

            segment_models = []

            for segment in request.segments:

                segment_sequence = (
                    segment.sequence_no
                )

                route_sequence = (
                    segment_sequence + start_sequence
                )
                # -----------------------------------------------
                # Segment 1:
                #
                # START → Contract 1
                #
                # Segment 2:
                #
                # Contract 1 → Contract 2
                # -----------------------------------------------

                from_sequence = (
                    start_sequence
                    + segment_sequence
                    - 1
                )

                to_sequence = (
                    start_sequence
                    + segment_sequence
                )

                # -----------------------------------------------
                # Validate source
                # -----------------------------------------------

                if from_sequence not in stop_id_map:

                    raise ValueError(
                        f"Source stop with sequence "
                        f"{from_sequence} not found"
                    )

                # -----------------------------------------------
                # Validate destination
                # -----------------------------------------------

                if to_sequence not in stop_id_map:

                    raise ValueError(
                        f"Destination stop with sequence "
                        f"{to_sequence} not found"
                    )

                from_id = stop_id_map[
                    from_sequence
                ]

                to_id = stop_id_map[
                    to_sequence
                ]

                # -----------------------------------------------
                # Travel mode
                # -----------------------------------------------

                travel_mode = (
                    segment.travel_mode
                    if hasattr(
                        segment,
                        "travel_mode",
                    )
                    else request.travel_mode
                )

                # If Enum, store its value.
                if hasattr(
                    travel_mode,
                    "value",
                ):
                    travel_mode = (
                        travel_mode.value
                    )

                # -----------------------------------------------
                # Create segment
                # -----------------------------------------------

                segment_model = LtoPlanRouteSegment(

                    plan_id=request.plan_id,

                    sequence_no=(
                        route_sequence 
                    ),

                    from_stop_id=from_id,

                    to_stop_id=to_id,

                    travel_mode=travel_mode,

                    distance_m=(
                        segment.distance_m
                    ),

                    duration_sec=(
                        segment.duration_sec
                    ),

                    geom=segment.geom_wkt,
                )

                segment_models.append(
                    segment_model
                )

            # =====================================================
            # 7. Insert segments
            # =====================================================

            if segment_models:

                segment_repo = PlanSegmentRepository(
                    db=self.db
                )

                await segment_repo.bulk_create(
                    segment_models
                )

            # =====================================================
            # 8. Commit
            # =====================================================

            await self.db.commit()

            return {
                "plan_id": str(
                    request.plan_id
                ),
                "status": "CONFIRMED",
            }

        except Exception as e:

            await self.db.rollback()

            print(
                "========================================"
            )
            print(
                "CONFIRM ROUTE PLAN ERROR"
            )
            print(
                "========================================"
            )
            print(
                type(e).__name__
            )
            print(
                str(e)
            )
            print(
                "========================================"
            )

            raise
#               _               _ _           _             
#     ___ _   _| |__  _ __ ___ (_) |_   _ __ | | __ _ _ __  
#    / __| | | | '_ \| '_ ` _ \| | __| | '_ \| |/ _` | '_ \ 
#    \__ \ |_| | |_) | | | | | | | |_  | |_) | | (_| | | | |
#    |___/\__,_|_.__/|_| |_| |_|_|\__| | .__/|_|\__,_|_| |_|
#                                      |_|                                                                                                                                                        \__|                              
    async def submit_plan(
        self,
        plan_id: UUID,
    ):
        """
        Submit a route plan.

        Validation rules:

            MIN_DURATION_FOR_ROUTE_PROPOSE
                <=
            total travel duration + total visit duration
                <=
            MAX_DURATION_FOR_ROUTE_PROPOSE

            AND

            stop count > MIN_STOP_COUNT_FOR_ROUTE_PROPOSE

        Only after all validations pass:

            DRAFT -> SUBMITTED
        """

        try:

            # =====================================================
            # 1. Load all stops belonging to the plan
            # =====================================================

            stmt = (
                select(LtoPlanStop)
                .where(
                    LtoPlanStop.plan_id == plan_id
                )
                .order_by(
                    LtoPlanStop.sequence_no
                )
            )

            result = await self.db.execute(stmt)

            stops = result.scalars().all()

            if not stops:
                raise ValueError(
                    f"Route plan {plan_id} not found."
                )

            # =====================================================
            # 2. Check current plan status
            # =====================================================
            
            current_status = stops[0].plan_status

            if current_status != PlanStatus.DRAFT:

                raise ValueError(
                    f"Plan {plan_id} cannot be submitted. "
                    f"Current status is "
                    f"{current_status.value if hasattr(current_status, 'value') else current_status}."
                )

            # =====================================================
            # 3. Calculate stop count
            # =====================================================
            submitted_at = datetime.utcnow()
            stop_count = len(stops)

            if (
                stop_count
                <= settings.MIN_STOP_COUNT_FOR_ROUTE_PROPOSE
            ):

                raise ValueError(
                    f"Route plan must contain more than "
                    f"{settings.MIN_STOP_COUNT_FOR_ROUTE_PROPOSE} "
                    f"stops. Current stop count: {stop_count}."
                )

            # =====================================================
            # 4. Calculate total visit duration
            # =====================================================

            total_visit_duration_sec = sum(
                stop.visit_duration_sec or 0
                for stop in stops
            )

            # =====================================================
            # 5. Get route segment durations
            # =====================================================
            segment_stmt = (
                select(LtoPlanRouteSegment)
                .where(
                    LtoPlanRouteSegment.plan_id
                    == plan_id
                )
            )

            segment_result = await self.db.execute(
                segment_stmt
            )

            segments = segment_result.scalars().all()

            if not segments:

                raise ValueError(
                    f"Route plan {plan_id} has no route segments."
                )

            # =====================================================
            # 6. Calculate total travel duration
            # =====================================================

            total_travel_duration_sec = sum(
                segment.duration_sec or 0
                for segment in segments
            )

            # =====================================================
            # 7. Calculate total route duration
            # =====================================================

            total_duration_sec = (
                total_travel_duration_sec
                + total_visit_duration_sec
            )

            # =====================================================
            # 8. Get configured limits
            # =====================================================

            min_duration = (
                settings.MIN_DURATION_FOR_ROUTE_PROPOSE
            )

            max_duration = (
                settings.MAX_DURATION_FOR_ROUTE_PROPOSE
            )

            # =====================================================
            # 9. Validate minimum duration
            # =====================================================

            if total_duration_sec < min_duration:

                raise ValueError(
                    f"Total route duration is too short. "
                    f"Minimum required: "
                    f"{min_duration / 3600:.1f} hours. "
                    f"Current duration: "
                    f"{total_duration_sec / 3600:.2f} hours."
                )

            # =====================================================
            # 10. Validate maximum duration
            # =====================================================

            if total_duration_sec > max_duration:

                raise ValueError(
                    f"Total route duration exceeds the maximum. "
                    f"Maximum allowed: "
                    f"{max_duration / 3600:.1f} hours. "
                    f"Current duration: "
                    f"{total_duration_sec / 3600:.2f} hours."
                )

            # =====================================================
            # 11. Update ALL stops
            # =====================================================

            update_stmt = (
                update(LtoPlanStop)
                .where(
                    LtoPlanStop.plan_id == plan_id
                )
                .values(
                    plan_status=PlanStatus.SUBMITTED,
                    submitted_at=submitted_at
                )
            )

            update_result = await self.db.execute(
                update_stmt
            )

            updated_count = update_result.rowcount

            if updated_count == 0:

                raise ValueError(
                    f"No stops found for plan {plan_id}."
                )

            # =====================================================
            # 12. Commit
            # =====================================================

            await self.db.commit()

            # =====================================================
            # 13. Return summary
            # =====================================================

            return {
                "plan_id": str(plan_id),

                "status": (
                    PlanStatus.SUBMITTED
                ),

                "stop_count": stop_count,

                "updated_stop_count": (
                    updated_count
                ),

                "total_travel_duration_sec": (
                    total_travel_duration_sec
                ),

                "total_visit_duration_sec": (
                    total_visit_duration_sec
                ),

                "total_duration_sec": (
                    total_duration_sec
                ),

                "total_duration_hours": round(
                    total_duration_sec / 3600,
                    2
                ),

                "min_duration_hours": (
                    min_duration / 3600
                ),

                "max_duration_hours": (
                    max_duration / 3600
                ),

                "submitted_at": (
                    submitted_at
                ),
            }

        except Exception:

            await self.db.rollback()

            raise
#       __            _                 __ _                  
#      /__\ _____   _(_) _____      __ / _\ |_ ___  _ __  ___ 
#     / \/// _ \ \ / / |/ _ \ \ /\ / / \ \| __/ _ \| '_ \/ __|
#    / _  \  __/\ V /| |  __/\ V  V /  _\ \ || (_) | |_) \__ \
#    \/ \_/\___| \_/ |_|\___| \_/\_/   \__/\__\___/| .__/|___/
#                                                  |_|        
    async def review_stops(
        self,
        leader_id: int,
        plan_id: UUID,
        stop_list: list[StopStatus],
    ):
        """
        Leader audits multiple stops.

        APPROVED:
            - Update stop_status to APPROVED
            - Set checked_by

        REJECTED:
            - Update stop_status to REJECTED
            - Set checked_by
            - Delete existing route segments
            - Rebuild route using remaining active stops

        All changes are committed as one transaction.
        """

        try:

            # =====================================================
            # 1. Validate request
            # =====================================================

            if not stop_list:
                raise ValueError(
                    "stop_list cannot be empty."
                )

            # -----------------------------------------------------
            # Build:
            #
            # {
            #     plan_stop_id: status
            # }
            # -----------------------------------------------------

            requested_status = {}

            for item in stop_list:

                stop_id = item.stop_plan_id
                status = item.stop_status

                if stop_id in requested_status:
                    raise ValueError(
                        f"Duplicate stop ID: {stop_id}"
                    )

                requested_status[stop_id] = status

            # =====================================================
            # 2. Load all stops belonging to this plan
            # =====================================================

            stmt = (
                select(LtoPlanStop)
                .where(
                    LtoPlanStop.plan_id == plan_id
                )
                .order_by(
                    LtoPlanStop.sequence_no
                )
            )

            result = await self.db.execute(stmt)

            stops = result.scalars().all()

            if not stops:
                raise ValueError(
                    f"Plan {plan_id} has no stops."
                )

            # =====================================================
            # 3. Validate stop IDs
            # =====================================================

            existing_ids = {
                stop.plan_stop_id
                for stop in stops
            }

            requested_ids = set(
                requested_status.keys()
            )

            invalid_ids = (
                requested_ids - existing_ids
            )

            if invalid_ids:
                raise ValueError(
                    f"Stops not found in plan: "
                    f"{sorted(invalid_ids)}"
                )

            # =====================================================
            # 4. Validate START stop
            # =====================================================

            for stop in stops:

                if (
                    stop.plan_stop_id in requested_ids
                    and stop.stop_type == StopType.START
                ):

                    status = requested_status[
                        stop.plan_stop_id
                    ]

                    if status == PlanStopStatus.REJECTED:

                        raise ValueError(
                            "START stop cannot be rejected."
                        )

            # =====================================================
            # 5. Update requested stop statuses
            # =====================================================

            rejected_ids = set()
            approved_ids = set()

            for stop in stops:

                if stop.plan_stop_id not in requested_ids:
                    continue

                new_status = requested_status[
                    stop.plan_stop_id
                ]

                # ---------------------------------------------
                # APPROVED
                # ---------------------------------------------

                if new_status == PlanStopStatus.APPROVED:

                    stop.stop_status = (
                        PlanStopStatus.APPROVED
                    )

                    stop.checked_by = leader_id

                    approved_ids.add(
                        stop.plan_stop_id
                    )

                # ---------------------------------------------
                # REJECTED
                # ---------------------------------------------

                elif new_status == PlanStopStatus.REJECTED:

                    stop.stop_status = (
                        PlanStopStatus.REJECTED
                    )

                    stop.checked_by = leader_id

                    rejected_ids.add(
                        stop.plan_stop_id
                    )

                else:

                    raise ValueError(
                        f"Unsupported stop status "
                        f"'{new_status}' for stop "
                        f"{stop.plan_stop_id}"
                    )

            # =====================================================
            # 6. If there are NO rejected stops
            # =====================================================
            #
            # Only status updates are required.
            #
            # No route regeneration.
            #
            # =====================================================

            if not rejected_ids:

                await self.db.commit()

                return {
                    "plan_id": str(plan_id),

                    "approved_stop_ids": sorted(
                        approved_ids
                    ),

                    "rejected_stop_ids": [],

                    "approved_count": len(
                        approved_ids
                    ),

                    "rejected_count": 0,

                    "status": "AUDITED",
                }

            # =====================================================
            # 7. Get remaining active stops
            # =====================================================

            active_stops = [
                stop
                for stop in stops
                if stop.stop_status
                != PlanStopStatus.REJECTED
            ]

            # -----------------------------------------------------
            # START + at least one destination
            # -----------------------------------------------------

            if len(active_stops) < 2:

                raise ValueError(
                    "At least START and one destination "
                    "stop are required."
                )

            # =====================================================
            # 8. Delete old route segments
            # =====================================================

            delete_stmt = (
                delete(LtoPlanRouteSegment)
                .where(
                    LtoPlanRouteSegment.plan_id
                    == plan_id
                )
            )

            await self.db.execute(
                delete_stmt
            )

            # =====================================================
            # 9. Rebuild route
            # =====================================================

            new_segments = []

            for index in range(
                len(active_stops) - 1
            ):

                from_stop = active_stops[index]

                to_stop = active_stops[index + 1]

                # -------------------------------------------------
                # Travel mode
                # -------------------------------------------------

                travel_mode = (
                    from_stop.travel_mode
                )

                route_finder = get_route_finder(
                    travel_mode
                )

                # -------------------------------------------------
                # Calculate route
                # -------------------------------------------------

                route_result = (
                    await route_finder.calculate_route(

                        coordinates=[
                            {
                                "lat": float(
                                    from_stop.latitude
                                ),
                                "lng": float(
                                    from_stop.longitude
                                ),
                            },
                            {
                                "lat": float(
                                    to_stop.latitude
                                ),
                                "lng": float(
                                    to_stop.longitude
                                ),
                            },
                        ],

                        optimize=False,
                    )
                )

                segments = route_result.get(
                    "segments",
                    []
                )

                if not segments:

                    raise ValueError(
                        f"Unable to calculate route "
                        f"from stop "
                        f"{from_stop.plan_stop_id} "
                        f"to stop "
                        f"{to_stop.plan_stop_id}"
                    )

                # -------------------------------------------------
                # Aggregate route finder segments
                #
                # Especially important for BUS_WALKING:
                #
                # WALK + BUS + BUS + WALK
                #
                # becomes ONE plan segment.
                # -------------------------------------------------

                distance_m = sum(
                    float(
                        segment.get(
                            "distance_m",
                            0
                        )
                    )
                    for segment in segments
                )

                duration_sec = sum(
                    float(
                        segment.get(
                            "duration_sec",
                            0
                        )
                    )
                    for segment in segments
                )

                # -------------------------------------------------
                # Complete geometry
                # -------------------------------------------------

                geom_wkt = (
                    self._combine_segment_geometry(
                        segments
                    )
                )

                # -------------------------------------------------
                # Create one DB segment
                # -------------------------------------------------

                segment_model = (
                    LtoPlanRouteSegment(

                        plan_id=plan_id,

                        sequence_no=index + 1,

                        from_stop_id=(
                            from_stop.plan_stop_id
                        ),

                        to_stop_id=(
                            to_stop.plan_stop_id
                        ),

                        travel_mode=travel_mode,

                        distance_m=distance_m,

                        duration_sec=duration_sec,

                        geom=geom_wkt,
                    )
                )

                new_segments.append(
                    segment_model
                )

            # =====================================================
            # 10. Insert regenerated segments
            # =====================================================

            if new_segments:

                self.db.add_all(
                    new_segments
                )

                await self.db.flush()

            # =====================================================
            # 11. Commit everything
            # =====================================================

            await self.db.commit()

            # =====================================================
            # 12. Response
            # =====================================================

            return {
                "plan_id": str(plan_id),

                "approved_stop_ids": sorted(
                    approved_ids
                ),

                "rejected_stop_ids": sorted(
                    rejected_ids
                ),

                "approved_count": len(
                    approved_ids
                ),

                "rejected_count": len(
                    rejected_ids
                ),

                "remaining_stop_count": len(
                    active_stops
                ),

                "regenerated_segment_count": len(
                    new_segments
                ),

                "status": "AUDITED",
            }

        except Exception:

            await self.db.rollback()

            raise
#       _                                      _     
#      /_\  _ __  _ __  _ __ _____   _____  __| |    
#     //_\\| '_ \| '_ \| '__/ _ \ \ / / _ \/ _` |    
#    /  _  \ |_) | |_) | | | (_) \ V /  __/ (_| |    
#    \_/ \_/ .__/| .__/|_|  \___/ \_/ \___|\__,_|    
#          |_|   |_|                                 
#       __      _   _              ___ _             
#      /__\ __ | |_(_)_ __ ___    / _ \ | __ _ _ __  
#     /_\| '_ \| __| | '__/ _ \  / /_)/ |/ _` | '_ \ 
#    //__| | | | |_| | | |  __/ / ___/| | (_| | | | |
#    \__/|_| |_|\__|_|_|  \___| \/    |_|\__,_|_| |_|
#                                                    
    async def approve_plan(
        self,
        leader_id: int,
        plan_id: UUID,
    ):
        """
        Approve the submitted plan at stop level.

        Rules:
            REJECTED stop
                -> plan_status = REJECTED

            Any other stop
                -> plan_status = APPROVED

        The plan may therefore contain both APPROVED
        and REJECTED stops.
        """

        try:

            # =====================================================
            # 1. Load all stops for this plan and LTO
            # =====================================================

            stmt = (
                select(LtoPlanStop)
                .where(
                    LtoPlanStop.plan_id == plan_id,
                )
                .order_by(
                    LtoPlanStop.sequence_no
                )
            )

            result = await self.db.execute(stmt)

            stops = result.scalars().all()

            if not stops:
                raise ValueError(
                    f"Plan {plan_id} not found "
                )

            # =====================================================
            # 2. Check current plan status
            # =====================================================
            current_plan_status = (
                stops[0].plan_status
            )

            if (
                current_plan_status
                != PlanStatus.SUBMITTED
            ):
                raise ValueError(
                    "Plan must be submitted to approve."
                )
            # =====================================================
            # 3. Check all stops have been reviewed
            # =====================================================

            pending_stops = [
                stop
                for stop in stops
                if stop.stop_status
                == PlanStopStatus.PENDING
            ]

            if pending_stops:

                pending_ids = [
                    stop.plan_stop_id
                    for stop in pending_stops
                ]

                raise ValueError(
                    "The following stops are still pending "
                    f"review: {pending_ids}"
                )

            # =====================================================
            # 4. Update each stop independently
            # =====================================================

            approved_count = 0
            rejected_count = 0

            approved_at = datetime.utcnow()

            for stop in stops:

                # -------------------------------------------------
                # REJECTED STOP
                # -------------------------------------------------

                if (
                    stop.stop_status
                    == PlanStopStatus.REJECTED
                ):

                    stop.plan_status = (
                        PlanStatus.REJECTED
                    )

                    rejected_count += 1

                # -------------------------------------------------
                # APPROVED STOP
                # -------------------------------------------------

                elif (
                    stop.stop_status
                    == PlanStopStatus.APPROVED
                ):

                    stop.plan_status = (
                        PlanStatus.APPROVED
                    )

                    stop.checked_by = leader_id
                    stop.approved_at = approved_at

                    approved_count += 1

                else:

                    raise ValueError(
                        f"Unsupported stop status "
                        f"{stop.stop_status} for "
                        f"stop {stop.plan_stop_id}."
                    )

                # -------------------------------------------------
                # Leader
                # -------------------------------------------------

                stop.checked_by = leader_id

            # =====================================================
            # 5. Flush
            # =====================================================

            await self.db.flush()

            # =====================================================
            # 6. Commit
            # =====================================================

            await self.db.commit()

            # =====================================================
            # 7. Return
            # =====================================================

            return {
                "plan_id": str(plan_id),
                "lto_id": stops[0].lto_id,
                "total_stop_count": len(stops),
                "approved_stop_count": approved_count,
                "rejected_stop_count": rejected_count,
                "status": "COMPLETED",
            }

        except Exception:

            await self.db.rollback()
            raise
#       __            _                   ___ _             
#      /__\ _____   _(_) _____      __   / _ \ | __ _ _ __  
#     / \/// _ \ \ / / |/ _ \ \ /\ / /  / /_)/ |/ _` | '_ \ 
#    / _  \  __/\ V /| |  __/\ V  V /  / ___/| | (_| | | | |
#    \/ \_/\___| \_/ |_|\___| \_/\_/   \/    |_|\__,_|_| |_|
#                                                           
    async def review_plans(
        self,
        lto_ids: list[int],
    ):
        """
        Return route-plan summaries for multiple LTOs.

        The leader can review multiple LTOs in one request.
        """

        if not lto_ids:
            raise ValueError(
                "At least one LTO ID is required."
            )

        # =====================================================
        # 1. Get all stops for requested LTOs
        # =====================================================

        stmt = (
            select(LtoPlanStop)
            .where(
                LtoPlanStop.lto_id.in_(lto_ids)
            )
            .order_by(
                LtoPlanStop.lto_id,
                LtoPlanStop.plan_date.desc(),
                LtoPlanStop.sequence_no,
            )
        )

        result = await self.db.execute(stmt)

        stops = result.scalars().all()

        if not stops:
            return {
                "plan_count": 0,
                "plans": [],
            }

        # =====================================================
        # 2. Group stops by plan_id
        # =====================================================

        plans = {}

        for stop in stops:

            plan_id = stop.plan_id

            if plan_id not in plans:

                plans[plan_id] = {
                    "plan_id": plan_id,
                    "lto_id": stop.lto_id,
                    "plan_date": stop.plan_date,
                    "plan_status": stop.plan_status,

                    # Stop statistics
                    "stop_count": 0,
                    "approved_count": 0,
                    "rejected_count": 0,

                    # Duration
                    "total_visit_duration_sec": 0,
                    "total_travel_duration_sec": 0,
                    "total_duration_sec": 0,

                    # Distance
                    "total_distance_m": 0.0,
                }

            plan = plans[plan_id]

            # -------------------------------------------------
            # Stop count
            # -------------------------------------------------

            plan["stop_count"] += 1

            # -------------------------------------------------
            # Visit duration
            # -------------------------------------------------

            plan["total_visit_duration_sec"] += (
                stop.visit_duration_sec or 0
            )

            # -------------------------------------------------
            # Stop status
            # -------------------------------------------------

            if (
                stop.stop_status
                == PlanStopStatus.APPROVED
            ):
                plan["approved_count"] += 1

            elif (
                stop.stop_status
                == PlanStopStatus.REJECTED
            ):
                plan["rejected_count"] += 1

        # =====================================================
        # 3. Get route segments
        # =====================================================

        plan_ids = list(plans.keys())

        segment_stmt = (
            select(LtoPlanRouteSegment)
            .where(
                LtoPlanRouteSegment.plan_id.in_(
                    plan_ids
                )
            )
            .order_by(
                LtoPlanRouteSegment.plan_id,
                LtoPlanRouteSegment.sequence_no,
            )
        )

        segment_result = await self.db.execute(
            segment_stmt
        )

        segments = segment_result.scalars().all()

        # =====================================================
        # 4. Calculate route distance / travel duration
        # =====================================================

        for segment in segments:

            plan = plans.get(
                segment.plan_id
            )

            if plan is None:
                continue

            plan["total_distance_m"] += (
                float(segment.distance_m or 0)
            )

            plan["total_travel_duration_sec"] += (
                float(segment.duration_sec or 0)
            )

        # =====================================================
        # 5. Calculate total duration
        # =====================================================

        for plan in plans.values():

            plan["total_duration_sec"] = (
                plan["total_travel_duration_sec"]
                + plan["total_visit_duration_sec"]
            )

            # -------------------------------------------------
            # Convert UUID to string for JSON
            # -------------------------------------------------

            plan["plan_id"] = str(
                plan["plan_id"]
            )

            # -------------------------------------------------
            # Round numeric values
            # -------------------------------------------------

            plan["total_distance_m"] = round(
                plan["total_distance_m"],
                2,
            )

            plan["total_travel_duration_sec"] = round(
                plan["total_travel_duration_sec"],
                2,
            )

            plan["total_visit_duration_sec"] = round(
                plan["total_visit_duration_sec"],
                2,
            )

            plan["total_duration_sec"] = round(
                plan["total_duration_sec"],
                2,
            )

        # =====================================================
        # 6. Return
        # =====================================================

        return {
            "plan_count": len(plans),
            "plans": list(
                plans.values()
            ),
        }
#       ___ _                                  
#      / _ \ | __ _ _ __     /\/\   __ _ _ __  
#     / /_)/ |/ _` | '_ \   /    \ / _` | '_ \ 
#    / ___/| | (_| | | | | / /\/\ \ (_| | |_) |
#    \/    |_|\__,_|_| |_| \/    \/\__,_| .__/ 
#                                       |_|    
    async def get_plan_map(
        self,
        plan_id: UUID,
    ):
        """
        Return route map data for a plan.
        """

        # =====================================================
        # 1. Get stops
        # =====================================================

        stop_stmt = (
            select(LtoPlanStop)
            .where(
                LtoPlanStop.plan_id == plan_id
            )
            .order_by(
                LtoPlanStop.sequence_no
            )
        )

        stop_result = await self.db.execute(
            stop_stmt
        )

        stops = stop_result.scalars().all()

        if not stops:

            raise ValueError(
                f"Plan {plan_id} not found."
            )

        # =====================================================
        # 2. Get route segments
        # =====================================================

        segment_stmt = (
            select(
                LtoPlanRouteSegment.sequence_no,
                LtoPlanRouteSegment.from_stop_id,
                LtoPlanRouteSegment.to_stop_id,
                LtoPlanRouteSegment.travel_mode,
                LtoPlanRouteSegment.distance_m,
                LtoPlanRouteSegment.duration_sec,
                func.ST_AsGeoJSON(
                    LtoPlanRouteSegment.geom
                ).label("geom")
            )
            .where(
                LtoPlanRouteSegment.plan_id == plan_id
            )
            .order_by(
                LtoPlanRouteSegment.sequence_no
            )
        )

        segment_result = await self.db.execute(
            segment_stmt
        )

        segments = segment_result.mappings().all()

        # =====================================================
        # 3. Build stop response
        # =====================================================

        stop_data = []

        for stop in stops:

            stop_data.append({
                "plan_stop_id": stop.plan_stop_id,
                "sequence_no": stop.sequence_no,
                "selection_order": stop.selection_order,
                "stop_type": stop.stop_type,
                "contract_id": stop.contract_id,
                "latitude": stop.latitude,
                "longitude": stop.longitude,
                "visit_duration_sec": stop.visit_duration_sec,
                "stop_status": stop.stop_status,
                "plan_status": stop.plan_status,
                "checked_by": stop.checked_by,
            })

        # =====================================================
        # 4. Build segment response
        # =====================================================
        segment_data = []

        segment_stmt = (
            select(
                LtoPlanRouteSegment.sequence_no,
                LtoPlanRouteSegment.from_stop_id,
                LtoPlanRouteSegment.to_stop_id,
                LtoPlanRouteSegment.travel_mode,
                LtoPlanRouteSegment.distance_m,
                LtoPlanRouteSegment.duration_sec,
                func.ST_AsGeoJSON(
                    LtoPlanRouteSegment.geom
                ).label("geom")
            )
            .where(
                LtoPlanRouteSegment.plan_id == plan_id
            )
            .order_by(
                LtoPlanRouteSegment.sequence_no
            )
        )

        segment_result = await self.db.execute(
            segment_stmt
        )

        segments = segment_result.mappings().all()

        # =====================================================
        # 5. Return
        # =====================================================

        return {
            "plan_id": str(plan_id),
            "lto_id": stops[0].lto_id,
            "plan_date": stops[0].plan_date,
            "plan_status": stops[0].plan_status,
            "stops": stop_data,
            "segments": segments,
        }
#      _____           _ _       _     _             _   __ _              
#      \_   \_ __   __| (_)_   _(_) __| |_   _  __ _| | / _\ |_ ___  _ __  
#       / /\/ '_ \ / _` | \ \ / / |/ _` | | | |/ _` | | \ \| __/ _ \| '_ \ 
#    /\/ /_ | | | | (_| | |\ V /| | (_| | |_| | (_| | | _\ \ || (_) | |_) |
#    \____/ |_| |_|\__,_|_| \_/ |_|\__,_|\__,_|\__,_|_| \__/\__\___/| .__/ 
#                                                                  |_|    
    async def get_plan_stop(
        self,
        plan_id: UUID,  
        stop_id: int,
    ):
        """
        Get one stop from a route plan together with
        its adjacent route segments.

        Returns:
            - Stop information
            - Previous segment
            - Next segment
        """

        # =====================================================
        # 1. Get stop
        # =====================================================

        stop_stmt = (
            select(LtoPlanStop)
            .where(
                LtoPlanStop.plan_id == plan_id,
                LtoPlanStop.plan_stop_id == stop_id,
            )
        )

        stop_result = await self.db.execute(
            stop_stmt
        )

        stop = stop_result.scalar_one_or_none()

        if stop is None:
            raise ValueError(
                f"Stop {stop_id} not found "
                f"in plan {plan_id}."
            )

        # =====================================================
        # 2. Get previous segment
        #
        # segment.to_stop_id == current stop
        # =====================================================

        previous_stmt = (
            select(
                LtoPlanRouteSegment.sequence_no,
                LtoPlanRouteSegment.from_stop_id,
                LtoPlanRouteSegment.to_stop_id,
                LtoPlanRouteSegment.travel_mode,
                LtoPlanRouteSegment.distance_m,
                LtoPlanRouteSegment.duration_sec,
                func.ST_AsGeoJSON(
                    LtoPlanRouteSegment.geom
                ).label("geom"),
            )
            .where(
                LtoPlanRouteSegment.plan_id == plan_id,
                LtoPlanRouteSegment.to_stop_id == stop_id,
            )
        )

        previous_result = await self.db.execute(
            previous_stmt
        )

        previous_segment = (
            previous_result.mappings().first()
        )

        # =====================================================
        # 3. Get next segment
        #
        # segment.from_stop_id == current stop
        # =====================================================

        next_stmt = (
            select(
                LtoPlanRouteSegment.sequence_no,
                LtoPlanRouteSegment.from_stop_id,
                LtoPlanRouteSegment.to_stop_id,
                LtoPlanRouteSegment.travel_mode,
                LtoPlanRouteSegment.distance_m,
                LtoPlanRouteSegment.duration_sec,
                func.ST_AsGeoJSON(
                    LtoPlanRouteSegment.geom
                ).label("geom"),
            )
            .where(
                LtoPlanRouteSegment.plan_id == plan_id,
                LtoPlanRouteSegment.from_stop_id == stop_id,
            )
        )

        next_result = await self.db.execute(
            next_stmt
        )

        next_segment = (
            next_result.mappings().first()
        )

        # =====================================================
        # 4. Geometry helper
        # =====================================================

        def serialize_segment(segment):

            if segment is None:
                return None

            geometry = None

            if segment.geom:
                geometry = json.loads(
                    segment.geom
                )

            return {
                "sequence_no": segment.sequence_no,
                "from_stop_id": segment.from_stop_id,
                "to_stop_id": segment.to_stop_id,
                "travel_mode": segment.travel_mode,
                "distance_m": float(
                    segment.distance_m or 0
                ),
                "duration_sec": int(
                    segment.duration_sec or 0
                ),
                "geom": geometry,
            }

        # =====================================================
        # 5. Return
        # =====================================================

        return {
            "plan_id": str(plan_id),

            "stop": {
                "plan_stop_id": stop.plan_stop_id,
                "lto_id": stop.lto_id,
                "sequence_no": stop.sequence_no,
                "selection_order": stop.selection_order,
                "stop_type": stop.stop_type,
                "contract_id": stop.contract_id,
                "latitude": float(stop.latitude),
                "longitude": float(stop.longitude),
                "home_location_status": (
                    stop.home_location_status
                ),
                "visit_duration_sec": (
                    stop.visit_duration_sec or 0
                ),
                "stop_status": stop.stop_status,
                "plan_status": stop.plan_status,
                "checked_by": stop.checked_by,
            },

            "previous_segment": serialize_segment(
                previous_segment
            ),

            "next_segment": serialize_segment(
                next_segment
            ),
        }