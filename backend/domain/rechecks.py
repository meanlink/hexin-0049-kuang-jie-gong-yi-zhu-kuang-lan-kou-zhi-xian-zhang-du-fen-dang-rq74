from core.errors import DomainError
from domain import features, inspection_store, link_model, rims
from domain.contracts import ReadingIn


def remeasure(conn, item, body: ReadingIn, actor):
    if item["state"] != "graded":
        raise DomainError(409, "Retake the knot measurement after grading")
    if body.knot != item["target_knot"]:
        raise DomainError(409, "The recheck must use the original marked knot")
    model = conn.execute("SELECT * FROM inspected_models WHERE inspection_id=%s", (item["id"],)).fetchone()
    rim = rims.rim(conn, item["rim_code"])
    grade, _ = link_model.infer(features.at_knot(rim, body.model_dump()), model["weights"],
                               [model["cut_low"], model["cut_high"]])
    original = next(row for row in inspection_store.reads(conn, item["id"]) if row["knot"] == body.knot)
    conn.execute(
        "INSERT INTO knot_rechecks(inspection_id,knot,tension_cn,lift_mm,grade,checked_by) VALUES (%s,%s,%s,%s,%s,%s)",
        (item["id"],body.knot,body.tension_cn,body.lift_mm,grade,actor),
    )
    reason = None
    if abs(original["grade"] - grade) > 1:
        state, reason = "unsupported", "two_grade_reversal_requires_new_inspection"
    else:
        state = "eligible" if min(original["grade"], grade) >= 2 else "closed"
    conn.execute("UPDATE rim_inspections SET state=%s,hold_reason=%s WHERE id=%s", (state,reason,item["id"]))
    return inspection_store.detail(conn, item["id"])
