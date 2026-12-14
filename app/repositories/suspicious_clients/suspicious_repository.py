import logging
from datetime import date, datetime
from typing import Sequence
from sqlalchemy.exc import SQLAlchemyError

from geoalchemy2 import Geography, Geometry
from sqlalchemy import cast, func, select, Date
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.assign_contract import LtoAssignContract
from app.models.field_visit import FieldVisit
from app.models.route_plan import LtoPlanStop
from app.models.suspicious_clients import LTOSuspiciousClient
from app.core.constants import TravelMode


logger = logging.getLogger(__name__)


class SuspiciousRepository:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def _get_staff_travel_mode(
        self,
        planBy: int,
        planDate: Date,
    ) -> str:

        stmt = (
            select(LtoPlanStop.travelMode)
            .where(
                LtoPlanStop.planBy == planBy,
                LtoPlanStop.planDate == planDate,
                LtoPlanStop.travelMode.is_not(None),
            )
            .order_by(LtoPlanStop.sequenceNo.asc())
            .limit(1)
        )

        result = await self.db.execute(stmt)

        mode = result.scalar_one_or_none()

        if not mode:
            return TravelMode.FOOT.value

        return str(mode.value if isinstance(mode, TravelMode) else mode).strip().upper()

    async def get_contracts_within_buffer(
        self,
        person_id: int,
        wkt_geometry: str,
        distance: float,
    ) -> Sequence[tuple[LtoAssignContract, float, str]]:
        """
        Find assigned contracts within `distance` meters of a POINT or LINESTRING WKT.
        Returns (contract, nearest_distance_m, nearest_point_wkt).
        """
        if distance <= 0:
            raise ValueError("Buffer distance must be greater than zero")

        ref_geom = func.ST_GeomFromText(wkt_geometry, 4326)
        buffer_polygon = func.ST_Buffer(cast(ref_geom, Geography), distance)

        client_point = func.ST_SetSRID(
            func.ST_MakePoint(
                LtoAssignContract.homeLongitude,
                LtoAssignContract.homeLatitude,
            ),
            4326,
        )

        # Closest point on the POINT or LINESTRING to the client's home
        nearest_point = func.ST_ClosestPoint(ref_geom, client_point)

        stmt = (
            select(
                LtoAssignContract,
                func.ST_Distance(
                    cast(client_point, Geography),
                    cast(ref_geom, Geography),
                ).label("nearest_distance_m"),
                func.ST_AsText(nearest_point).label("nearest_point_wkt"),
            )
            .where(
                LtoAssignContract.assignedTo == person_id,
                LtoAssignContract.caseId.is_not(None),
                LtoAssignContract.homeLatitude.is_not(None),
                LtoAssignContract.homeLongitude.is_not(None),
                func.ST_Intersects(cast(client_point, Geography), buffer_polygon),
            )
            .order_by("nearest_distance_m")
        )

        result = await self.db.execute(stmt)
        rows = result.all()
        logger.debug(
            "Spatial buffer query completed | person_id=%s radius_m=%.2f hits=%d",
            person_id,
            distance,
            len(rows),
        )
        return rows

    async def get_submitted_case_ids(
        self,
        person_id: int,
        start_dt: datetime,
        end_dt: datetime,
    ) -> set[int]:
        stmt = (
            select(FieldVisit.caseId)
            .where(
                FieldVisit.submitBy == person_id,
                FieldVisit.createdAt >= start_dt,
                FieldVisit.createdAt < end_dt,
            )
            .distinct()
        )
        result = await self.db.execute(stmt)
        return {int(cid) for cid in result.scalars().all() if cid is not None}

    async def get_planned_stops(
        self,
        person_id: int,
        visit_date: date,
    ) -> list[LtoPlanStop]:
        stmt = (
            select(LtoPlanStop)
            .where(
                LtoPlanStop.planBy == person_id,
                LtoPlanStop.planDate == visit_date,
                LtoPlanStop.caseId.is_not(None),
            )
            .order_by(LtoPlanStop.sequenceNo.asc())
        )
        try:
            result = await self.db.execute(stmt)
            return list(result.scalars().all())
        
        except SQLAlchemyError:
            await self.db.rollback()
            raise

    async def get_historical_visit_counts(
        self,
        case_ids: list[int],
        before_dt: datetime,
    ) -> dict[int, int]:
        if not case_ids:
            return {}

        stmt = (
            select(FieldVisit.caseId, func.count(FieldVisit.id))
            .where(
                FieldVisit.caseId.in_(case_ids),
                FieldVisit.createdAt < before_dt,
            )
            .group_by(FieldVisit.caseId)
        )
        result = await self.db.execute(stmt)
        return {int(cid): int(cnt) for cid, cnt in result.all() if cid is not None}

    async def get_existing_suspicious_records(
        self,
        person_id: int,
        visit_date: date,
        case_ids: list[int],
    ) -> dict[int, LTOSuspiciousClient]:
        """Batch fetch existing records to avoid N+1 SELECT queries inside the scoring loop."""
        if not case_ids:
            return {}

        stmt = select(LTOSuspiciousClient).where(
            LTOSuspiciousClient.personId == person_id,
            LTOSuspiciousClient.visitDate == visit_date,
            LTOSuspiciousClient.caseId.in_(case_ids),
        )
        result = await self.db.execute(stmt)
        records = result.scalars().all()

        return {
            int(record.caseId): record
            for record in records
        }