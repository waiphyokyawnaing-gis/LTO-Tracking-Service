from shapely.geometry import shape, mapping, LineString, MultiLineString
from shapely.ops import unary_union, linemerge
from sqlalchemy import text
from shapely import wkb
from app.config import settings
#==========================================================#
#        ____        _ __    ___                           #
#       / __ )__  __(_) /___/ (_)___  ____ _               #
#      / __  / / / / / / __  / / __ \/ __ `/               #
#     / /_/ / /_/ / / / /_/ / / / / / /_/ /                #
#    /_____/\__,_/_/_/\__,_/_/_/ /_/\__, /                 #
#       ______                     /____/_                 #
#      / ____/__  ____  ____ ___  ___  / /________  __     #
#     / / __/ _ \/ __ \/ __ `__ \/ _ \/ __/ ___/ / / /     #
#    / /_/ /  __/ /_/ / / / / / /  __/ /_/ /  / /_/ /      #
#    \____/\___/\____/_/ /_/ /_/\___/\__/_/   \__, /       #
#       / __/_  ______  _____/ /_(_)___  ____/____/_       #
#      / /_/ / / / __ \/ ___/ __/ / __ \/ __ \/ ___/       #
#     / __/ /_/ / / / / /__/ /_/ / /_/ / / / (__  )        #
#    /_/  \__,_/_/ /_/\___/\__/_/\____/_/ /_/____/         #
#                                                          #
#                                                          #
#==========================================================#
###### CONVERT GEOJSON GEOMETRY TO SHAPELY
#===============================================
def geojson_to_shapely(geometry):
    """
    Convert GeoJSON geometry dict to Shapely geometry.
    """
    if not geometry:
        return None

    try:
        geom = shape(geometry)

        if geom.is_empty:
            return None

        return geom

    except Exception as e:
        print(f"Invalid GeoJSON geometry: {e}")
        return None
#===============================================
######## BUILD GEOMETRY ########################
#===============================================
def build_geometry(
    db,
    service_id: int,
    origin_seq: int,
    dest_seq: int
):

    sql = text("""
        SELECT
            distance_km,
            from_stop_id AS bus_stop_id,
            ST_AsBinary(geom) AS geom
        FROM route
        WHERE service_id = :service_id
          AND from_sequence >= :origin_seq
          AND to_sequence <= :dest_seq
        ORDER BY from_sequence
    """)

    rows = db.execute(
        sql,
        {
            "service_id": int(service_id),
            "origin_seq": int(origin_seq),
            "dest_seq": int(dest_seq)
        }
    ).fetchall()

    # =======================================
    # Stop list
    # =======================================

    bus_stop_ids = [
        int(row.bus_stop_id)
        for row in rows
        if row.bus_stop_id is not None
    ]

    # =======================================
    # Distance
    # =======================================

    distance_m = round(
        sum(
            float(row.distance_km or 0)
            for row in rows
        ) * 1000,
        2
    )

    # =======================================
    # Stop count
    # =======================================

    stop_count = len(bus_stop_ids)

    # =======================================
    # Bus travel duration
    #
    # 20 km/h average speed
    # =======================================

    travel_duration_sec = (
        distance_m * 3.6
    ) / settings.BUS_SPEED_KMH

    # =======================================
    # Bus catching / stop time
    # =======================================

    stop_duration_sec = (
        stop_count
        * settings.BUS_STOPPING_DURATION_SEC
    )

    # =======================================
    # Initial bus waiting / catching time
    # =======================================

    waiting_duration_sec = (
        settings.BUS_WAITING_TIME_SEC
    )

    # =======================================
    # Total bus duration
    # =======================================

    duration_sec = int(round(
        travel_duration_sec
        + stop_duration_sec
        + waiting_duration_sec
    ))

    # =======================================
    # Geometry
    # =======================================

    geometries = []

    for row in rows:

        if row.geom is None:
            continue

        try:

            geom = wkb.loads(
                bytes(row.geom)
            )

            if not geom.is_empty:
                geometries.append(geom)

        except Exception as e:

            print(
                f"Invalid geometry "
                f"service={service_id}: {e}"
            )

    # =======================================
    # No geometry
    # =======================================

    if not geometries:

        return {
            "distance_m": distance_m,
            "duration_sec": duration_sec,
            "stop_count": stop_count,
            "stop_list": bus_stop_ids,

            "geometry": {
                "type": "LineString",
                "coordinates": []
            }
        }

    # =======================================
    # Merge geometry
    # =======================================

    try:

        merged = linemerge(
            unary_union(geometries)
        )

    except Exception:

        merged = unary_union(
            geometries
        )

    # =======================================
    # Result
    # =======================================

    return {

        "distance_m":
            distance_m,

        "duration_sec":
            duration_sec,

        "stop_count":
            stop_count,

        "stop_list":
            bus_stop_ids,

        "geometry":
            mapping(merged)
    }
