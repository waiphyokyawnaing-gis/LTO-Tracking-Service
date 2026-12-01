from typing import List


class RouteOptimizer:
    """
    Open TSP route optimizer.

    The route:
        - always starts at index 0
        - visits every other point exactly once
        - does NOT return to the starting point

    Optimization:
        1. Nearest Neighbor
        2. 2-Opt improvement

    The matrix must be a square duration matrix where:

        matrix[i][j] = travel duration from point i to point j

    Example:

        points:
            0 = START
            1 = C001
            2 = C002
            3 = C003

        result:
            [0, 2, 1, 3]
    """

    def optimize_route(
        self,
        duration_matrix: List[List[float]],
    ) -> List[int]:
        """
        Optimize route using duration matrix.

        Start node is always index 0.

        Returns:
            List of point indexes in optimized order.
        """

        self._validate_matrix(duration_matrix)

        n = len(duration_matrix)

        # No points
        if n == 0:
            return []

        # One point
        if n == 1:
            return [0]

        # Two points
        if n == 2:
            return [0, 1]

        # -----------------------------------------------------
        # 1. Nearest Neighbor
        # -----------------------------------------------------

        initial_route = self._nearest_neighbor(
            duration_matrix
        )

        # -----------------------------------------------------
        # 2. 2-Opt
        # -----------------------------------------------------

        optimized_route = self._two_opt(
            initial_route,
            duration_matrix,
        )

        return optimized_route

    # =========================================================
    # VALIDATION
    # =========================================================

    def _validate_matrix(
        self,
        matrix: List[List[float]],
    ) -> None:

        if not matrix:
            return

        size = len(matrix)

        for row in matrix:

            if len(row) != size:
                raise ValueError(
                    "Duration matrix must be square"
                )

            for value in row:

                if value is not None and value < 0:
                    raise ValueError(
                        "Duration matrix cannot contain "
                        "negative values"
                    )

    # =========================================================
    # NEAREST NEIGHBOR
    # =========================================================

    def _nearest_neighbor(
        self,
        matrix: List[List[float]],
    ) -> List[int]:
        """
        Generate an initial route.

        Start node = index 0.
        """

        n = len(matrix)

        unvisited = set(
            range(1, n)
        )

        current_node = 0

        route = [
            current_node
        ]

        while unvisited:

            next_node = min(
                unvisited,
                key=lambda node: self._get_cost(
                    matrix[current_node][node]
                ),
            )

            route.append(
                next_node
            )

            unvisited.remove(
                next_node
            )

            current_node = next_node

        return route

    # =========================================================
    # 2-OPT
    # =========================================================

    def _two_opt(
        self,
        route: List[int],
        matrix: List[List[float]],
        max_iterations: int = 100,
    ) -> List[int]:
        """
        Improve route using 2-Opt.

        This is Open TSP.

        The first point is locked:

            route[0]

        Therefore the starting location can never move.
        """

        if len(route) <= 2:
            return route

        best_route = route[:]

        best_distance = self._calculate_total_duration(
            best_route,
            matrix,
        )

        improved = True
        iterations = 0

        while (
            improved
            and iterations < max_iterations
        ):

            improved = False

            for i in range(
                1,
                len(best_route) - 1,
            ):

                for j in range(
                    i + 1,
                    len(best_route),
                ):

                    # Reverse the section i..j
                    new_route = (
                        best_route[:i]
                        + best_route[i:j + 1][::-1]
                        + best_route[j + 1:]
                    )

                    new_distance = (
                        self._calculate_total_duration(
                            new_route,
                            matrix,
                        )
                    )

                    if new_distance < best_distance:

                        best_route = new_route

                        best_distance = (
                            new_distance
                        )

                        improved = True

            iterations += 1

        return best_route

    # =========================================================
    # COST
    # =========================================================

    @staticmethod
    def _calculate_total_duration(
        route: List[int],
        matrix: List[List[float]],
    ) -> float:
        """
        Calculate total travel duration.

        No return trip is included.
        """

        total = 0.0

        for i in range(
            len(route) - 1
        ):

            from_node = route[i]
            to_node = route[i + 1]

            duration = matrix[
                from_node
            ][
                to_node
            ]

            total += (
                duration or 0
            )

        return total

    # =========================================================
    # SAFE MATRIX VALUE
    # =========================================================

    @staticmethod
    def _get_cost(
        value: float | None,
    ) -> float:
        """
        Convert None/unavailable values into infinity.

        This prevents Nearest Neighbor from selecting
        an unreachable point.
        """

        if value is None:
            return float("inf")

        return float(value)