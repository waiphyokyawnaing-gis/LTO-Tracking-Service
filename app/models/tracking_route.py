from datetime import datetime
from zoneinfo import ZoneInfo
from geoalchemy2 import Geometry
from sqlalchemy import BigInteger, Integer, Float, DateTime, Column, String, Date
from app.database import Base
from app.core.constants import TrackingRouteStatus
from app.config import settings

TIMEZONE = ZoneInfo(settings.TIMEZONE)  # Use configured timezone

class CurrentRoute(Base):
    __tablename__ = "tbl_LitTrackingCurrentRoute"

    routeId = Column(Integer, primary_key=True, autoincrement=True)
    routePlanId = Column(BigInteger, nullable=False)
    personTracked = Column(Integer, nullable=False, index=True)
    routeStatus = Column(String(20), nullable=False, default=TrackingRouteStatus.CONTINUOUS.value)
    startTime = Column(DateTime(timezone=False), nullable=False)
    endTime = Column(DateTime(timezone=False), nullable=True)
    startTrackingId = Column(Integer, nullable=False)
    endTrackingId = Column(Integer, nullable=True)
    distance_m = Column(Float, nullable=True)
    actual_moving_time_sec = Column(Float, nullable=True)
    expected_moving_time_sec = Column(Float, nullable=True)
    average_speed_kmh = Column(Float, nullable=True)
    trackingPointCount = Column(Integer, nullable=False)
    dtCreated = Column(DateTime(timezone=False), 
                       nullable=False, 
                       default=lambda: datetime.now(TIMEZONE).replace(tzinfo=None))
    updatedAt = Column(DateTime(timezone=False), 
                           nullable=False, 
                           default=lambda: datetime.now(TIMEZONE).replace(tzinfo=None))
    route_geom = Column(Geometry('LINESTRING', srid=4326), nullable=False)

class DailyRoute(Base):
    __tablename__ = "tbl_LitTrackingDailyRoute"

    routeId = Column(Integer, primary_key=True, autoincrement=True)
    routePlanId = Column(BigInteger, nullable=False)
    personTracked = Column(Integer, nullable=False, index=True)
    routeStatus = Column(String(20), nullable=False, default=TrackingRouteStatus.CONTINUOUS.value)
    startTime = Column(DateTime(timezone=False), nullable=False)
    endTime = Column(DateTime(timezone=False), nullable=True)
    startTrackingId = Column(Integer, nullable=False)
    endTrackingId = Column(Integer, nullable=True)
    distance_m = Column(Float, nullable=True)
    actual_moving_time_sec = Column(Float, nullable=True)
    expected_moving_time_sec = Column(Float, nullable=True)
    average_speed_kmh = Column(Float, nullable=True)
    trackingPointCount = Column(Integer, nullable=False)
    dtCreated = Column(DateTime(timezone=False), 
                       nullable=False, 
                       default=lambda: datetime.now(TIMEZONE).replace(tzinfo=None))
    updatedAt = Column(DateTime(timezone=False), 
                           nullable=False, 
                           default=lambda: datetime.now(TIMEZONE).replace(tzinfo=None))
    route_geom = Column(Geometry('MULTILINESTRING', srid=4326), nullable=False)