#================================================
### COMBINE ROUTE GEOMETRIES ####################
#================================================
def combine_route_geometries(geometries):
    """
    Combine walking + bus geometries.

    Input:
        [
            geojson_geometry,
            geojson_geometry,
            ...
        ]

    Output:
        GeoJSON geometry.
    """

    shapely_geometries = []

    for geometry in geometries:

        if not geometry:
            continue

        geom = geojson_to_shapely(geometry)

        if geom is None:
            continue

        # Handle MultiLineString
        if geom.geom_type == "MultiLineString":
            shapely_geometries.extend(list(geom.geoms))

        # Handle LineString
        elif geom.geom_type == "LineString":
            shapely_geometries.append(geom)

        # Ignore unexpected geometry types
        else:
            print(
                f"Skipping geometry type: {geom.geom_type}"
            )

    if not shapely_geometries:
        return {
            "type": "LineString",
            "coordinates": []
        }

    try:

        # Merge connected pieces
        merged = linemerge(
            unary_union(shapely_geometries)
        )

    except Exception as e:

        print(f"Geometry merge failed: {e}")

        # Fallback
        merged = MultiLineString(
            shapely_geometries
        )

    return mapping(merged)
#================================================
###### BUILD DIRECT ROUTE #########
#================================================
def build_direct_route(
    db,
    candidate
):
    """
    Build one complete direct YBS route.

    WALK → BUS → WALK
    """

    origin = candidate["origin"]
    destination = candidate["destination"]

    service_id = int(
        candidate["service_id"]
    )

    # =======================================
    # 1. Bus geometry
    # =======================================

    bus = build_geometry(
        db=db,
        service_id=service_id,
        origin_seq=int(
            origin["sequence"]
        ),
        dest_seq=int(
            destination["sequence"]
        )
    )

    if not bus:
        return None

    # =======================================
    # 2. combine geometry
    # =======================================
    geometries = [


    #1. Origin -> Start bus stop
    origin.get("walking_geometry"),

    #2. Start bus stop -> End bus stop
    bus.get("geometry"),

    #3. End bus stop -> Destination 
    destination.get("walking_geometry")
    ]

    final_geometry = combine_route_geometries(
        geometries
    )

    #==========================================
    # 3. Distance and Duration for walking 
    #==========================================
    
    origin_walk_distance = float(
            origin.get("walking_distance") or 0
        )    

    destination_walk_distance = float(
        destination.get("walking_distance") or 0
    )

    # Walking duration
    origin_walk_duration = origin.get(
        "walking_duration"
    )

    destination_walk_duration = destination.get(
        "walking_duration"
    )

    # =======================================
    # 4. Legs
    # =======================================

    legs = [

        # -----------------------------------
        # Origin → Bus Stop
        # -----------------------------------

        {
            "type": "walk",

            "distance_m": origin_walk_distance,

            "duration_sec": origin_walk_duration
        },

        # -----------------------------------
        # Bus
        # -----------------------------------

        { 

            "type": "bus",

            "distance_m":
                bus["distance_m"],
            
            "duration_sec":
                bus["duration_sec"],

            "service_id": service_id,
            
            "stop_count":
                bus["stop_count"],

            "start_stop": 
                    {  
                        
                        "bus_stop_id":
                            origin["bus_stop_id"],

                        "name":
                            origin["name_en"],
            
                        "address":
                            origin["address"],
            
                        "latitude":
                            origin["latitude"],
            
                        "longitude":
                            origin["longitude"],
            
                        "start_sequence":
                            int(origin["sequence"])

                    },

            "end_stop": 
                    {

                    "bus_stop_id":
                        destination["bus_stop_id"],

                    "name":
                        destination["name_en"],
        
                    "address":
                        destination["address"],

                    "latitude":
                        destination["latitude"],

                    "longitude":
                        destination["longitude"],
                    
                    "end_sequence":
                        int(destination["sequence"]),

                    }

        },

        # -----------------------------------
        # Bus Stop → Destination
        # -----------------------------------

        {
            "type": "walk",

            "distance_m": destination_walk_distance,

            "duration_sec": destination_walk_duration
        }
    ]

    # =======================================
    # 5. Total distance, duration and stop count
    # =======================================
    total_distance_m = 0.0
    total_duration_sec = 0
    total_bus_stop_count = 0
    
    total_distance_m = sum(
        leg["distance_m"]
        for leg in legs
    )

    # =======================================
    # 5. Total duration
    # =======================================

    total_duration_sec = sum(
        leg["duration_sec"]
        for leg in legs
    )

    # =======================================
    # 6. Total bus stops
    # =======================================

    total_bus_stop_count = sum(
        leg.get("stop_count", 0)
        for leg in legs
    )

    
    # =======================================
    # 7. Return complete route
    # =======================================

    return {

        "type": "direct",

        "total_distance_m":
            round(total_distance_m, 1),
        
        "total_duration_sec":
            int(total_duration_sec),
        
        "bus_stop_count":
            int(total_bus_stop_count),

        "service_ids": [
            service_id
        ],

        "transfer": None,

        "legs": legs,        

        "geometry":
            final_geometry,

    }
