from core.errors import DomainError
from core.jobs import enqueue
from domain import inspection_store, rims
from domain.contracts import InspectionIn, ReadingIn


def create(conn, body: InspectionIn, actor):
    rims.rim(conn,body.rim_code)
    return conn.execute(
        "INSERT INTO rim_inspections(code,rim_code,opened_by) VALUES (%s,%s,%s) RETURNING *",
        (body.code,body.rim_code,actor),
    ).fetchone()


def record(conn, item, body: ReadingIn):
    if item["state"] != "collecting":
        raise DomainError(409,"Capture observations before sealing the rim")
    rim = rims.rim(conn,item["rim_code"])
    if body.knot > rim["knot_count"]:
        raise DomainError(409,"Knot is outside the rim numbering")
    return conn.execute("INSERT INTO knot_reads(inspection_id,knot,tension_cn,lift_mm) VALUES (%s,%s,%s,%s) RETURNING *",
                        (item["id"],body.knot,body.tension_cn,body.lift_mm)).fetchone()


def submit(conn, item):
    if item["state"] != "collecting":
        raise DomainError(409,"Only an open rim inspection can be graded")
    rim = rims.rim(conn,item["rim_code"])
    codes = {read["knot"] for read in inspection_store.reads(conn,item["id"])}
    required = {1, rim["knot_count"]//2, rim["knot_count"]}
    if not required.issubset(codes):
        raise DomainError(409,"Sample the seam and both reference knots before grading")
    job = enqueue(conn,"grade_woven_rim",{"inspection_id":item["id"]})
    conn.execute("UPDATE rim_inspections SET state='queued',job_id=%s WHERE id=%s",(job["id"],item["id"]))
    return {"inspection_id":item["id"],"job_id":job["id"]}
