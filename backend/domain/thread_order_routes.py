"""HTTP surface for thread change orders (换线单).

Primary resource: ``/thread-orders`` (also mounted at ``/thread-change-orders``).
Inspection-scoped aliases under ``/inspections/{id}/thread-order`` let workshop
clients drive the same workflow from the inspection they already know.
"""

from typing import Any

from fastapi import APIRouter, Body, Depends, Response

from core.access import allow
from core.db import transaction
from core.errors import DomainError
from domain import thread_orders

router = APIRouter()
inspection_router = APIRouter(tags=["Thread change orders"])


# ---------------------------------------------------------------------------
# /thread-orders[...]
# ---------------------------------------------------------------------------

@router.get("")
def list_orders(inspection_id: int | None = None, _user=Depends(allow())):
    with transaction() as conn:
        return thread_orders.list_orders(conn, inspection_id)


@router.post("", status_code=201)
def create_order(payload: Any = Body(default=None), user=Depends(allow())):
    with transaction() as conn:
        return thread_orders.create_order(conn, payload if isinstance(payload, dict) else {}, user["id"])


@router.get("/{order_id}")
def get_order(order_id: int, _user=Depends(allow())):
    with transaction() as conn:
        return thread_orders.detail(conn, order_id)


@router.post("/{order_id}/baseline")
def supplement_baseline(order_id: int, payload: Any = Body(default=None), user=Depends(allow())):
    with transaction() as conn:
        return thread_orders.add_baseline_readings(conn, order_id, payload, user["id"])


@router.post("/{order_id}/baseline-readings")
def supplement_baseline_alias(order_id: int, payload: Any = Body(default=None), user=Depends(allow())):
    return supplement_baseline(order_id, payload, user)


@router.post("/{order_id}/claim")
def claim_order(order_id: int, payload: Any = Body(default=None), user=Depends(allow())):
    with transaction() as conn:
        return thread_orders.claim_order(
            conn, order_id, payload if isinstance(payload, dict) else {}, user["id"]
        )


def _submit(order_id: int, payload: Any, user: dict, response: Response):
    with transaction() as conn:
        body = payload if isinstance(payload, dict) else {}
        detail, replayed = thread_orders.submit_attempt(conn, order_id, body, user["id"])
    detail["replayed"] = replayed
    response.status_code = 200 if replayed else 201
    return detail


@router.post("/{order_id}/attempts", status_code=201)
def submit_attempt(order_id: int, response: Response, payload: Any = Body(default=None),
                   user=Depends(allow())):
    return _submit(order_id, payload, user, response)


@router.post("/{order_id}/repairs", status_code=201)
def submit_repair_alias(order_id: int, response: Response, payload: Any = Body(default=None),
                        user=Depends(allow())):
    return _submit(order_id, payload, user, response)


def _regrade(order_id: int, attempt_no: int, user: dict):
    with transaction() as conn:
        return thread_orders.regrade_attempt(conn, order_id, attempt_no, user["id"])


@router.post("/{order_id}/attempts/{attempt_no}/regrade")
def regrade_attempt(order_id: int, attempt_no: int, _payload: Any = Body(default=None),
                    user=Depends(allow())):
    return _regrade(order_id, attempt_no, user)


@router.post("/{order_id}/attempts/{attempt_no}/judge")
def judge_attempt_alias(order_id: int, attempt_no: int, _payload: Any = Body(default=None),
                        user=Depends(allow())):
    return _regrade(order_id, attempt_no, user)


@router.post("/{order_id}/attempts/{attempt_no}/retry")
def retry_attempt_alias(order_id: int, attempt_no: int, _payload: Any = Body(default=None),
                        user=Depends(allow())):
    return _regrade(order_id, attempt_no, user)


# ---------------------------------------------------------------------------
# /inspections/{inspection_id}/thread-order[...] aliases
# ---------------------------------------------------------------------------

def _order_id_or_404(conn, inspection_id: int) -> int:
    row = thread_orders.order_for_inspection(conn, inspection_id)
    if row is None:
        raise DomainError(404, "No thread change order exists for this inspection")
    return row["id"]


@inspection_router.get("/inspections/{inspection_id}/thread-order")
def get_for_inspection(inspection_id: int, _user=Depends(allow())):
    with transaction() as conn:
        order_id = _order_id_or_404(conn, inspection_id)
        return thread_orders.detail(conn, order_id)


@inspection_router.post("/inspections/{inspection_id}/thread-order", status_code=201)
def create_for_inspection(inspection_id: int, payload: Any = Body(default=None),
                          user=Depends(allow())):
    body = payload if isinstance(payload, dict) else {}
    with transaction() as conn:
        return thread_orders.create_order(conn, body, user["id"], inspection_id_override=inspection_id)


@inspection_router.post("/inspections/{inspection_id}/thread-order/baseline")
def baseline_for_inspection(inspection_id: int, payload: Any = Body(default=None),
                            user=Depends(allow())):
    with transaction() as conn:
        order_id = _order_id_or_404(conn, inspection_id)
        return thread_orders.add_baseline_readings(conn, order_id, payload, user["id"])


@inspection_router.post("/inspections/{inspection_id}/thread-order/claim")
def claim_for_inspection(inspection_id: int, payload: Any = Body(default=None),
                         user=Depends(allow())):
    with transaction() as conn:
        order_id = _order_id_or_404(conn, inspection_id)
        return thread_orders.claim_order(
            conn, order_id, payload if isinstance(payload, dict) else {}, user["id"]
        )


@inspection_router.post("/inspections/{inspection_id}/thread-order/attempts", status_code=201)
def attempts_for_inspection(inspection_id: int, response: Response, payload: Any = Body(default=None),
                             user=Depends(allow())):
    with transaction() as conn:
        order_id = _order_id_or_404(conn, inspection_id)
    return _submit(order_id, payload, user, response)


@inspection_router.post("/inspections/{inspection_id}/thread-order/attempts/{attempt_no}/regrade")
def regrade_for_inspection(inspection_id: int, attempt_no: int, _payload: Any = Body(default=None),
                           user=Depends(allow())):
    with transaction() as conn:
        order_id = _order_id_or_404(conn, inspection_id)
    return _regrade(order_id, attempt_no, user)
