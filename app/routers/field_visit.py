from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session
from sqlalchemy.ext.asyncio import AsyncSession
from app.schemas.field_visit import (LocationExtractRequest, 
                                    LocationExtractResponse,
                                    visitLog)
from app.services.field_visit.location_service import PhotoLocationExtractionService
from app.database import get_db  
from app.core.security import verify_api_key
from datetime import date
from app.schemas.field_visit import (
    GeotagPhotoLocationResponse,
    SubmissionLocationResponse,
    VisitLogSummary
)
from app.services.field_visit.field_visit_service import FieldVisitService


router = APIRouter(prefix="/collection", tags=["6. Field Visit & Extract Location of Geotagged Photo"])




@router.post("/location-extract", response_model=LocationExtractResponse,
             dependencies=[Depends(verify_api_key)],
             summary="WEB: FORM SUBMISSION RECORD & GEOTAG PHOTO LOCATION",
             description="""
                # FORM SUBMISSION RECORD & GEOTAG PHOTO LOCATION API

This API records field visit form submissions and extracts geolocation metadata from submitted Geotag Photos.

When field staff conduct client field visits, two different location sources are collected:

1. **Form Submission Location** – The GPS coordinates captured at the time the field visit form is submitted.
2. **Geotag Photo Location** – The GPS coordinates extracted from the EXIF metadata of the submitted Geotag Photo, which is captured at the client's location.

### Core Processing

Upon receiving a form submission, the API performs the following operations:

- Records the field visit submission details, including employee ID, client case ID, collection type, photo status, submission coordinates, GPS accuracy, photo URL, and submission timestamp.
- Extracts Latitude, Longitude, GPS Accuracy, and DateTime information from the submitted photo's EXIF metadata.
- Identifies and stores the photo's actual geolocation information.
- Performs **Geolocation-Based Triangle Analysis** using three geographical reference points:
  1. Client Home Location
  2. Form Submission Location
  3. Geotag Photo Location
- Uses the spatial relationships and distances between these three locations to support field visit verification and identify potential location discrepancies.

### Collection Type Codes

The `collectionType` field identifies the type of field visit or payment activity.

| Code | Description | Explanation |
|---|---|---|
| FVT | FIELD_VISIT | Field visit conducted, but no payment was collected from the client. |
| CPD | CLIENT_PAID | Field visit conducted and payment successfully collected from the client. |
| CSC | CASH_COLLECT | Client made a payment through a money transfer. |

### Photo Status Codes

The `photoStatus` field identifies the location or category represented by the submitted Geotag Photo.

| Code | Description | Explanation |
|---|---|---|
| HOM | CLIENT_HOME | Photo captured at the client's home location. |
| WRK | CLIENT_WORKPLACE | Photo captured at the client's workplace. |
| RHM | CLIENT_RELATION_HOME | Photo captured at a relative's home location. |
| RCT | RECEIPT | Photo of a payment receipt or transaction evidence. |
| OTH | OTHERS | Other supporting photographs. |

### Geotag Photo Validation Requirements

- The submitted `url` must reference an original photograph captured using an approved Geotag Camera application.
- The photograph must contain valid geolocation metadata, including Latitude, Longitude, GPS Accuracy, and Capture Timestamp, where available.
- Screenshots, edited images, or images that do not preserve the original geolocation metadata are not acceptable.
- The Litigation Operation team must enforce restrictions against submitting screenshots of Geotag Camera photographs as original photo evidence.

### Primary Purpose

This API supports the Litigation Operation's field visit verification process by combining client location, form submission location, and photo geolocation data to improve location accuracy, transparency, and operational accountability.
             """)

async def extract_and_verify_location(
    request: LocationExtractRequest,
    db: AsyncSession = Depends(get_db)    
):
    """
    Extracts photo metadata and verifies the plausibility of the field agent's movement.
    """
    service = PhotoLocationExtractionService(db=db)

    return await service.process_location_extraction(request)


@router.get("/submit_summary/{date}",
            response_model=list[VisitLogSummary],
            dependencies=[Depends(verify_api_key)],
            summary="WEB: Get submission summary by date",
            description="""
                # SUMMARY OF SUBMISSION API

This API provides a summarized overview of field visit and collection form submissions made by field employees within a specified date.

It aggregates submission records by employee and provides key operational statistics, including total submissions, uploaded photos, collection activity counts, and submission time ranges.

### Summary Information

- **Total Submissions:** Total number of forms submitted by each employee.
- **Total Photos:** Total number of photos submitted along with the forms.
- **Field Visit Count (FVT):** Number of field visits where no payment was collected.
- **Client Paid Count (CPD):** Number of field visits where payment was successfully collected from the client.
- **Cash Collect Count (CSC):** Number of payments received through money transfers.
- **First Submission:** Timestamp of the employee's first submission within the specified date.
- **Last Submission:** Timestamp of the employee's most recent submission within the specified date.

### Primary Purpose

This API enables team leaders and Litigation Operations to monitor daily field submission activities, evaluate employee productivity, and review collection performance through consolidated submission statistics.
            """)
