from sqlalchemy import (
                            Column, Integer, String, Float, SmallInteger, 
                            Date, BigInteger, ForeignKey, DateTime
                            )
from geoalchemy2 import Geometry
from zoneinfo import ZoneInfo
from sqlalchemy.sql import func
from sqlalchemy.ext.declarative import declarative_base
from app.config import settings

TIMEZONE = ZoneInfo(settings.TIMEZONE)

Base = declarative_base()

class LtoPlanStop(Base):
        __tablename__ = 'tbl_LitRoutePlanStops'

        planStopId = Column(BigInteger, primary_key=True, autoincrement=True)
        routePlanId = Column(BigInteger, nullable=False)
        planBy = Column(Integer, nullable=False)
        planDate = Column(Date, nullable=False)
        
        stopType = Column(SmallInteger, nullable=False) # 0 = START, 1 = CONTRACT
        selectionOrder = Column(Integer, nullable=True) # NULL for START
        sequenceNo = Column(Integer, nullable=False)    # 0 = START, 1+ = final route
        caseId = Column(BigInteger, nullable=True)
        
        planLatitude = Column(Float, nullable=False)
        planLongitude = Column(Float, nullable=False)
        
        homeLocationStatus = Column(String(3), nullable=True)
        visitDuration_sec = Column(Integer, nullable=False, default=0)
        stopStatus = Column(String(3), nullable=False, default='PND')
        
        travelMode = Column(String(3), nullable=True)
        routeMode = Column(String(3), nullable=True)
        planStatus = Column(String(3), nullable=True)
        reviewby = Column(Integer, nullable=True)
        plannedAt = Column(DateTime(timezone=False), nullable=False, index=True)
        submittedAt = Column(DateTime(timezone=False), nullable=True, index=True)
        reviewedAt = Column(DateTime(timezone=False), nullable=True, index=True)

class LtoPlanRouteSegment(Base):
        __tablename__ = 'tbl_LitRoutePlanSegments'

        segmentId = Column(BigInteger, primary_key=True, autoincrement=True)
        routePlanId = Column(BigInteger, nullable=False)
        sequenceNo = Column(Integer, nullable=False)
        
        fromStopId = Column(BigInteger, ForeignKey('tbl_LitRoutePlanStops.planStopId'), nullable=False)
        toStopId = Column(BigInteger, ForeignKey('tbl_LitRoutePlanStops.planStopId'), nullable=False)
        
        travelMode = Column(String(3), nullable=False)
        distance_m = Column(Float, nullable=False)
        duration_sec = Column(Integer, nullable=False)
        
        geom = Column(Geometry('LINESTRING', srid=4326), nullable=False)