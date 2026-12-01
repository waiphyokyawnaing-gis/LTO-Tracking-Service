from sqlalchemy import text
from app.route_engines.ybs_route_service.geo import (
    build_direct_route,
    build_transfer_route
)
from app.route_engines.ybs_route_service.nearest_busstop import (
    get_nearest_stops_for_origin,
    get_nearest_stops_for_destination,
    expand_services
)
#=========================================================================================================
#    :::   ::: :::::::::   ::::::::       :::::::::   ::::::::  :::    ::: ::::::::::: :::::::::: 
#    :+:   :+: :+:    :+: :+:    :+:      :+:    :+: :+:    :+: :+:    :+:     :+:     :+:        
#     +:+ +:+  +:+    +:+ +:+             +:+    +:+ +:+    +:+ +:+    +:+     +:+     +:+        
#      +#++:   +#++:++#+  +#++:++#++      +#++:++#:  +#+    +:+ +#+    +:+     +#+     +#++:++#   
#       +#+    +#+    +#+        +#+      +#+    +#+ +#+    +#+ +#+    +#+     +#+     +#+        
#       #+#    #+#    #+# #+#    #+#      #+#    #+# #+#    #+# #+#    #+#     #+#     #+#        
#       ###    #########   ########       ###    ###  ########   ########      ###     ########## 
#    :::::::::: ::::::::::: ::::    ::: ::::::::: ::::::::::: ::::    :::  ::::::::               
#    :+:            :+:     :+:+:   :+: :+:    :+:    :+:     :+:+:   :+: :+:    :+:              
#    +:+            +:+     :+:+:+  +:+ +:+    +:+    +:+     :+:+:+  +:+ +:+                     
#    :#::+::#       +#+     +#+ +:+ +#+ +#+    +:+    +#+     +#+ +:+ +#+ :#:                     
#    +#+            +#+     +#+  +#+#+# +#+    +#+    +#+     +#+  +#+#+# +#+   +#+#              
#    #+#            #+#     #+#   #+#+# #+#    #+#    #+#     #+#   #+#+# #+#    #+#              
#    ###        ########### ###    #### ######### ########### ###    ####  ########               
#     ::::::::  :::::::::: :::::::::  :::     ::: ::::::::::: ::::::::  :::::::::: ::::::::       
#    :+:    :+: :+:        :+:    :+: :+:     :+:     :+:    :+:    :+: :+:       :+:    :+:      
#    +:+        +:+        +:+    +:+ +:+     +:+     +:+    +:+        +:+       +:+             
#    +#++:++#++ +#++:++#   +#++:++#:  +#+     +:+     +#+    +#+        +#++:++#  +#++:++#++      
#           +#+ +#+        +#+    +#+  +#+   +#+      +#+    +#+        +#+              +#+      
#    #+#    #+# #+#        #+#    #+#   #+#+#+#       #+#    #+#    #+# #+#       #+#    #+#      
#     ########  ########## ###    ###     ###     ########### ########  ########## ########       
#                                                                                                                                                                                                                                                                                                                                                                                            
#=======================================================================================================                                                                                                 
# FIND DIRECT ROUTE
#===================================================
def find_direct_routes(
    origins: list,
    destinations: list
):
    """
    Find all possible direct YBS routes.

    Direct route:
        WALK → BUS → WALK

    Returns:
        List of direct route candidates.

    The actual bus geometry, distance and duration
    are calculated later by build_direct_route().
    """

    routes = []

    for origin in origins:

        for destination in destinations:

            # Same YBS service
            if (
                origin["service_id"]
                != destination["service_id"]
            ):
                continue

            # Bus must travel forward
            if (
                origin["sequence"]
                >= destination["sequence"]
            ):
                continue

            routes.append({
                "service_id":
                    int(origin["service_id"]),

                "origin":
                    origin,

                "destination":
                    destination,

                # Walking distance only.
                # This is useful as an initial
                # candidate score, but NOT the
                # final route distance.
                "walking_score":
                    float(
                        origin.get(
                            "walking_distance"
                        ) or 0
                    )
                    +
                    float(
                        destination.get(
                            "walking_distance"
                        ) or 0
                    )
            })

    return routes
                        
