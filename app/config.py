from pydantic_settings import BaseSettings, SettingsConfigDict
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent

class Settings(BaseSettings):
    PROJECT_NAME: str = "LTO Tracking Service"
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
    GPS_MAX_ACCURACY_M: int = 50
    OFFLINE_SEC: int = 900
    TRACKING_NORMAL_INTERVAL_SEC: int = 120
    TRACKING_DELAY_SEC: int = 300
    

    # Stationary
    STOP_MAX_SPEED_KMH: float = 3.0
    STOP_MAX_DRIFT_METERS: float = 50.0
    STOP_MIN_DURATION_SEC: int = 120  # Minimum duration to consider a stop

    # Walking
    WALK_MAX_SPEED_KMH: float = 10.0
    WALK_MIN_DISTANCE_METERS: float = 20.0
    WALK_MIN_DURATION_SEC: int = 60  # Minimum duration to consider walking
    WALK_MAX_REASONABLE_DISTANCE_METERS: int = 3000

    # URBAN MOVEMENT
    URBAN_MAX_SPEED_KMH: float = 40.0
    URBAN_MIN_DISTANCE_METERS: float = 50.0
    URBAN_MIN_DURATION_SEC: int = 60  # Minimum duration to consider urban movement

    # HIGHWAY MOVEMENT
    HIGHWAY_MAX_SPEED_KMH: float = 70.0
    HIGHWAY_MIN_DISTANCE_METERS: float = 100.0
    HIGHWAY_MIN_DURATION_SEC: int = 60  # Minimum duration to consider road movement

    # FAST MOVEMENT
    FAST_MAX_SPEED_KMH: float = 80.0

    # GPS JUMP
    GPS_JUMP_SPEED_KMH: float = 80.0
###------------------------------------------------###

    # Operational Business Hours (24-hour format)
    WORK_START_HOUR: int = 8    # 08:00 AM
    WORK_END_HOUR: int = 24     # 06:00 PM cutoff #TESTING


    # Monitor Thresholds
    OFFLINE_MIN_THRESHOLD_MINUTES: int = 15
    STOP_MIN_THRESHOLD_MINUTES: int = 3
    SCHEDULER_INTERVAL_MINUTES: int = 1
    MAX_WORKING_SEC: int = 8 * 60 * 60  # 8 hours in seconds
    COLLECTION_TIME_PER_CLIENT_SEC: float = 10.0 * 60  # 10 minutes average time spent per client in seconds

    # Grid generation parameters
    DEFAULT_RINGS_COUNT: int = 5
    DEFAULT_POINTS_PER_RING: int = 24

    API_KEY: str
    
    # Default alpha parameter for concave hull (adjust based on point density)
    ALPHA_SHAPE_PARAM: float = 1.2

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


    ##------------------------------------------------------##
    ## --------------Minimun Speed Settings ----------------##
    ##------------------------------------------------------##
#     MIN_SPEED_KMH = {
#     TravelMode.MOTORCYCLE: 5.0,
#     TravelMode.CAR: 5.0,
#     TravelMode.BICYCLE: 3.0,
#     TravelMode.FOOT: 1.0,
#     TravelMode.BUS_WALKING: 1.0,
# }

    model_config = SettingsConfigDict(
        env_file=BASE_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

settings = Settings()