#=====================================================
######### BUILD TRANSFER ROUTE #######################
#=====================================================
def build_transfer_route(db, route):
    """
    Build:

        WALK → BUS1 → BUS2 → WALK
    """

    origin = route["origin_leg"]
    destination = route["destination_leg"]
    transfer = route["transfer"]

    # ---------------------------------------
    # BUS 1
    # Origin stop → transfer dropoff stop
    # ---------------------------------------

    bus1 = build_geometry(
        db=db,
        service_id=origin["service_id"],
        origin_seq=origin["sequence"],
        dest_seq=transfer["dropoff_sequence"]
    )
    # ---------------------------------------
    # BUS 2
    # Transfer pickup stop → destination stop
    # ---------------------------------------

    bus2 = build_geometry(
        db=db,
        service_id=destination["service_id"],
        origin_seq=transfer["pickup_sequence"],
        dest_seq=destination["sequence"]
    )

    # ---------------------------------------
    # Combine
    # ---------------------------------------

    geometries = [

        # 1. Origin → first bus stop
        origin.get("walking_geometry"),

        # 2. First bus
        bus1.get("geometry"),

        # 3. Second bus
        bus2.get("geometry"),

        # 4. Last bus stop → destination
        destination.get("walking_geometry")
    ]

    final_geometry = combine_route_geometries(
        geometries
    )

    #==========================================
    # legs
    #==========================================
    legs = [
                {
                    "type": "walk",
                    
                    "distance_m": origin.get(
                        "walking_distance"
                    ),
                    "duration_sec": origin.get(
                        "walking_duration"
                    )
                },
    
                {
                    "type": "bus",
                    "distance_m": bus1["distance_m"],
                    "duration_sec": bus1["duration_sec"],
                    "service_id": origin.get("service_id"),
                    "stop_count": bus1["stop_count"],
                    "start_stop": {
                        "bus_stop_id": origin.get("bus_stop_id"),
                        "name": origin.get("name_en"),
                        "address": origin.get("address"),
                        "latitude": origin.get("latitude"),
                        "longitude": origin.get("longitude"),
                        "start_sequence": origin.get("sequence")
                    },
                    "end_stop": {
                        "bus_stop_id": transfer.get("dropoff_stop_id"),
                        "name": transfer.get("dropoff_stop_name"),
                        "address": transfer.get("dropoff_address"),
                        "latitude": transfer.get("dropoff_latitude"),
                        "longitude": transfer.get("dropoff_longitude"),
                        "end_sequence": transfer.get("dropoff_sequence")
                    }              
                        },
    
                {
                    "type": "bus",
                    "distance_m": bus2["distance_m"],
                    "duration_sec": bus2["duration_sec"],
                    "service_id": destination.get("service_id"),                            
                    "stop_count": bus2["stop_count"],
                    "start_stop": {
                        "bus_stop_id": transfer.get("pickup_stop_id"),
                        "name": transfer.get("pickup_stop_name"),
                        "address": transfer.get("pickup_address"),
                        "latitude": transfer.get("pickup_latitude"),
                        "longitude": transfer.get("picup_longitude"),
                        "end_sequence": transfer.get("dropoff_sequence")
                                    },
                    "end_stop": {
                        "bus_stop_id": destination.get("bus_stop_id"),
                        "name": destination.get("name_en"),
                        "address": destination.get("address"),
                        "latitude": destination.get("latitude"),
                        "longitude": destination.get("longitude"),
                        "start_sequence": destination.get("sequence")
                                    } 
                },
                {
                    "type": "walk",
                                    
                    "distance_m": destination.get(
                        "walking_distance"
                                    ),

                    "duration_sec": destination.get(
                        "walking_duration"
                                    )
                }
            ]

    #------------------------------------------
    # Total Distance and Duration
    #------------------------------------------
    total_distance_m = 0.0
    total_duration_sec = 0
    total_bus_stop_count = 0

    total_distance_m = sum(
            leg["distance_m"]
            for leg in legs
        )
    
        # =======================================
        # 5. Total duration
        # =======================================
    
    total_duration_sec = sum(
            leg["duration_sec"]
            for leg in legs
        )
    
        # =======================================
        # 6. Total bus stops
        # =======================================
    
    total_bus_stop_count = sum(
            leg.get("stop_count", 0)
            for leg in legs
        )

    return {
        "type": "transfer",
        "total_distance_m": total_distance_m,
        "total_duration_sec": total_duration_sec,
        "bus_stop_count": total_bus_stop_count,

        "service_ids": f"{origin['service_id']}, {destination['service_id']}",    

        "transfer": transfer,

        "legs": legs,

        "geometry": final_geometry
    }

#================Author by;=====================#
#   ┓ ┏┏┓┳  ┏┓┓┏┓┏┏┓  ┓┏┓┓┏┏┓┓ ┏  ┳┓┏┓┳┳┓┏┓     #
#   ┃┃┃┣┫┃  ┃┃┣┫┗┫┃┃  ┃┫ ┗┫┣┫┃┃┃  ┃┃┣┫┃┃┃┃┓     #
#   ┗┻┛┛┗┻  ┣┛┛┗┗┛┗┛  ┛┗┛┗┛┛┗┗┻┛  ┛┗┛┗┻┛┗┗┛     #
#===============================================# 