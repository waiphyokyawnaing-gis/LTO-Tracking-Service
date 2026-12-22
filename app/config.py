from pydantic_settings import BaseSettings, SettingsConfigDict
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent

class Settings(BaseSettings):
    PROJECT_NAME: str = "A Geolocation-Based LTO Operational Management & Intelligence System"
    DATABASE_URL: str
    REDIS_URL: str = "redis://localhost:6379/0"
    OSRM_BASE_URL: str
    OSRM_CAR_URL: str
    OSRM_BICYCLE_URL: str
    OSRM_FOOT_URL: str
    API_KEY: str

    # Timezone settings 
    MYANMAR_TZ: str = "Asia/Yangon"

    TIMEZONE: str = "Asia/Yangon"
#----------------------------------------------------------------    
##### -------MOVEMENT CLASSIFICATION THRESHOLDS----------- ######
#----------------------------------------------------------------
    # GPS quality thresholds
    GPS_MAX_ACCURACY_M: int = 35
    OFFLINE_SEC: int = 600               # 10 min (prevent long hidden gaps)
    TRACKING_NORMAL_INTERVAL_SEC: int = 120
    TRACKING_DELAY_SEC: int = 300

    # Stationary
    STOP_MAX_SPEED_KMH: float = 3.0
    STOP_MAX_DRIFT_METERS: float = 30.0
    STOP_MIN_DURATION_SEC: int = 120

    # Walking
    WALK_MAX_SPEED_KMH: float = 10.0
    WALK_MIN_DISTANCE_METERS: float = 20.0
    WALK_MIN_DURATION_SEC: int = 60
    WALK_MAX_REASONABLE_DISTANCE_METERS: int = 3000

    # URBAN MOVEMENT
    URBAN_MAX_SPEED_KMH: float = 40.0
    URBAN_MIN_DISTANCE_METERS: float = 50.0
    URBAN_MIN_DURATION_SEC: int = 60

    # HIGHWAY MOVEMENT
    HIGHWAY_MAX_SPEED_KMH: float = 70.0
    HIGHWAY_MIN_DISTANCE_METERS: float = 100.0
    HIGHWAY_MIN_DURATION_SEC: int = 60

    # FAST MOVEMENT
    FAST_MAX_SPEED_KMH: float = 60.0

    # GPS JUMP
    GPS_JUMP_SPEED_KMH: float = 70.0
###------------------------------------------------###

    # Operational Business Hours (24-hour format)
    WORK_START_HOUR: int = 6    # 05:00 AM I got tracking data from some lto at 6:00 AM
    WORK_END_HOUR: int = 19     # 07:00 PM cutoff 


    # Monitor Thresholds
    OFFLINE_MIN_THRESHOLD_MINUTES: int = 15
    STOP_MIN_THRESHOLD_MINUTES: int = 3
    SCHEDULER_INTERVAL_MINUTES: int = 5
    ROUTE_SCHEDULER_INTERVAL_MINUTES: int = 20



    MAX_WORKING_SEC: int = 8 * 60 * 60  # 8 hours in seconds
    COLLECTION_TIME_PER_CLIENT_SEC: float = 10.0 * 60  # 10 minutes average time spent per client in seconds

    DEFAULT_GPS_STOP_THRESHOLD_SEC: int = 120  # Minimum seconds to consider a stop

    #***### Geotagging and Location Rules ###***#
    # Location Business Rules
    LOCATION_HOME_RADIUS_M: int = 50
    WARD_VILLAGE_RADIUS_M: int = 500
        
    # Photo Rules
    PHOTO_MAX_ACCURACY_M: int = 50
        
    # Movement & Timing Rules
    MIN_MOVEMENT_TOLERANCE_M: int = 100
    MAX_REASONABLE_SPEED_KMH: float = 60.0
    SUBMISSION_LATE_THRESHOLD_SEC: int = 900
    MIN_MOVEMENT_TIME_SEC: int = 120

    BUS_SPEED_KMH: float = 20.0
    BUS_STOPPING_DURATION_SEC: int = 10
    BUS_WAITING_TIME_SEC: int = 180
    WALK_THRESHOLD_M: int = 1000

    MIN_DURATION_FOR_ROUTE_PROPOSE: float = 4 * 60 * 60
    MAX_DURATION_FOR_ROUTE_PROPOSE: float = 8 * 60 * 60
    MIN_STOP_COUNT_FOR_ROUTE_PROPOSE: int = 12
    MAX_ROUTE_DISTANCE_KM: int = 2

    ##------------------------------------------------------##
    ## --------------Service Area Settings -----------------##
    ##------------------------------------------------------##
    # Grid generation parameters
    DEFAULT_RINGS_COUNT: int = 5
    DEFAULT_POINTS_PER_RING: int = 24

    # Default alpha parameter for concave hull (adjust based on point density)
    ALPHA_SHAPE_PARAM: float = 1.2    

    # Buffer Setting
    # Buffer radius safety bounds (meters)
    MIN_BUFFER_RADIUS_M: float = 50.0
    MAX_BUFFER_RADIUS_M: float = 3000.0


    # OSRM payload count
    MAX_OSRM_WAYPOINTS: int = 80

    MIN_SUSPICION_SCORE: float = 40.0   


    WATER_BODY_MAX_ROAD_DISTANCE_M: float = 20.0
    

    model_config = SettingsConfigDict(
        env_file=BASE_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

settings = Settings()


