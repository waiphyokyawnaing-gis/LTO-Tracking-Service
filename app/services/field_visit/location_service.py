from datetime import datetime
from zoneinfo import ZoneInfo
import time

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.exc import SQLAlchemyError

from app.schemas.field_visit import (
    LocationExtractRequest,
    LocationExtractResponse
)

from app.models.assign_contract import LtoAssignContract
from app.models.field_visit import FieldVisit
from app.models.tracking import TrackingHistory

from app.repositories.route_plan_repo.plan_stop_repository import PlanStopRepository

from app.utils.geo import distance_meters
from app.utils.datetime import calculate_elapsed_seconds

from app.config import settings

from app.core.constants import (
    CollectionType,
    MovementStatus,
    VisitVerificationStatus,
    SubmissionStatus,
    CollectionStatus,
    TrackingPointType
)

from .photo_service import extract_exif_data
from .distance_service import calculate_max_reasonable_distance

from .status_service import (
    determine_home_status,
    determine_movement_status,
    analyze_client_location,
    analyze_remote_collection
)

from app.services.tracking_service.tracking_status import update_tracking_metrics
from app.services.tracking_service.tracking_route import RouteRepository


MYANMAR_TZ = ZoneInfo("Asia/Yangon")


def to_myanmar_naive(dt: datetime) -> datetime:
    """Normalize datetime to Myanmar local time without timezone."""

    if isinstance(dt, str):
        dt = datetime.fromisoformat(dt)

    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=MYANMAR_TZ)

    return dt.astimezone(MYANMAR_TZ).replace(tzinfo=None)


# async def process_location_extraction(
#     request: LocationExtractRequest,
#     db: AsyncSession
# ) -> LocationExtractResponse:

#     service = RouteRepository(db)

#     try:

#         # ==================================================
#         # 1. INITIALIZATION
#         # ==================================================

#         now = datetime.now(MYANMAR_TZ).replace(tzinfo=None)

#         contract = None

#         home_status = None
#         home_photo_m = None
#         home_submit_m = None

#         photo_submit_m = None
#         elapsed_seconds = None
#         max_allowed_dist = 0

#         movement_status = MovementStatus.MOVEMENT_NOT_CHECKED

#         # ==================================================
#         # 2. EXTRACT PHOTO EXIF DATA
#         # ==================================================

#         start_time = time.perf_counter()

#         extract_data = await extract_exif_data(
#             request.url
#         )

#         print(
#             f"EXIF extraction: "
#             f"{time.perf_counter() - start_time:.2f} seconds"
#         )

#         print({
#             "latitude": extract_data["latitude"],
#             "longitude": extract_data["longitude"],
#             "accuracy": extract_data["accuracy"],
#             "timestamp": extract_data["timestamp"]
#         })

#         photo_location_available = (
#             extract_data["latitude"] is not None
#             and extract_data["longitude"] is not None
#         )

#         photo_accuracy_acceptable = (
#             extract_data["accuracy"] is None
#             or extract_data["accuracy"] <= settings.PHOTO_MAX_ACCURACY_M
#         )

#         photo_valid = (
#             photo_location_available
#             and photo_accuracy_acceptable
#         )

#         # Normalize timestamps

#         photo_timestamp = (
#             to_myanmar_naive(extract_data["timestamp"])
#             if extract_data["timestamp"] is not None
#             else None
#         )

#         submit_timestamp = to_myanmar_naive(
#             request.submitTimestamp
#         )

#         # ==================================================
#         # 3. PHOTO TO SUBMISSION DISTANCE
#         # ==================================================

#         if photo_location_available:

#             photo_submit_m = distance_meters(
#                 extract_data["latitude"],
#                 extract_data["longitude"],
#                 request.submitLatitude,
#                 request.submitLongitude
#             )

#         # Movement verification requires both timestamps.

#         elapsed_seconds = None
#         max_allowed_dist = 0

