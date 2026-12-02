from core.errors import DomainError
from domain.grading import grade


def run(conn,kind,payload):
    if kind=="grade_woven_rim":
        return grade(conn,payload["inspection_id"])
    raise DomainError(400,"Unknown worker calculation")
