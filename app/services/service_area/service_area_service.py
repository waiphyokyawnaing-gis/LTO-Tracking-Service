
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
from app.core.constants import TravelUnit
from datetime import datetime
from zoneinfo import ZoneInfo
from typing import Dict, Any, List, Tuple

from shapely.geometry import shape, mapping

class ServiceAreaService:

    def __init__(self, db: AsyncSession):
        self.db = db
        self.osrm_client = OSRMService()
        self.service_area_repo = ServiceAreaRepository(db)

    async def generate_service_areas(
        self,
        req: ServiceAreaRequest,
    ) -> Dict[str, Any]:

        # --------------------------------------------------
        # Helper functions
        # --------------------------------------------------
        def get_value(obj, *names):
            for name in names:
                if isinstance(obj, dict):
                    value = obj.get(name)
                else:
                    value = getattr(obj, name, None)

                if value is not None:
                    return value

            return None

        def serialize_contract(contract):
            if hasattr(contract, "model_dump"):
                return contract.model_dump(mode="json")

            if isinstance(contract, dict):
                return contract.copy()

            return {
                key: value
                for key, value in vars(contract).items()
                if not key.startswith("_")
            }

        # --------------------------------------------------
        # 1. Origin and request validation
        # --------------------------------------------------
        if not req.values:
            raise ValueError("Service area values cannot be empty")

        origin = (req.lon, req.lat)
        max_val = max(req.values)

        # --------------------------------------------------
        # 2. Get unplanned contracts
        # --------------------------------------------------
        contract_list = await self.service_area_repo.get_unplanned_contracts(
            assignTo=req.userId,
            excludeCaseId=req.caseId or 0,
            planDate=datetime.now(
                ZoneInfo("Asia/Yangon")
            ).date(),
        )

        # --------------------------------------------------
        # 3. Generate sample grid points
        # --------------------------------------------------
        sample_points = SamplingService.generate_sample_points(
            req.lat,
            req.lon,
            max_val,
            req.mode,
        )

        # --------------------------------------------------
        # 4. Get OSRM costs for sample points
        # --------------------------------------------------
        costs = await self.osrm_client.get_table_matrix(
            origin,
            sample_points,
            req.mode,
        )

        # --------------------------------------------------
        # 5. Build raw polygons
        # --------------------------------------------------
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

        # --------------------------------------------------
        # 6. Create clipped rings
        # --------------------------------------------------
        clipped_rings = IntersectService.create_clipped_rings(
            raw_polygons
        )

        # --------------------------------------------------
        # 7. Assign contracts to polygons
        # --------------------------------------------------
        contract_assignments = {}

        if contract_list and clipped_rings:
            contract_assignments = (
                IntersectService.assign_contracts_to_polygons(
                    clipped_rings,
                    contract_list,
                )
            )

        # --------------------------------------------------
        # 8. Collect assigned contracts and coordinates
        # --------------------------------------------------
        assigned_contracts = []

        for val, contracts in contract_assignments.items():

            for contract in contracts:

                assigned_contracts.append({
                    "interval_value": val,
                    "contract": contract,
                    "lat": float(contract.lat),
                    "lon": float(contract.lon),
                })

        # --------------------------------------------------
        # 9. Get distance and duration for all contracts
        # --------------------------------------------------
        contract_metrics = {}

        if assigned_contracts:

            destinations = [
                (item["lon"], item["lat"])
                for item in assigned_contracts
            ]

            metrics = await self.osrm_client.get_table_distance_duration(
                origin=origin,
                destinations=destinations,
                mode=req.mode,
            )

            for item, metric in zip(assigned_contracts, metrics):

                contract_metrics[id(item["contract"])] = {
                    "distance_m": metric["distance_m"],
                    "duration_sec": metric["duration_sec"],
                }

        # --------------------------------------------------
        # 10. Build polygon features
        # --------------------------------------------------
        features = []

        unit_str = (
            "meters"
            if req.mode == "distance"
            else "seconds"
        )

        for val, clipped_geom in reversed(clipped_rings):

            contracts = contract_assignments.get(val, [])

            contract_properties = []

            for contract in contracts:

                contract_data = serialize_contract(contract)

                metric = contract_metrics.get(
                    id(contract),
                    {
                        "distance_m": None,
                        "duration_sec": None,
                    },
                )

                contract_data.update(metric)

                contract_properties.append(contract_data)

            features.append({
                "type": "Feature",
                "properties": {
                    "feature_type": "service_area",
                    "mode": req.mode,
                    "interval_value": val,
                    "unit": unit_str,
                    "intersect_count": len(contracts),
                    "contracts": contract_properties,
                },
                "geometry": mapping(clipped_geom),
            })

        
        # --------------------------------------------------
        # 11. Return GeoJSON
        # --------------------------------------------------
        return {
            "type": "FeatureCollection",
            "features": features,
        }