#         if photo_timestamp and submit_timestamp:
#             elapsed_seconds = (
#                 submit_timestamp - photo_timestamp
#             ).total_seconds()

#             if elapsed_seconds is not None and elapsed_seconds >= 0:

#                 max_allowed_dist = calculate_max_reasonable_distance(
#                     elapsed_seconds
#                 )

#                 movement_status = determine_movement_status(
#                     photo_submit_m,
#                     elapsed_seconds,
#                     max_allowed_dist
#                 )

#         # Otherwise movement_status remains NOT_CHECKED.

#         # ==================================================
#         # 4. BUSINESS ACTIVITY VERIFICATION
#         # ==================================================

#         if request.collectionType in {
#             CollectionType.FIELD_VISIT,
#             CollectionType.CLIENT_PAID
#         }:

#             result = await db.execute(
#                 select(LtoAssignContract).where(
#                     LtoAssignContract.assignedTo == request.submitBy,
#                     LtoAssignContract.caseId == request.caseId
#                 )
#             )

#             contract = result.scalar_one_or_none()

#             if contract is None:

#                 raise HTTPException(
#                     status_code=404,
#                     detail="Contract not found for LTO"
#                 )

#             home_status = determine_home_status(
#                 contract.homeLatitude,
#                 contract.homeLongitude,
#                 contract.homeLocationStatus
#             )

#             if (
#                 contract.homeLatitude is not None
#                 and contract.homeLongitude is not None
#             ):

#                 if photo_location_available:

#                     home_photo_m = distance_meters(
#                         contract.homeLatitude,
#                         contract.homeLongitude,
#                         extract_data["latitude"],
#                         extract_data["longitude"]
#                     )

#                 home_submit_m = distance_meters(
#                     contract.homeLatitude,
#                     contract.homeLongitude,
#                     request.submitLatitude,
#                     request.submitLongitude
#                 )

#             if not photo_valid:

#                 visit_status = VisitVerificationStatus.VISIT_NOT_VERIFIED
#                 submission_status = SubmissionStatus.NOT_CHECKED
#                 collection_status = CollectionStatus.INVALID_PHOTO_LOCATION

#             elif movement_status == MovementStatus.MOVEMENT_SUSPICIOUS:

#                 visit_status = VisitVerificationStatus.VISIT_NOT_VERIFIED
#                 submission_status = SubmissionStatus.NOT_CHECKED
#                 collection_status = CollectionStatus.SUSPICIOUS_MOVEMENT

#             else:

#                 (
#                     visit_status,
#                     submission_status,
#                     collection_status
#                 ) = analyze_client_location(
#                     home_status,
#                     home_photo_m,
#                     movement_status,
#                     elapsed_seconds
#                 )

#         else:  # CASH_COLLECT

#             if not photo_valid:

#                 visit_status = VisitVerificationStatus.NOT_REQUIRED
#                 submission_status = SubmissionStatus.NOT_CHECKED
#                 collection_status = CollectionStatus.INVALID_PHOTO_LOCATION

#             else:

#                 (
#                     visit_status,
#                     submission_status,
#                     collection_status
#                 ) = analyze_remote_collection(
#                     movement_status
#                 )

#         # ==================================================
#         # 5. FIND RELATED PLAN STOP
#         # ==================================================

#         # IMPORTANT:
#         # Use submission date, not server's current date.
#         # This supports delayed/offline submissions.

#         plan_date = submit_timestamp.date()

#         today_plan = await PlanStopRepository.today_plan(
#             self=db,
#             planBy=request.submitBy,
#             caseId=request.caseId,
#             planDate=plan_date
#         )

#         plan_stop_id = (
#             today_plan.planStopId
#             if today_plan is not None
#             else None
#         )

#         # ==================================================
#         # 6. CREATE FIELD VISIT
#         # ==================================================

#         collection_record = FieldVisit(

#             journalId=request.journalId,
#             planStopId=plan_stop_id,

#             submitBy=request.submitBy,
#             caseId=request.caseId,

