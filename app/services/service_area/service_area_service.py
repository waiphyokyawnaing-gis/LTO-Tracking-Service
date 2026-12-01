
from datetime import date
from typing import Dict, Any, List, Tuple
from datetime import datetime
from zoneinfo import ZoneInfo
from shapely.geometry import mapping
import json

from shapely.geometry import shape, mapping
from sqlalchemy.ext.asyncio import AsyncSession
from app.schemas.service_area import ServiceAreaRequest
from app.services.service_area.sampling import SamplingService
from app.services.service_area.create_polygon import PolygonService
from app.services.service_area.intersect import IntersectService
from app.route_engines.osrm_services import OSRMService
from app.repositories.service_area.srevice_area import ServiceAreaRepository


class ServiceAreaService:

    def __init__(self, db: AsyncSession):
        self.db = db
        self.osrm_client = OSRMService()
        self.service_area_repo = ServiceAreaRepository(db)

    async def generate_service_areas(
        self,
        req: ServiceAreaRequest
    ) -> Dict[str, Any]:

        # 1. Define origin
        origin = (req.lon, req.lat)
        max_val = max(req.values)        
        
        # 2. Retrieve unplanned contracts
        contracts = await self.service_area_repo.get_unplanned_contracts(
            assignTo=req.userId,
            excludeCaseId=req.caseId or 0,
            planDate=datetime.now(
                ZoneInfo("Asia/Yangon")
            ).date()
        )

        # 3. Calculate contract distance_m and duration_sec
        if contracts:

            contract_points = [
                (contract.lon, contract.lat)
                for contract in contracts
            ]

            contract_metrics = await self.osrm_client.get_table_distance_duration(
                origin,
                contract_points,
                req.mode
            )

            # Attach distance_m and duration_sec to contracts
            contracts = [
                contract.model_copy(
                    update={
                        "distance_m": metric["distance_m"],
                        "duration_sec": metric["duration_sec"]
                    }
                )
                for contract, metric in zip(contracts, contract_metrics)
            ]

        # 4. Generate sample grid points
        sample_points = SamplingService.generate_sample_points(
            req.lat,
            req.lon,
            max_val,
            req.mode
        )

        # 5. Batch query OSRM Table API
        costs = await self.osrm_client.get_table_matrix(
            origin,
            sample_points,
            req.mode
        )

        # 6. Build raw polygons
        raw_polygons: List[Tuple[float, Any]] = []

        for val in sorted(req.values):

            valid_points = [origin]

            for idx, cost in enumerate(costs):
                if cost is not None and cost <= val:
                    valid_points.append(sample_points[idx])

            raw_geojson = PolygonService.build_concave_hull(
                valid_points
            )

            if raw_geojson:
                raw_polygons.append(
                    (val, shape(raw_geojson))
                )

        # 7. Create clipped rings
        clipped_rings = IntersectService.create_clipped_rings(
            raw_polygons
        )

        # 8. Assign contracts to polygons
        contract_assignments = {}

        contract_assignments = IntersectService.assign_contracts_to_polygons(
                                                clipped_rings,
                                                contracts
                                            )

        # 8. Format GeoJSON output
        features = []

        unit_str = (
            "meters" if req.mode == "distance_m"
            else "seconds"
        )

        for val, clipped_geom in reversed(clipped_rings):

            assigned_contracts = contract_assignments.get(
                val, []
            )

            geometry = mapping(clipped_geom)

            # Convert tuple-based coordinates to JSON-compatible lists
            geometry = json.loads(json.dumps(geometry))

            properties = {
                "mode": req.mode,
                "interval_value": val,
                "unit": unit_str,
                "intersect_count": len(assigned_contracts),
                "contracts": [
                    c.model_dump()
                    for c in assigned_contracts
                ]
            }

            features.append({
                "type": "Feature",
                "properties": properties,
                "geometry": geometry
            })

        return {
            "type": "FeatureCollection",
            "features": features
        }