#===================================================
# FIND TRANSFER ROUTE
#===================================================
def find_transfer_routes(db, origins: list, destinations: list):
    """
    Finds routes requiring exactly one transfer.
    Uses station_id from the busstop table to link distinct bus stops that are physically close.
    """
    transfer_routes = []

    for o in origins:
        for d in destinations:
            # Skip if they are the same service (that's a direct route)
            if o["service_id"] == d["service_id"]:
                continue

            # Query to find shared station_ids between the two services
            shared_stations_sql = text("""
                SELECT 
                    ss_dropoff.bus_stop_id AS dropoff_stop_id,
                    bs_dropoff.station_id AS station_id,
					bs_dropoff.name_en As dropoff_name_en,
					bs_dropoff.road_en As dropoff_road,
					bs_dropoff.township As dropoff_township,
					bs_dropoff.point_y As dropoff_latitude,
					bs_dropoff.point_x As dropoff_longitude,
                    ss_dropoff.sequence AS dropoff_sequence,
                    ss_pickup.bus_stop_id AS pickup_stop_id,
					bs_pickup.name_en As pickup_name_en,
					bs_pickup.road_en As pickup_road,
					bs_pickup.township As pickup_township,
					bs_pickup.point_y As pickup_latitude,
					bs_pickup.point_x As pickup_longitude,
                    ss_pickup.sequence AS pickup_sequence	
                FROM service_stops ss_dropoff
                JOIN busstop bs_dropoff 
                    ON ss_dropoff.bus_stop_id = bs_dropoff.bus_stop_id
                JOIN busstop bs_pickup 
                    ON bs_dropoff.station_id = bs_pickup.station_id
                JOIN service_stops ss_pickup 
                    ON bs_pickup.bus_stop_id = ss_pickup.bus_stop_id
                WHERE ss_dropoff.service_id = :origin_service 
                  AND ss_pickup.service_id = :dest_service
                  AND ss_dropoff.sequence > :origin_sequence 
                  AND ss_pickup.sequence < :dest_sequence
            """)
            
            transfers = db.execute(shared_stations_sql, {
                "origin_service": int(o["service_id"]),
                "dest_service": int(d["service_id"]),
                "origin_sequence": int(o["sequence"]),
                "dest_sequence": int(d["sequence"])
            }).fetchall()

            for t in transfers:
                first_leg_stop_count = (
                    t.dropoff_sequence
                    -
                    o["sequence"]
                )
                second_leg_stop_count = (
                    d["sequence"]
                    -
                    t.pickup_sequence
                )
                total_disstance_m = (
                    o["walking_distance"]

                )

                transfer_routes.append({
                    "origin_leg": o,
                    "destination_leg": d,
                    "transfer": {
                        "station_id": t.station_id,

                        "dropoff_stop_id": t.dropoff_stop_id,
                        "dropoff_stop_name": t.dropoff_name_en,
                        "dropoff_address": (f"{t.dropoff_road}, {t.dropoff_township}"),
                        "dropoff_latitude": float(t.dropoff_latitude),
                        "dropoff_longitude": float(t.dropoff_longitude),
                        "dropoff_sequence": t.dropoff_sequence,

                        "pickup_stop_id": t.pickup_stop_id,
                        "pickup_stop_name": t.pickup_name_en,
                        "pickup_address": (f"{t.pickup_road}, {t.pickup_township}"),
                        "pickup_latitude": float(t.pickup_latitude),
                        "picup_longitude": float(t.pickup_longitude),
                        "pickup_sequence": t.pickup_sequence
                    },
                    # Add a penalty to the score to prioritize direct routes
                    "score": (o["walking_distance"] + d["walking_distance"] + 500 - first_leg_stop_count)-second_leg_stop_count
                })
    # If no valid transfer routes exist, return None
    if not transfer_routes:
        return None

    # Sort primarily by highest score, secondarily by minimum dropoff_sequence
    transfer_routes.sort(
        key=lambda x: (-x["score"], 
                       x["transfer"]["dropoff_sequence"],
                      -x["transfer"]["pickup_sequence"])
    )

    # Return only the best matching row
    return transfer_routes[0]

