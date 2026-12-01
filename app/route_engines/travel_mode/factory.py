from app.core.constants import TravelMode
from .base import RouteFinder
from .motorcycle import MotorcycleRouteFinder
from .bicycle import BicycleRouteFinder
from .bus_walking import BusWalkRouteFinder

def get_route_finder(travel_mode: TravelMode) -> RouteFinder:
    """
    Returns the appropriate routing engine configuration based on TravelMode.
    """
    if travel_mode == TravelMode.MOTORCYCLE:
        return MotorcycleRouteFinder()
    elif travel_mode == TravelMode.BICYCLE:
        return BicycleRouteFinder()
    elif travel_mode == TravelMode.BUS_WALKING:
        return BusWalkRouteFinder()
    else:
        raise ValueError(f"No routing strategy implemented for {travel_mode}")