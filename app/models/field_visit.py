from sqlalchemy import Column, Integer, String, Float, DateTime
from datetime import datetime
from zoneinfo import ZoneInfo
from .assign_contract import Base

class FieldVisit(Base):
    __tablename__ = 'tbl_LitFieldVisit'

    id = Column(Integer, primary_key=True, index=True)
    journalId = Column(Integer, nullable=False)
    planStopId = Column(Integer, nullable=True)
    submitBy = Column(Integer, nullable=False)
    caseId = Column(Integer, nullable=False)
    
    collectionType = Column(String, nullable=False) # FIELD_VISIT, CLIENT_PAID, CASH_COLLECT
    photoStatus = Column(String, nullable=False)    # CLIENT_HOME, RECEIPT, etc.
    
    homeLatitude = Column(Float, nullable=True)
    homeLongitude = Column(Float, nullable=True)
    homeLocationStatus = Column(String)

    photoLatitude = Column(Float, nullable=True)
    photoLongitude = Column(Float, nullable=True)
    photoAccuracy = Column(Float, nullable=True)
    photoTimestamp = Column(DateTime(timezone=False), nullable=True)

    submitLatitude = Column(Float, nullable=False)
    submitLongitude = Column(Float, nullable=False)
    submitAccuracy = Column(Float, nullable=False)
    submitTimestamp = Column(DateTime(timezone=False), nullable=False)

    homePhotoDistance_m = Column(Float, nullable=True)
    homeSubmitDistance_m = Column(Float, nullable=True)
    photoSubmitDistance_m = Column(Float, nullable=True)
    photoSubmitDelay_sec = Column(Integer, nullable=True)

    visitVerificationStatus = Column(String)
    movementStatus = Column(String)
    submissionStatus = Column(String)
    collectionStatus = Column(String, nullable=False)
    url = Column(String, nullable=False)

    createdAt = Column(DateTime(timezone=False), nullable=False, index=True)
    updatedAt = Column(DateTime(timezone=False), 
                           nullable=False, 
                           default=lambda: datetime.now(ZoneInfo("Asia/Myanmar")))