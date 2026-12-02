from core.errors import DomainError
from domain import inspection_store, rims


def release(conn, item, spool, actor):
    if item["state"] != "eligible" or item["opened_by"] == actor:
        raise DomainError(409, "A confirmed rethread needs an independent issuing account")
    fiber = rims.rim(conn, item["rim_code"])["fiber"]
    if not spool.startswith(fiber.upper() + "-"):
        raise DomainError(409, "Voucher fiber does not match this basket rim")
    recheck = conn.execute("SELECT grade FROM knot_rechecks WHERE inspection_id=%s", (item["id"],)).fetchone()
    conn.execute(
        "INSERT INTO thread_vouchers(inspection_id,spool_ref,lengths_cm,issued_by) VALUES (%s,%s,%s,%s)",
        (item["id"],spool,25+10*recheck["grade"],actor),
    )
    conn.execute("UPDATE rim_inspections SET state='issued' WHERE id=%s", (item["id"],))
    return inspection_store.detail(conn, item["id"])


def consume(conn, item, knot, actor):
    if item["state"] != "issued" or item["target_knot"] != knot:
        raise DomainError(409, "Close the issued replacement at its witnessed knot")
    conn.execute("UPDATE thread_vouchers SET used_at=now(),used_by=%s WHERE inspection_id=%s", (actor,item["id"]))
    conn.execute("UPDATE rim_inspections SET state='closed' WHERE id=%s", (item["id"],))
    return inspection_store.detail(conn, item["id"])
