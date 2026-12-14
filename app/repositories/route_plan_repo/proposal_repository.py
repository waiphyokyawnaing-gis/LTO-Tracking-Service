from sqlalchemy.ext.asyncio import AsyncSession
from app.models.assign_contract import LtoAssignContract
from app.core.constants import HomeLocationStatus
from sqlalchemy import select


def calculate_visit_duration(home_location_status: HomeLocationStatus | str | None) -> int:
    """Returns visit duration in seconds based on home location status."""
    if not home_location_status:
        return 10 * 60

    if home_location_status in {
        HomeLocationStatus.HOME,
    }:
        return 5 * 60

    return 10 * 60

class ProposalRepository:

    def __init__(self, db: AsyncSession):
        self.db = db    


    async def get_contract_location(
            self,
            assigned_to,
            case_id,
        ) -> dict | None:
            """
            Get contract home location.
            """

            stmt = (
                select(
                    LtoAssignContract.homeLongitude,
                    LtoAssignContract.homeLatitude,
                    LtoAssignContract.homeLocationStatus,
                )
                .where(
                    LtoAssignContract.assignedTo == assigned_to,
                    LtoAssignContract.caseId == case_id,
                )
            )

            result = await self.db.execute(stmt)

            row = result.first()

            if row is None:
                return None

            return {
                "home_lat": (
                    float(row.homeLatitude)
                    if row.homeLatitude is not None
                    else None
                ),

                "home_lon": (
                    float(row.homeLongitude)
                    if row.homeLongitude is not None
                    else None
                ),

                "home_status": row.homeLocationStatus,
            }



   