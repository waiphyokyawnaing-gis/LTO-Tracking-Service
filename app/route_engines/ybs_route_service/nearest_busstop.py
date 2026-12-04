from sqlalchemy import text
import json
from app.route_engines.ybs_route_service.services import get_route_by_foot
#=================================================================================================
#    ::::    ::: ::::::::::     :::     :::::::::  :::::::::  :::   :::               
#    :+:+:   :+: :+:          :+: :+:   :+:    :+: :+:    :+: :+:   :+:               
#    :+:+:+  +:+ +:+         +:+   +:+  +:+    +:+ +:+    +:+  +:+ +:+                
#    +#+ +:+ +#+ +#++:++#   +#++:++#++: +#++:++#:  +#++:++#+    +#++:                 
#    +#+  +#+#+# +#+        +#+     +#+ +#+    +#+ +#+    +#+    +#+                  
#    #+#   #+#+# #+#        #+#     #+# #+#    #+# #+#    #+#    #+#                  
#    ###    #### ########## ###     ### ###    ### #########     ###                  
#    :::::::::  :::    :::  ::::::::        :::::::: ::::::::::: ::::::::  :::::::::  
#    :+:    :+: :+:    :+: :+:    :+:      :+:    :+:    :+:    :+:    :+: :+:    :+: 
#    +:+    +:+ +:+    +:+ +:+             +:+           +:+    +:+    +:+ +:+    +:+ 
#    +#++:++#+  +#+    +:+ +#++:++#++      +#++:++#++    +#+    +#+    +:+ +#++:++#+  
#    +#+    +#+ +#+    +#+        +#+             +#+    +#+    +#+    +#+ +#+        
#    #+#    #+# #+#    #+# #+#    #+#      #+#    #+#    #+#    #+#    #+# #+#        
#    #########   ########   ########        ########     ###     ########  ###        
#    :::::::::: ::::::::::: ::::    ::: ::::::::: ::::::::::: ::::    :::  ::::::::   
#    :+:            :+:     :+:+:   :+: :+:    :+:    :+:     :+:+:   :+: :+:    :+:  
#    +:+            +:+     :+:+:+  +:+ +:+    +:+    +:+     :+:+:+  +:+ +:+         
#    :#::+::#       +#+     +#+ +:+ +#+ +#+    +:+    +#+     +#+ +:+ +#+ :#:         
#    +#+            +#+     +#+  +#+#+# +#+    +#+    +#+     +#+  +#+#+# +#+   +#+#  
#    #+#            #+#     #+#   #+#+# #+#    #+#    #+#     #+#   #+#+# #+#    #+#  
#    ###        ########### ###    #### ######### ########### ###    ####  ########                                                                                       
#=============================================================================================                                                                                                                                                                     


#================================================
# 1. FIND NEAREST BUS STOP BY USING BEELINE DISTANCE
#================================================
def get_nearest_stops_by_beeline(db, lat, lng, limit=10):
    sql = text("""
    WITH nearest_stops AS (
        SELECT
            b.bus_stop_id,
            b.name_en,
            b.road_en,
            b.township,
            b.station_id,
            b.point_x AS lng,
            b.point_y AS lat,
            
            ST_DistanceSphere(
                b.geom,
                ST_SetSRID(ST_MakePoint(:lng,:lat), 4326)
            ) AS bee_line_distance
        FROM busstop b
        ORDER BY
            b.geom <-> ST_SetSRID(ST_MakePoint(:lng,:lat), 4326)
        LIMIT :limit
    )
    SELECT
        n.bus_stop_id,
        n.name_en,
        n.road_en,
        n.township,
        n.station_id,
        n.lng,
        n.lat,
        n.bee_line_distance,
        json_agg(
            json_build_object(
                'service_id', s.service_id,
                'sequence', s.sequence
            )
            ORDER BY s.service_id
        ) AS services
    FROM nearest_stops n
    LEFT JOIN service_stops s
        ON n.bus_stop_id = s.bus_stop_id
    GROUP BY
        n.bus_stop_id,
        n.name_en,
        n.road_en,
        n.township,
        n.station_id,
        n.lng,
        n.lat,
        n.bee_line_distance
    ORDER BY
        n.bee_line_distance
    """)

    return db.execute(
        sql,
        {
            "lat": lat,
            "lng": lng,
            "limit": limit
        }
    ).mappings().all()

