from typing import List, Tuple
from app.services.service_area.create_grid import create_radial_grid
from app.config import settings

class SamplingService:
    @staticmethod
    def generate_sample_points(
        lat: float, 
        lon: float, 
        max_threshold: float, 
        mode: str
    ) -> List[Tuple[float, float]]:
        """
        Estimates the maximum geographical bounding radius based on target distance/duration,
        then builds a radial grid.
        """
        if mode == "distance":
            # Max radius in km + 25% buffer for winding roads
            max_radius_km = (max_threshold / 1000.0) * 1.25
        else:
            # Assume max average speed of 60 km/h (1km per min) for duration estimation + buffer
            max_radius_km = (max_threshold / 60.0) * 1.25
            
        return create_radial_grid(
            center_lat=lat,
            center_lon=lon,
            max_radius_km=max_radius_km,
            num_rings=settings.DEFAULT_RINGS_COUNT,
            points_per_ring=settings.DEFAULT_POINTS_PER_RING
        )