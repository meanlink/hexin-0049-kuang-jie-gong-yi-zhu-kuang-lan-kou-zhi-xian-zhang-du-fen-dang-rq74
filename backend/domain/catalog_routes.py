from fastapi import APIRouter, Depends

from core.access import allow
from core.db import transaction
from domain import rims

router = APIRouter(prefix="/rims",tags=["Workshop rims"])


@router.get("")
def list_rims(_=Depends(allow())):
    with transaction() as conn:
        return rims.catalogue(conn)


@router.get("/{code}")
def get_rim(code: str, _=Depends(allow())):
    with transaction() as conn:
        return rims.rim(conn,code)
