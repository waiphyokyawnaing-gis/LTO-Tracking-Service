from datetime import date

from fastapi import APIRouter, Body, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import verify_api_key
from app.database import get_db
from app.schemas.assign_contract import (
    LtoAssignContractCreate,
    LtoAssignContractDeleteRequest,
    LtoAssignContractDeleteResponse,
    LtoAssignContractResponse,
)
from app.core.constants import HomeLocationStatus
from app.services.assign_contract.assign_contract_service import AssignContractService

router = APIRouter(
    prefix="/active-assign-contracts",
    tags=["8. ActiveAssign Contracts"],
    dependencies=[Depends(verify_api_key)],
)


@router.post(
    "",
    response_model=list[LtoAssignContractResponse],
    status_code=status.HTTP_201_CREATED,
)
async def create_assign_contracts(
    items: list[LtoAssignContractCreate] = Body(..., min_length=1),
    db: AsyncSession = Depends(get_db),
):
    """
    Create multiple LtoAssignContract records from a JSON list.
    """
    service = AssignContractService(db)
    return await service.create_bulk(items)


@router.get(
    "",
    response_model=list[LtoAssignContractResponse],
)
async def get_assign_contracts(
    assignedTo: int | None = Query(default=None),
    contractId: int | None = Query(default=None),
    caseId: int | None = Query(default=None),
    assignedDate: date | None = Query(default=None, description="Filter by YYYY-MM-DD"),
    homeLocationStatus: HomeLocationStatus | None = Query(default=None),
    verified: bool | None = Query(default=None),
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=1000),
    db: AsyncSession = Depends(get_db),
):
    """
    Retrieve assigned contracts with optional filters.
    """
    service = AssignContractService(db)
    return await service.get_list(
        assignedTo=assignedTo,
        contractId=contractId,
        caseId=caseId,
        assignedDate=assignedDate,
        homeLocationStatus=homeLocationStatus,
        verified=verified,
        skip=skip,
        limit=limit,
    )


@router.delete(
    "",
    response_model=LtoAssignContractDeleteResponse,
)
async def delete_assign_contracts_by_case_ids(
    payload: LtoAssignContractDeleteRequest,
    db: AsyncSession = Depends(get_db),
):
    """
    Delete all LtoAssignContract records matching the provided list of caseIds.
    """
    service = AssignContractService(db)
    deleted_count = await service.delete_by_case_ids(payload.caseIds)

    if deleted_count == 0:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No records found for the provided caseIds",
        )

    return LtoAssignContractDeleteResponse(
        status="deleted",
        deletedCount=deleted_count,
        requestedCaseIds=payload.caseIds,
    )