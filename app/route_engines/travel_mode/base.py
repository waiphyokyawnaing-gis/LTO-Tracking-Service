from abc import ABC, abstractmethod
from typing import List, Dict, Any

class RouteFinder(ABC):
    @abstractmethod
    async def calculate_route(
        self, 
        coordinates: List[Dict[str, float]], 
        optimize: bool
    ) -> Dict[str, Any]:
        """
        Calculates the route.
        :param coordinates: List of dicts with 'lat' and 'lng'. Index 0 is START.
        :param optimize: If True, reorders the locations (excluding START) for efficiency.
        :return: Dict containing 'optimized_indices' and 'segments'.
        """
        pass