#             collectionType=request.collectionType.value,
#             photoStatus=request.photoStatus.value,

#             homeLatitude=(
#                 contract.homeLatitude if contract else None
#             ),

#             homeLongitude=(
#                 contract.homeLongitude if contract else None
#             ),

#             homeLocationStatus=(
#                 home_status.value if home_status else None
#             ),

#             photoLatitude=extract_data["latitude"],
#             photoLongitude=extract_data["longitude"],
#             photoAccuracy=extract_data["accuracy"],
#             photoTimestamp=extract_data["timestamp"],

#             submitLatitude=request.submitLatitude,
#             submitLongitude=request.submitLongitude,
#             submitTimestamp=submit_timestamp,

#             homePhotoDistance_m=home_photo_m,
#             homeSubmitDistance_m=home_submit_m,
#             photoSubmitDistance_m=photo_submit_m,
#             photoSubmitDelay_sec=elapsed_seconds,

#             visitVerificationStatus=visit_status.value,
#             movementStatus=movement_status.value,

#             submissionStatus=submission_status.value,
#             collectionStatus=collection_status.value,

#             createdAt=now,
#             updatedAt=now
#         )

#         db.add(collection_record)

#         # Generate FieldVisit ID

#         await db.flush()

#         # ==================================================
#         # 7. CREATE TRACKING HISTORY EVENTS
#         # ==================================================

#         tracking_records = []

#         # PHOTO / GEOTAG EVENT

#         if (
#             collection_record.photoLatitude is not None
#             and collection_record.photoLongitude is not None
#             and collection_record.photoTimestamp is not None
#         ):

#             tracking_records.append(
#                 TrackingHistory(

#                     personTracked=collection_record.submitBy,

#                     trackingLatitude=collection_record.photoLatitude,
#                     trackingLongitude=collection_record.photoLongitude,

#                     trackingAccuracy=collection_record.photoAccuracy,

#                     trackingSpeed=None,
#                     trackingHeading=None,
#                     batteryPercentage=None,

#                     trackingPointType=TrackingPointType.GEOTAG.value,

#                     dtTracked=collection_record.photoTimestamp,
#                     dtUpdated=now
#                 )
#             )

#         # SUBMISSION EVENT

#         tracking_records.append(
#             TrackingHistory(

#                 personTracked=collection_record.submitBy,

#                 trackingLatitude=collection_record.submitLatitude,
#                 trackingLongitude=collection_record.submitLongitude,

#                 trackingAccuracy=None,

#                 trackingSpeed=None,
#                 trackingHeading=None,
#                 batteryPercentage=None,

#                 trackingPointType=TrackingPointType.SUBMISSION.value,

#                 dtTracked=collection_record.submitTimestamp,
#                 dtUpdated=now
#             )
#         )

#         # ==================================================
#         # 8. INSERT TRACKING RECORDS
#         # ==================================================

#         db.add_all(tracking_records)

#         await db.flush()

#         # ==================================================
#         # 9. SORT TRACKING EVENTS
#         # ==================================================

#         tracking_records.sort(
#             key=lambda x: (
#                 x.dtTracked,
#                 x.trackingId
#             )
#         )

#         # ==================================================
#         # 10. RECALCULATE TRACKING METRICS
#         # ==================================================

#         recalculation_results = []

#         for tracking_record in tracking_records:

#             result = await update_tracking_metrics(
#                 db=db,
#                 tracking_record=tracking_record
#             )

#             recalculation_results.append(result)

#         # ==================================================
#         # 11. COMMIT TRANSACTION
#         # ==================================================

#         await db.commit()

#         # ==================================================
#         # 12. RESPONSE
#         # ==================================================

#         return LocationExtractResponse(

#             journalId=request.journalId,
#             planStopId=plan_stop_id,

#             submitBy=request.submitBy,
#             caseId=request.caseId,

#             collectionType=request.collectionType,
#             photoStatus=request.photoStatus,

