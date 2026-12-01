from sqlalchemy import Column, Integer, String, Float, Boolean, DateTime
from sqlalchemy.orm import declarative_base


Base = declarative_base()

class LtoAssignContract(Base):
    __tablename__ = 'tbl_LitAssignContract'

    id = Column(Integer, primary_key=True, index=True)
    assignedTo = Column(Integer, nullable=False)
    assignedDate = Column(DateTime(timezone=False), nullable=False)
    contractId = Column(Integer, nullable=False, index=True)
    caseId = Column(Integer, nullable=True)
    homeLatitude = Column(Float, nullable=True)
    homeLongitude = Column(Float, nullable=True)
    homeLocationStatus = Column(String, nullable=False) # ACTUAL_HOME, WARD_VILLAGE
    verified = Column(Boolean, nullable=True)
    dueDate = Column(DateTime(timezone=False), nullable=True)
    businessPriority = Column(Integer, nullable=True)
    createdAt = Column(DateTime(timezone=False), nullable=False)
    updatedAt = Column(DateTime(timezone=False), nullable=False)