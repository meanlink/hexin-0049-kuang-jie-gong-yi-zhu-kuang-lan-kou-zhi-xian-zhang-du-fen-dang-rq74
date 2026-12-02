from core.errors import DomainError


def row(conn, item, *, lock=False):
    query = "SELECT * FROM rim_inspections WHERE id=%s"
    if lock:
        query += " FOR UPDATE"
    found = conn.execute(query, (item,)).fetchone()
    if found is None:
        raise DomainError(404, "Rim inspection not found")
    return found


def reads(conn, item):
    return conn.execute("SELECT knot,tension_cn,lift_mm,grade,grade_probabilities FROM knot_reads "
                        "WHERE inspection_id=%s ORDER BY knot",(item,)).fetchall()


def detail(conn, item):
    result = row(conn,item)
    result["observations"] = reads(conn,item)
    result["recheck"] = conn.execute("SELECT * FROM knot_rechecks WHERE inspection_id=%s",(item,)).fetchone()
    result["voucher"] = conn.execute("SELECT * FROM thread_vouchers WHERE inspection_id=%s",(item,)).fetchone()
    result["fit"] = conn.execute(
        "SELECT cut_low,cut_high,loss,calibration_digest FROM inspected_models WHERE inspection_id=%s",(item,),
    ).fetchone()
    result["thread_order"] = conn.execute(
        "SELECT id,code,state,allowance_cm,used_cm FROM thread_orders WHERE inspection_id=%s",(item,),
    ).fetchone()
    return result