#             homeLocationStatus=(
#                 home_status.value if home_status else None
#             ),

#             photoLatitude=extract_data["latitude"],
#             photoLongitude=extract_data["longitude"],
#             photoAccuracy=extract_data["accuracy"],
#             photoTimestamp=extract_data["timestamp"],

#             submitLatitude=request.submitLatitude,
#             submitLongitude=request.submitLongitude,
#             submitTimestamp=submit_timestamp,

#             homePhotoDistance_m=home_photo_m,
#             homeSubmitDistance_m=home_submit_m,
#             photoSubmitDistance_m=photo_submit_m,
#             photoSubmitDelay_sec=elapsed_seconds,

#             visitVerificationStatus=visit_status,
#             movementStatus=movement_status,
#             submissionStatus=submission_status,
#             collectionStatus=collection_status,

#             createdAt=now,
#             updatedAt=now
#         )

#     route_segments = service.generate_all_daily_routes(
#         self,
#         planDate = 
#     )

#     except HTTPException:

#         await db.rollback()
#         raise

#     except SQLAlchemyError as e:

#         await db.rollback()

#         raise HTTPException(
#             status_code=500,
#             detail=f"Database error: {str(e)}"
#         )

#     except Exception as e:

#         await db.rollback()

#         raise HTTPException(
#             status_code=500,
#             detail=f"Unexpected error: {type(e).__name__}: {str(e)}"
#         )

import traceback
from app.services.tracking_service.tracking_route import RouteService


