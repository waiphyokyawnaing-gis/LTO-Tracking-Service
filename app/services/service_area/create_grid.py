import numpy as np
from typing import List, Tuple

def create_radial_grid(
    center_lat: float, 
    center_lon: float, 
    max_radius_km: float, 
    num_rings: int = 5, 
    points_per_ring: int = 24
) -> List[Tuple[float, float]]:
    """
    Generates a polar radial grid around (lon, lat) up to max_radius_km.
    Returns list of (lon, lat) tuples.
    """
    points = []
    
    # Approximate degree conversions
    lat_deg_per_km = 1.0 / 111.0
    lon_deg_per_km = 1.0 / (111.0 * np.cos(np.radians(center_lat)))
    
    radii = np.linspace(0.1, max_radius_km, num_rings)
    angles = np.linspace(0, 2 * np.pi, points_per_ring, endpoint=False)
    
    for r in radii:
        for a in angles:
            d_lat = r * np.sin(a) * lat_deg_per_km
            d_lon = r * np.cos(a) * lon_deg_per_km
            points.append((center_lon + d_lon, center_lat + d_lat))
            
    return points



def create_radial_grid_for_controller(
    center_lat: float, 
    center_lon: float, 
    max_radius_km: float, 
    num_rings: int = 4, 
    points_per_ring: int = 16
) -> List[Tuple[float, float]]:
    """Generates polar radial points around (lon, lat)."""
    points = []
    lat_deg_per_km = 1.0 / 111.0
    lon_deg_per_km = 1.0 / (111.0 * np.cos(np.radians(center_lat)))
    
    radii = np.linspace(0.1, max_radius_km, num_rings)
    angles = np.linspace(0, 2 * np.pi, points_per_ring, endpoint=False)
    
    for r in radii:
        for a in angles:
            d_lat = r * np.sin(a) * lat_deg_per_km
            d_lon = r * np.cos(a) * lon_deg_per_km
            points.append((center_lon + d_lon, center_lat + d_lat))
            
    return points