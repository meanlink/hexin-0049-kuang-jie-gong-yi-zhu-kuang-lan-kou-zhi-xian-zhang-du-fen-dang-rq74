from fastapi import APIRouter, Depends

from core.access import allow
from core.db import transaction
from domain import inspection_store, intake, rechecks, vouchers
from domain.contracts import ConsumeIn, InspectionIn, ReadingIn, VoucherIn

router = APIRouter(prefix="/inspections",tags=["Basket knot and fiber inspections"])


@router.post("",status_code=201)
def create(body: InspectionIn,user=Depends(allow("operator"))):
    with transaction() as conn:
        return intake.create(conn,body,user["id"])


@router.get("/{item}")
def detail(item: int,_=Depends(allow())):
    with transaction() as conn:
        return inspection_store.detail(conn,item)


@router.post("/{item}/observations",status_code=201)
def observe(item: int,body: ReadingIn,_=Depends(allow("operator"))):
    with transaction() as conn:
        return intake.record(conn,inspection_store.row(conn,item,lock=True),body)


@router.post("/{item}/grade",status_code=202)
def grade(item: int,_=Depends(allow("operator"))):
    with transaction() as conn:
        return intake.submit(conn,inspection_store.row(conn,item,lock=True))


@router.post("/{item}/recheck")
def recheck(item: int, body: ReadingIn,user=Depends(allow("operator"))):
    with transaction() as conn:
        return rechecks.remeasure(conn,inspection_store.row(conn,item,lock=True),body,user["id"])


@router.post("/{item}/voucher")
def voucher(item: int,body: VoucherIn,user=Depends(allow("admin"))):
    with transaction() as conn:
        return vouchers.release(conn,inspection_store.row(conn,item,lock=True),body.spool_ref,user["id"])


@router.post("/{item}/close")
def close(item: int,body: ConsumeIn,user=Depends(allow("operator"))):
    with transaction() as conn:
        return vouchers.consume(conn,inspection_store.row(conn,item,lock=True),body.knot,user["id"])
