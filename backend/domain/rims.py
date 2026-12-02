from core.errors import DomainError


def rim(conn, code):
    row = conn.execute("SELECT * FROM basket_rims WHERE code=%s",(code,)).fetchone()
    if row is None:
        raise DomainError(404,"Weaving rim not found")
    return row


def catalogue(conn):
    return conn.execute(
        "SELECT b.*,i.id AS active_inspection FROM basket_rims b LEFT JOIN rim_inspections i ON "
        "i.rim_code=b.code AND i.state IN ('collecting','queued','graded','eligible','issued') ORDER BY b.code",
    ).fetchall()


def examples(conn):
    return conn.execute("SELECT * FROM tension_examples ORDER BY code").fetchall()