#===================================================
# MAING FUNCTION
#===================================================
def find_ybs_routes(
    db,
    origin,
    destination
):
    """
    Find minimum-distance YBS route.

    Priority:
        1. Direct routes
        2. Transfer routes

    Selection:
        Minimum total_distance_m
    """

    # =======================================
    # Coordinates
    # =======================================

    origin_lat = origin["lat"]
    origin_lng = origin["lng"]

    destination_lat = destination["lat"]
    destination_lng = destination["lng"]

    # =======================================
    # Nearby origin stops
    # =======================================

    nearby_origins = get_nearest_stops_for_origin(
        db,
        origin_lat,
        origin_lng,
        limit=6
    )

    # =======================================
    # Nearby destination stops
    # =======================================

    nearby_destinations = (
        get_nearest_stops_for_destination(
            db,
            destination_lat,
            destination_lng,
            limit=6
        )
    )

    if (
        not nearby_origins
        or not nearby_destinations
    ):
        return None

    # =======================================
    # Expand services
    # =======================================

    origins = expand_services(
        nearby_origins
    )

    destinations = expand_services(
        nearby_destinations
    )

    if not origins or not destinations:
        return None

    # =======================================
    # DIRECT
    # =======================================

    direct_candidates = find_direct_routes(
        origins,
        destinations
    )

    built_direct_routes = []

    for candidate in direct_candidates:

        try:

            route = build_direct_route(
                db,
                candidate
            )

            if route:
                built_direct_routes.append(
                    route
                )

        except Exception as e:

            print(
                "Failed to build direct route:",
                e
            )

    # =======================================
    # Select shortest direct route
    # =======================================

    if built_direct_routes:

        best_direct = min(
            built_direct_routes,
            key=lambda route:
                route["total_distance_m"]
        )

        return best_direct

    # =======================================
    # TRANSFER
    # =======================================

    transfer_candidates = find_transfer_routes(
        db,
        origins,
        destinations
    )

    if not transfer_candidates:
        return None

    if isinstance(
        transfer_candidates,
        dict
    ):
        transfer_candidates = [
            transfer_candidates
        ]

    built_transfer_routes = []

    for candidate in transfer_candidates:

        try:

            route = build_transfer_route(
                db,
                candidate
            )

            if route:
                built_transfer_routes.append(
                    route
                )

        except Exception as e:

            print(
                "Failed to build transfer route:",
                e
            )

    # =======================================
    # Select shortest transfer route
    # =======================================

    if not built_transfer_routes:
        return None

    best_transfer = min(
        built_transfer_routes,
        key=lambda route:
            route["total_distance_m"]
    )

    return best_transfer

#================Author by;=====================#
#   ┓ ┏┏┓┳  ┏┓┓┏┓┏┏┓  ┓┏┓┓┏┏┓┓ ┏  ┳┓┏┓┳┳┓┏┓     #
#   ┃┃┃┣┫┃  ┃┃┣┫┗┫┃┃  ┃┫ ┗┫┣┫┃┃┃  ┃┃┣┫┃┃┃┃┓     #
#   ┗┻┛┛┗┻  ┣┛┛┗┗┛┗┛  ┛┗┛┗┛┛┗┗┻┛  ┛┗┛┗┻┛┗┗┛     #
#===============================================#                                      