async def get_summary_of_all_employee(Date: date,
                                      db: AsyncSession = Depends(get_db)):

    service = FieldVisitService(db)
    return await service.get_visit_log_summary(date=Date) 

@router.get(
    "/submission_location",
    response_model=list[SubmissionLocationResponse],
    dependencies=[Depends(verify_api_key)],
    summary="WEB: Get Submit Location",
    description="""
        ### GET SUBMISSION LOCATIONS API

This API retrieves GPS location information captured when field employees submit their field visit forms.

It provides submission coordinates, employee details, client case references, collection types, GPS accuracy, and submission timestamps for geographical visualization and field visit verification.
"""
)
async def get_submission_location(
    submitBy: int = Query(..., description="Field agent user ID"),
    visit_date: date = Query(..., alias="date", description="Date in YYYY-MM-DD"),
    db: AsyncSession = Depends(get_db),
):
    """
    Get form submission coordinates and metadata for a field agent on a given date.
    """
    service = FieldVisitService(db)
    return await service.get_submission_locations(
        submit_by=submitBy,
        target_date=visit_date,
    )

@router.get(
    "/geotagphoto_location",
    response_model=list[GeotagPhotoLocationResponse],
    dependencies=[Depends(verify_api_key)],
    summary="WEB: Get geotag photo location",
    description="""
        ### GET GEOTAG PHOTO LOCATION API

This API retrieves geolocation information extracted from Geotag Camera photos submitted with field visit forms.

It provides photo coordinates, GPS accuracy, capture timestamp, and photo URL for identifying the actual locations where client-related photos were captured.

**Primary Usage:**
- Display photo locations as pins on the Web Map.
- Show the associated photograph in the map popup when users click a photo location pin.
- Support field visit location verification and geospatial analysis.

### Photo Status Codes

| Code | Description | Explanation |
|---|---|---|
| HOM | CLIENT_HOME | Photo captured at the client's home. |
| WRK | CLIENT_WORKPLACE | Photo captured at the client's workplace. |
| RHM | CLIENT_RELATION_HOME | Photo captured at a relative's home. |
| RCT | RECEIPT | Payment receipt or transaction evidence photo. |
| OTH | OTHERS | Other supporting photographs. |
    """
)
async def get_geotagphoto_location(
    submitBy: int = Query(..., description="Field agent user ID"),
    visit_date: date = Query(..., alias="date", description="Date in YYYY-MM-DD"),
    db: AsyncSession = Depends(get_db),
):
    """
    Get geotagged photo coordinates and metadata for a field agent on a given date.
    """
    service = FieldVisitService(db)
    return await service.get_geotag_photo_locations(
        submit_by=submitBy,
        target_date=visit_date,
    )


@router.get(
    "/triangle_analysis/{id}",
    response_model= list[visitLog],
    dependencies= [Depends(verify_api_key)],
    summary="WEB: To visualize submit, photo and home locations",
    description="""
        This API retrieves field visit submission details along with three related GPS locations for geographical analysis and map visualization.

### Location Information

1. **Submit Location** – GPS coordinates and timestamp recorded when the field visit form was submitted.
2. **Geotag Photo Location** – GPS coordinates and capture timestamp extracted from the submitted photo's EXIF metadata.
3. **Client Home Location** – The client's registered home coordinates stored in the database.

The API provides all three locations to generate a triangular visualization using straight connecting lines on the Web Module map. This visualization helps supervisors analyze geographical relationships, verify field visit activities, and identify potentially suspicious submissions.

### Submission Status Codes

Indicates the submission timing based on the comparison between `submitTimestamp` and `photoTimestamp`.

| Code | Status | Description |
|---|---|---|
| ONT | ON_TIME | Submission made within the expected time. |
| LAT | LATE | Submission made later than the expected time. |
| NCK | NOT_CHECKED | Submission timing has not been checked. |

### Collection Status Codes

Indicates the geographical verification result and collection activity status.

| Code | Status | Description |
|---|---|---|
| ACT | ACTUAL_LOCATION | Submission is at the actual client location. |
| WVL | WARD_VILLAGE_LOCATION | Location is within the assigned ward or village area. |
| LTS | LATE_SUBMIT | Late submission detected. |
| RMS | REMOTE_SUBMIT | Submission made remotely from the expected location. |
| PSM | PHOTO_SUBMIT_MATCH | Photo location matches the submission location. |
| CCL | CASH_COLLECTED | Cash collection recorded. |
| UNV | UNVERIFIED | Location has not been verified. |
| SPM | SUSPICIOUS_MOVEMENT | Suspicious movement detected. |
| OAA | OUTSIDE_ASSIGNED_AREA | Submission is outside the assigned area. |
| IPL | INVALID_PHOTO_LOCATION | Photo location is invalid. |

### Primary Purpose

Support field visit verification, geographical analysis, and suspicious submission identification through three-point location comparison and map-based visualization.
"""
)
async def get_triangle_data(
                            id: int,
                            db: AsyncSession = Depends(get_db),
                            ):

    service = FieldVisitService(db)
    return await service.get_triangle_analysis_data(
        id= id
    )

