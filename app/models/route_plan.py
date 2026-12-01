from sqlalchemy import (
                            Column, Integer, String, Float, SmallInteger, 
                            Date, BigInteger, ForeignKey, DateTime
                            )
from geoalchemy2 import Geometry
from sqlalchemy.sql import func
from sqlalchemy.ext.declarative import declarative_base

Base = declarative_base()

class LtoPlanStop(Base):
        __tablename__ = 'tbl_LitRoutePlanStops'

        planStopId = Column(Integer, primary_key=True, autoincrement=True)
        routePlanId = Column(Integer, nullable=False)
        planBy = Column(Integer, nullable=False)
        planDate = Column(Date, nullable=False)
        
        stopType = Column(SmallInteger, nullable=False) # 0 = START, 1 = CONTRACT
        selectionOrder = Column(Integer, nullable=True) # NULL for START
        sequenceNo = Column(Integer, nullable=False)    # 0 = START, 1+ = final route
        contractId = Column(String(25), nullable=True)
        caseId = Column(String(25), nullable=True)
        
        planLatitude = Column(Float, nullable=False)
        planLongitude = Column(Float, nullable=False)
        # geom = Column(Geometry('POINT', srid=4326), nullable=False)
        
        homeLocationStatus = Column(String(3), nullable=True)
        visitDuration_sec = Column(Integer, nullable=False, default=0)
        stopStatus = Column(String(3), nullable=False, default='PENDING')
        
        travelMode = Column(String(3), nullable=True)
        routeMode = Column(String(3), nullable=True)
        planStatus = Column(String(3), nullable=True)
        reviewby = Column(Integer, nullable=True)
        plannedAt = Column(DateTime(timezone=True), nullable=False, index=True)
        reviewedAt = Column(DateTime(timezone=True), nullable=False, index=True)

class LtoPlanRouteSegment(Base):
        __tablename__ = 'tbl_LitRoutePlanSegments'

        segmentId = Column(BigInteger, primary_key=True, autoincrement=True)
        planPlanId = Column(Integer, nullable=False)
        sequenceNo = Column(Integer, nullable=False)
        
        fromStopId = Column(BigInteger, ForeignKey('tbl_LitRoutePlanStops.planStopId'), nullable=False)
        toStopId = Column(BigInteger, ForeignKey('tbl_LitRoutePlanStops.planStopId'), nullable=False)
        
        travelMode = Column(String(3), nullable=False)
        distance_m = Column(Float, nullable=False)
        duration_sec = Column(Integer, nullable=False)
        
        geom = Column(Geometry('LINESTRING', srid=4326), nullable=False)