#================================================
# 2.1 NEAREST BUS STOPS OF ORIGIN LOCATION
#================================================
def get_nearest_stops_for_origin(
    db,
    lat,
    lng,
    limit=5
):
    stops = get_nearest_stops_by_beeline(
        db,
        lat,
        lng,
        limit
    )

    result = []

    # ---------------------------------------
    # Calculate walking route for each stop
    # ---------------------------------------

    for stop in stops:

        route = get_route_by_foot(
            lng,
            lat,
            stop["lng"],
            stop["lat"]
        )

        if route is None:
            continue

        walking_distance = (
            round(route["distance"], 1)
            if route.get("distance") is not None
            else None
        )

        # Skip if walking distance unavailable
        if walking_distance is None:
            continue

        walking_duration = (
            round(route["duration"], 1)
            if route.get("duration") is not None
            else None
        )

        if walking_duration is None:
            continue

        result.append({
            "bus_stop_id":
                stop["bus_stop_id"],

            "name_en":
                stop["name_en"],

            "address":
                (f"{stop['road_en']}, {stop['township']}"),

            "station_id":
                stop["station_id"],

            "lat":
                float(stop["lat"]),

            "lng":
                float(stop["lng"]),

            "bee_line_distance":
                round(
                    stop["bee_line_distance"],
                    1
                ),

            "walking_distance":
                walking_distance,

            "walking_duration":
                walking_duration,

            "walking_geometry":
                route.get("geometry"),

            "services":
                stop.get("services", [])
        })

    # ---------------------------------------
    # No valid stops
    # ---------------------------------------

    if not result:
        return []

    # ---------------------------------------
    # Sort by actual walking distance
    # ---------------------------------------

    result.sort(
        key=lambda x: x["walking_distance"]
    )

    # ---------------------------------------
    # Best station
    # ---------------------------------------

    best_station = result[0]["station_id"]

    print(
        f"Best station: {best_station}"
    )

    # ---------------------------------------
    # Keep stops belonging to best station
    # ---------------------------------------

    best_stops = [
        stop
        for stop in result
        if stop["station_id"] == best_station
    ]

    # ---------------------------------------
    # Limit result
    # ---------------------------------------

    return best_stops[:limit]

#================================================
#  2.2 NEAREST BUS STOPS OF DESTINATION LOCATION
# ===============================================    
def get_nearest_stops_for_destination(
    db,
    lat,
    lng,
    limit=5
):
    stops = get_nearest_stops_by_beeline(
        db,
        lat,
        lng,
        limit
    )

    result = []

    # ---------------------------------------
    # Calculate walking route for each stop
    # ---------------------------------------

    for stop in stops:

        route = get_route_by_foot(
            stop["lng"],
            stop["lat"],
            lng,
            lat,
        )

        if route is None:
            continue

        walking_distance = (
            round(route["distance"], 1)
            if route.get("distance") is not None
            else None
        )

        # Skip if walking distance unavailable
        if walking_distance is None:
            continue

        walking_duration = (
                    round(route["duration"], 1)
                    if route.get("duration") is not None
                    else None
                )
        
        if walking_duration is None:
            continue

        result.append({
            "bus_stop_id":
                stop["bus_stop_id"],

            "name_en":
                stop["name_en"],

            "address":
                (f"{stop['road_en']}, {stop['township']}"),

            "station_id":
                stop["station_id"],

            "lat":
                float(stop["lat"]),

            "lng":
                float(stop["lng"]),

            "bee_line_distance":
                round(
                    stop["bee_line_distance"],
                    1
                ),

            "walking_distance":
                walking_distance,

            "walking_duration":
                walking_duration,

            "walking_geometry":
                route.get("geometry"),

            "services":
                stop.get("services", [])
        })

    # ---------------------------------------
    # No valid stops
    # ---------------------------------------

    if not result:
        return []

    # ---------------------------------------
    # Sort by actual walking distance
    # ---------------------------------------

    result.sort(
        key=lambda x: x["walking_distance"]
    )

    # ---------------------------------------
    # Best station
    # ---------------------------------------

    best_station = result[0]["station_id"]

    print(
        f"Best station: {best_station}"
    )

    # ---------------------------------------
    # Keep stops belonging to best station
    # ---------------------------------------

    best_stops = [
        stop
        for stop in result
        if stop["station_id"] == best_station
    ]

    # ---------------------------------------
    # Limit result
    # ---------------------------------------

    return best_stops[:limit]

#================================================
# 3. EXPAND TO GET SERVICE ID OF EACH BUS STOP
#================================================
def expand_services(stops):
    result = []

    for stop in stops:
        services = stop.get("services", [])

        for service in services:
            service_id = service.get("service_id")
            sequence = service.get("sequence")

            if service_id is None or sequence is None:
                continue

            result.append({
                "bus_stop_id": stop["bus_stop_id"],
                "name_en": stop["name_en"],
                "address": stop["address"],
                "latitude": stop["lat"],
                "longitude": stop["lng"],
                "station_id": stop["station_id"],
                "bee_line_distance": stop["bee_line_distance"],
                "walking_distance": stop["walking_distance"],
                "walking_duration": stop["walking_duration"],
                "walking_geometry": stop.get("walking_geometry"),
                "service_id": int(service_id),
                "sequence": int(sequence)
            })

    return result

def get_stop_coordinates(
    db,
    bus_stop_id: int
):

    row = db.execute(
        text("""
            SELECT
                ST_X(geom) AS lon,
                ST_Y(geom) AS lat
            FROM busstop
            WHERE bus_stop_id = :id
        """),
        {
            "id": int(bus_stop_id)
        }
    ).fetchone()

    if row is None:
        return None

    return (
        float(row.lon),
        float(row.lat)
    )

#================Author by;=====================#
#   ┓ ┏┏┓┳  ┏┓┓┏┓┏┏┓  ┓┏┓┓┏┏┓┓ ┏  ┳┓┏┓┳┳┓┏┓     #
#   ┃┃┃┣┫┃  ┃┃┣┫┗┫┃┃  ┃┫ ┗┫┣┫┃┃┃  ┃┃┣┫┃┃┃┃┓     #
#   ┗┻┛┛┗┻  ┣┛┛┗┗┛┗┛  ┛┗┛┗┛┛┗┗┻┛  ┛┗┛┗┻┛┗┗┛     #
#===============================================# 