async def process_location_extraction(
    request: LocationExtractRequest,
    db: AsyncSession
) -> LocationExtractResponse:

    service = RouteRepository(db)
    route_service = RouteService(db)

    try:
        # ==================================================
        # 1. INITIALIZATION
        # ==================================================
        now = datetime.now(MYANMAR_TZ).replace(tzinfo=None)

        contract = None
        home_status = None
        home_photo_m = None
        home_submit_m = None

        photo_submit_m = None
        elapsed_seconds = None
        max_allowed_dist = 0

        movement_status = MovementStatus.MOVEMENT_NOT_CHECKED

        # ==================================================
        # 2. EXTRACT PHOTO EXIF DATA
        # ==================================================
        start_time = time.perf_counter()

        extract_data = await extract_exif_data(request.url)

        print(f"EXIF extraction: {time.perf_counter() - start_time:.2f} seconds")
        print({
            "latitude": extract_data["latitude"],
            "longitude": extract_data["longitude"],
            "accuracy": extract_data["accuracy"],
            "timestamp": extract_data["timestamp"]
        })

        photo_location_available = (
            extract_data["latitude"] is not None
            and extract_data["longitude"] is not None
        )

        photo_accuracy_acceptable = (
            extract_data["accuracy"] is None
            or extract_data["accuracy"] <= settings.PHOTO_MAX_ACCURACY_M
        )

        photo_valid = photo_location_available and photo_accuracy_acceptable

        # Normalize timestamps
        photo_timestamp = (
            to_myanmar_naive(extract_data["timestamp"])
            if extract_data["timestamp"] is not None
            else None
        )
        submit_timestamp = to_myanmar_naive(request.submitTimestamp)

        # ==================================================
        # 3. PHOTO TO SUBMISSION DISTANCE
        # ==================================================
        if photo_location_available:
            photo_submit_m = distance_meters(
                extract_data["latitude"],
                extract_data["longitude"],
                request.submitLatitude,
                request.submitLongitude
            )

        if photo_timestamp and submit_timestamp:
            elapsed_seconds = (submit_timestamp - photo_timestamp).total_seconds()

            if (
                photo_location_available
                and photo_submit_m is not None
                and elapsed_seconds >= 0
            ):
                max_allowed_dist = calculate_max_reasonable_distance(elapsed_seconds)
                movement_status = determine_movement_status(
                    photo_submit_m,
                    elapsed_seconds,
                    max_allowed_dist
                )

        # ==================================================
        # 4. BUSINESS ACTIVITY VERIFICATION
        # ==================================================
        if request.collectionType in {
            CollectionType.FIELD_VISIT,
            CollectionType.CLIENT_PAID
        }:
            result = await db.execute(
                select(LtoAssignContract).where(
                    LtoAssignContract.assignedTo == request.submitBy,
                    LtoAssignContract.caseId == request.caseId
                )
            )
            contract = result.scalar_one_or_none()

            if contract is None:
                raise HTTPException(
                    status_code=404,
                    detail="Contract not found for LTO"
                )

            home_status = determine_home_status(
                contract.homeLatitude,
                contract.homeLongitude,
                contract.homeLocationStatus
            )

            if (
                contract.homeLatitude is not None
                and contract.homeLongitude is not None
            ):
                if photo_location_available:
                    home_photo_m = distance_meters(
                        contract.homeLatitude,
                        contract.homeLongitude,
                        extract_data["latitude"],
                        extract_data["longitude"]
                    )

                home_submit_m = distance_meters(
                    contract.homeLatitude,
                    contract.homeLongitude,
                    request.submitLatitude,
                    request.submitLongitude
                )

            if not photo_valid:
                visit_status = VisitVerificationStatus.VISIT_NOT_VERIFIED
                submission_status = SubmissionStatus.NOT_CHECKED
                collection_status = CollectionStatus.INVALID_PHOTO_LOCATION
            elif movement_status == MovementStatus.MOVEMENT_SUSPICIOUS:
                visit_status = VisitVerificationStatus.VISIT_NOT_VERIFIED
                submission_status = SubmissionStatus.NOT_CHECKED
                collection_status = CollectionStatus.SUSPICIOUS_MOVEMENT
            else:
                (
                    visit_status,
                    submission_status,
                    collection_status
                ) = analyze_client_location(
                    home_status,
                    home_photo_m,
                    movement_status,
                    elapsed_seconds
                )

        else:  # CASH_COLLECT
            if not photo_valid:
                visit_status = VisitVerificationStatus.NOT_REQUIRED
                submission_status = SubmissionStatus.NOT_CHECKED
                collection_status = CollectionStatus.INVALID_PHOTO_LOCATION
            else:
                (
                    visit_status,
                    submission_status,
                    collection_status
                ) = analyze_remote_collection(movement_status)

        # ==================================================
        # 5. FIND RELATED PLAN STOP
        # ==================================================
        plan_date = submit_timestamp.date()

        today_plan = await PlanStopRepository.today_plan(
            self=db,
            planBy=request.submitBy,
            caseId=request.caseId,
            planDate=plan_date
        )

        plan_stop_id = today_plan.planStopId if today_plan is not None else None

        # ==================================================
        # 6. CREATE FIELD VISIT
        # ==================================================
        collection_record = FieldVisit(
            journalId=request.journalId,
            planStopId=plan_stop_id,
            submitBy=request.submitBy,
            caseId=request.caseId,
            collectionType=request.collectionType.value,
            photoStatus=request.photoStatus.value,
            homeLatitude=contract.homeLatitude if contract else None,
            homeLongitude=contract.homeLongitude if contract else None,
            homeLocationStatus=home_status.value if home_status else None,
            photoLatitude=extract_data["latitude"],
            photoLongitude=extract_data["longitude"],
            photoAccuracy=extract_data["accuracy"],
            photoTimestamp=photo_timestamp,
            submitLatitude=request.submitLatitude,
            submitLongitude=request.submitLongitude,
            submitAccuracy=request.submitAccuracy,
            submitTimestamp=submit_timestamp,
            homePhotoDistance_m=home_photo_m,
            homeSubmitDistance_m=home_submit_m,
            photoSubmitDistance_m=photo_submit_m,
            photoSubmitDelay_sec=elapsed_seconds,
            visitVerificationStatus=visit_status.value,
            movementStatus=movement_status.value,
            submissionStatus=submission_status.value,
            collectionStatus=collection_status.value,
            createdAt=now,
            updatedAt=now
        )

        db.add(collection_record)
        await db.flush()

        # ==================================================
        # 7. CREATE TRACKING HISTORY EVENTS
        # ==================================================
        tracking_records = []

        if (
            collection_record.photoLatitude is not None
            and collection_record.photoLongitude is not None
            and collection_record.photoTimestamp is not None
        ):
            tracking_records.append(
                TrackingHistory(
                    personTracked=collection_record.submitBy,
                    trackingLatitude=collection_record.photoLatitude,
                    trackingLongitude=collection_record.photoLongitude,
                    trackingAccuracy=collection_record.photoAccuracy,
                    trackingSpeed=None,
                    trackingHeading=None,
                    batteryPercentage=None,
                    trackingPointType=TrackingPointType.GEOTAG.value,
                    dtTracked=collection_record.photoTimestamp,
                    dtUpdated=now
                )
            )

        tracking_records.append(
            TrackingHistory(
                personTracked=collection_record.submitBy,
                trackingLatitude=collection_record.submitLatitude,
                trackingLongitude=collection_record.submitLongitude,
                trackingAccuracy=collection_record.submitAccuracy,
                trackingSpeed=None,
                trackingHeading=None,
                batteryPercentage=None,
                trackingPointType=TrackingPointType.SUBMISSION.value,
                dtTracked=collection_record.submitTimestamp,
                dtUpdated=now
            )
        )

        # ==================================================
        # 8. INSERT TRACKING RECORDS
        # ==================================================
        db.add_all(tracking_records)
        await db.flush()

        # ==================================================
        # 9. SORT TRACKING EVENTS
        # ==================================================
        tracking_records.sort(key=lambda x: (x.dtTracked, x.trackingId))

        # ==================================================
        # 10. RECALCULATE TRACKING METRICS
        # ==================================================
        recalculation_results = []

        for tracking_record in tracking_records:
            result = await update_tracking_metrics(
                db=db,
                tracking_record=tracking_record
            )
            recalculation_results.append(result)

        # ==================================================
        # 11. COMMIT TRANSACTION & GENERATE ROUTES
        # ==================================================
        await db.commit()

        # try:
        #     await route_service.generate_all_daily_routes(planDate=plan_date)
        # except Exception as route_err:
        #     print(f"Route generation error: {type(route_err).__name__}: {route_err!r}")

        # ==================================================
        # 12. RESPONSE
        # ==================================================
        return LocationExtractResponse(
            journalId=request.journalId,
            planStopId=plan_stop_id,
            submitBy=request.submitBy,
            caseId=request.caseId,
            collectionType=request.collectionType,
            photoStatus=request.photoStatus,
            homeLocationStatus=home_status.value if home_status else None,
            photoLatitude=extract_data["latitude"],
            photoLongitude=extract_data["longitude"],
            photoAccuracy=extract_data["accuracy"],
            photoTimestamp=photo_timestamp,
            submitLatitude=request.submitLatitude,
            submitLongitude=request.submitLongitude,
            submitTimestamp=submit_timestamp,
            homePhotoDistance_m=home_photo_m,
            homeSubmitDistance_m=home_submit_m,
            photoSubmitDistance_m=photo_submit_m,
            photoSubmitDelay_sec=elapsed_seconds,
            visitVerificationStatus=visit_status,
            movementStatus=movement_status,
            submissionStatus=submission_status,
            collectionStatus=collection_status,
            createdAt=now,
            updatedAt=now
        )

    except HTTPException:
        await db.rollback()
        raise

    except SQLAlchemyError as e:
        await db.rollback()
        raise HTTPException(
            status_code=500,
            detail=f"Database error: {str(e)}"
        )

    except Exception as e:
        await db.rollback()
        traceback.print_exc()
        raise HTTPException(
            status_code=500,
            detail=f"Unexpected error: {type(e).__name__}: {str(e)}"
        )