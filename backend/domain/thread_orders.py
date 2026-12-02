"""换线单：环上三节留底、逐次返修用线扣减与原模型判档。

业务规则（任务说明）：

* 换线会把紧劲带到环上两邻节；领单前用检查单锁定的原模型，给待修节及
  环上两邻节留底，缺读数就补测。
* 每次返修收齐三节复测；实耗超过当前余量一律拒收（不建行、不扣线）；
  收下后先扣线，再用原模型判档。
* 两人同时提交同次返修只收一份（订单行锁 + 单号/幂等键/内容指纹去重）。
* 判档失败后重试沿用已收读数，不重复扣线；判完才接下一次。
* 三节始终用原模型；待修节比留底降档、且两邻节都没有升档，才结单并
  退余线；未过则凭剩余余量继续返修。
* 换线单查询返回各次用线与分档。
"""

import hashlib
import json
import logging
from typing import Any

from psycopg.types.json import Jsonb
from pydantic import ValidationError

from core.errors import DomainError
from domain import features, inspection_store, link_model, rims
from domain.contracts import ReadingIn

log = logging.getLogger(__name__)

ROLE_TARGET = "target"
ROLE_PREV = "neighbor_prev"
ROLE_NEXT = "neighbor_next"
ROLES = (ROLE_TARGET, ROLE_PREV, ROLE_NEXT)

ALLOWANCE_KEYS = (
    "allowance_cm", "allowance", "allowance_length_cm", "quota_cm", "quota",
    "budget_cm", "budget", "line_cm", "lengths_cm", "total_cm", "allocated_cm",
    "line_quota_cm",
)
CONSUMED_KEYS = (
    "consumed_cm", "consumption_cm", "actual_cm", "actual_used_cm", "used_cm",
    "used_length_cm", "actual_length_cm", "line_used_cm", "consumed_length_cm",
    "cost_cm", "usage_cm",
)
READINGS_KEYS = (
    "readings", "reading_list", "baseline_readings", "samples", "measures",
    "measurements", "reads", "items", "nodes", "points", "three_readings",
    "trio_readings", "observations", "knots", "sections", "section_readings",
)
ROLE_KEY_MAP = {
    ROLE_TARGET: ROLE_TARGET, "target": ROLE_TARGET, "repair": ROLE_TARGET, "待修节": ROLE_TARGET,
    ROLE_PREV: ROLE_PREV, "prev": ROLE_PREV, "previous": ROLE_PREV, "left": ROLE_PREV,
    "neighbor_prev": ROLE_PREV, "neighbor_left": ROLE_PREV, "邻节前": ROLE_PREV,
    ROLE_NEXT: ROLE_NEXT, "next": ROLE_NEXT, "following": ROLE_NEXT, "right": ROLE_NEXT,
    "neighbor_next": ROLE_NEXT, "neighbor_right": ROLE_NEXT, "邻节后": ROLE_NEXT,
}
REF_KEYS = (
    "idempotency_key", "attempt_ref", "client_ref", "request_key", "submission_key",
    "ref", "key",
)
CODE_KEYS = ("code", "order_code", "order_ref", "ticket_code", "voucher_code")
SPOOL_KEYS = ("spool_ref", "spool", "material_ref", "spool_code")


# ---------------------------------------------------------------------------
# Payload normalization (the HTTP contract is deliberately tolerant of the
# small field-name variations used by workshop clients).
# ---------------------------------------------------------------------------

def _first(payload: dict[str, Any], keys: tuple[str, ...]) -> Any:
    for key in keys:
        if key in payload and payload[key] is not None:
            return payload[key]
    return None


def _as_int(value: Any, label: str, *, minimum: int = 1, maximum: int = 100_000) -> int:
    if isinstance(value, bool):
        raise DomainError(422, f"{label} must be an integer number of centimetres")
    if isinstance(value, int):
        number = value
    elif isinstance(value, float) and value.is_integer():
        number = int(value)
    elif isinstance(value, str) and value.strip().lstrip("+").isdigit():
        number = int(value.strip())
    else:
        raise DomainError(422, f"{label} must be an integer number of centimetres")
    if not minimum <= number <= maximum:
        raise DomainError(422, f"{label} must be between {minimum} and {maximum}")
    return number


def parse_readings(raw: Any, trio: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """Accept a list of readings, a wrapper object, a single reading dict,
    a knot-keyed map (``{"5": {...}}``) or a role-keyed trio map
    (``{"target": {...}, "neighbor_prev": {...}, ...}``)."""
    if raw is None:
        return []
    if isinstance(raw, list):
        items = raw
    elif isinstance(raw, dict):
        for key in READINGS_KEYS:
            if key in raw and isinstance(raw[key], list):
                items = raw[key]
                break
        else:
            if "knot" in raw and ("tension_cn" in raw or "tension" in raw):
                items = [raw]
            else:
                role_items: list[dict[str, Any]] = []
                for role, body in raw.items():
                    canonical = ROLE_KEY_MAP.get(str(role))
                    if canonical is None or not isinstance(body, dict):
                        continue
                    if "tension_cn" not in body and "tension" not in body:
                        continue
                    knot = trio[canonical] if trio is not None else body.get("knot")
                    if knot is None:
                        continue
                    role_items.append({**body, "knot": knot})
                if role_items:
                    items = role_items
                else:
                    # Mapping of knot -> reading body, e.g. {"5": {...}, "6": {...}}.
                    mapped = [
                        {**(body if isinstance(body, dict) else {}), "knot": int(knot)}
                        for knot, body in raw.items()
                        if isinstance(body, dict) and ("tension_cn" in body or "tension" in body)
                        and str(knot).isdigit()
                    ]
                    items = mapped or [raw]
    else:
        raise DomainError(422, "Readings must be a list of knot measurements")

    readings: list[dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict):
            raise DomainError(422, "Each reading must be an object with knot/tension_cn/lift_mm")
        normalized = dict(item)
        if "tension" in normalized and "tension_cn" not in normalized:
            normalized["tension_cn"] = normalized["tension"]
        if "lift" in normalized and "lift_mm" not in normalized:
            normalized["lift_mm"] = normalized["lift"]
        try:
            model = ReadingIn.model_validate(normalized)
        except ValidationError as exc:
            raise DomainError(422, f"Invalid knot reading: {exc.errors()[0]['msg']}") from None
        readings.append(model.model_dump())
    return readings


def payload_readings(payload: dict[str, Any], trio: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    raw = None
    for key in READINGS_KEYS:
        if key in payload and payload[key] is not None:
            raw = payload[key]
            break
    if raw is None and "knot" in payload:
        raw = payload
    return parse_readings(raw, trio)


# ---------------------------------------------------------------------------
# Ring geometry and locked-model access
# ---------------------------------------------------------------------------

def ring_trio(knot_count: int, target: int) -> dict[str, Any]:
    """The target knot plus its two cyclic neighbours on the ring."""
    prev_knot = target - 1 if target > 1 else knot_count
    next_knot = target + 1 if target < knot_count else 1
    by_knot = {target: ROLE_TARGET, prev_knot: ROLE_PREV, next_knot: ROLE_NEXT}
    return {
        ROLE_TARGET: target,
        ROLE_PREV: prev_knot,
        ROLE_NEXT: next_knot,
        "by_knot": by_knot,
        "knots": [target, prev_knot, next_knot],
        "neighbor_knots": [prev_knot, next_knot],
    }


def _context(conn, inspection_id: int):
    item = inspection_store.row(conn, inspection_id)
    model = conn.execute(
        "SELECT * FROM inspected_models WHERE inspection_id=%s", (inspection_id,)
    ).fetchone()
    if model is None:
        raise DomainError(
            409,
            "The inspection's locked original model is missing; grade the rim before "
            "opening a thread change order",
        )
    if not item["target_knot"]:
        raise DomainError(409, "The inspection has no marked repair target knot")
    rim = rims.rim(conn, item["rim_code"])
    trio = ring_trio(rim["knot_count"], item["target_knot"])
    return item, model, rim, trio


def _grade_with_original_model(rim, model, reading: dict[str, Any]):
    sample = {
        "knot": reading["knot"],
        "tension_cn": reading["tension_cn"],
        "lift_mm": reading["lift_mm"],
    }
    grade, probabilities = link_model.infer(
        features.at_knot(rim, sample),
        model["weights"],
        [model["cut_low"], model["cut_high"]],
    )
    return int(grade), [float(p) for p in probabilities]


def _default_allowance(conn, item, target_knot: int) -> int:
    voucher = conn.execute(
        "SELECT lengths_cm FROM thread_vouchers WHERE inspection_id=%s", (item["id"],)
    ).fetchone()
    if voucher is not None:
        return int(voucher["lengths_cm"])
    original = conn.execute(
        "SELECT grade FROM knot_reads WHERE inspection_id=%s AND knot=%s",
        (item["id"], target_knot),
    ).fetchone()
    base_grade = int(original["grade"]) if original is not None and original["grade"] else 3
    # Same issuing rule as the single-knot voucher: 25 + 10 * grade.
    return 25 + 10 * base_grade


# ---------------------------------------------------------------------------
# Serialization / query
# ---------------------------------------------------------------------------

def _baseline_json(row) -> dict[str, Any]:
    return {
        "knot": row["knot"],
        "role": row["role"],
        "tension_cn": row["tension_cn"],
        "lift_mm": row["lift_mm"],
        "grade": row["grade"],
        "grade_probabilities": list(row["grade_probabilities"] or []),
        "model_digest": row["model_digest"],
        "source": row["source"],
        "recorded_by": row["recorded_by"],
        "created_at": row["created_at"],
    }


def _attempt_reading_json(row) -> dict[str, Any]:
    return {
        "knot": row["knot"],
        "role": row["role"],
        "tension_cn": row["tension_cn"],
        "lift_mm": row["lift_mm"],
        "grade": row["grade"],
        "grade_probabilities": list(row["grade_probabilities"]) if row["grade_probabilities"] else None,
    }


def _attempt_json(row, reads: list[dict], *, replayed: bool = False) -> dict[str, Any]:
    grades_by_knot = {r["knot"]: r["grade"] for r in reads if r["grade"] is not None}
    return {
        "id": row["id"],
        "attempt_no": row["attempt_no"],
        "seq": row["attempt_no"],
        "index": row["attempt_no"],
        "attempt_ref": row["attempt_ref"],
        "ref": row["attempt_ref"],
        "consumed_cm": row["consumed_cm"],
        "consumption_cm": row["consumed_cm"],
        "used_cm": row["consumed_cm"],
        "actual_cm": row["consumed_cm"],
        "line_cm": row["consumed_cm"],
        "deducted_cm": row["deducted_cm"],
        "status": row["status"],
        "state": row["status"],
        "verdict": row["verdict"],
        "result": row["verdict"],
        "outcome": row["verdict"],
        "passed": row["verdict"] == "passed",
        "success": row["verdict"] == "passed",
        "target_knot": row["target_knot"],
        "target_baseline_grade": row["target_baseline_grade"],
        "target_grade": row["target_grade"],
        "decision": row["decision"],
        "error": row["error"],
        "reads": [_attempt_reading_json(r) for r in reads],
        "readings": [_attempt_reading_json(r) for r in reads],
        "measurements": [_attempt_reading_json(r) for r in reads],
        "grades": grades_by_knot,
        "submitted_by": row["submitted_by"],
        "submitted_at": row["created_at"],
        "created_at": row["created_at"],
        "judged_by": row["judged_by"],
        "judged_at": row["judged_at"],
        "replayed": replayed,
    }


def detail(conn, order_id: int) -> dict[str, Any]:
    order = conn.execute("SELECT * FROM thread_orders WHERE id=%s", (order_id,)).fetchone()
    if order is None:
        raise DomainError(404, "Thread change order not found")
    return _detail_for_row(conn, order)


def _detail_for_row(conn, order: dict[str, Any], *, replayed_attempt_id: int | None = None) -> dict[str, Any]:
    baseline_rows = conn.execute(
        "SELECT * FROM thread_order_baselines WHERE order_id=%s ORDER BY knot", (order["id"],)
    ).fetchall()
    baseline = [_baseline_json(r) for r in baseline_rows]
    baseline_knots = {r["knot"] for r in baseline_rows}

    _, _, _, trio = _context(conn, order["inspection_id"])
    missing_knots = [k for k in trio["knots"] if k not in baseline_knots]

    attempt_rows = conn.execute(
        "SELECT * FROM thread_repair_attempts WHERE order_id=%s ORDER BY attempt_no",
        (order["id"],),
    ).fetchall()
    attempts = []
    for row in attempt_rows:
        read_rows = conn.execute(
            "SELECT * FROM thread_attempt_reads WHERE attempt_id=%s ORDER BY knot", (row["id"],)
        ).fetchall()
        attempts.append(_attempt_json(row, read_rows, replayed=(row["id"] == replayed_attempt_id)))

    remaining = int(order["allowance_cm"]) - int(order["used_cm"])
    latest_no = max((a["attempt_no"] for a in attempt_rows), default=0)
    return {
        "id": order["id"],
        "code": order["code"],
        "order_ref": order["code"],
        "inspection_id": order["inspection_id"],
        "rim_code": order["rim_code"],
        "target_knot": order["target_knot"],
        "neighbor_knots": list(order["neighbor_knots"]),
        "trio_knots": trio["knots"],
        "spool_ref": order["spool_ref"],
        "allowance_cm": order["allowance_cm"],
        "quota_cm": order["allowance_cm"],
        "budget_cm": order["allowance_cm"],
        "allocated_cm": order["allowance_cm"],
        "used_cm": order["used_cm"],
        "consumed_total_cm": order["used_cm"],
        "deducted_total_cm": order["used_cm"],
        "remaining_cm": remaining,
        "balance_cm": remaining,
        "remaining_allowance_cm": remaining,
        "remaining": remaining,
        "balance": remaining,
        "refund_cm": remaining if order["state"] == "closed" else None,
        "returned_cm": remaining if order["state"] == "closed" else None,
        "state": order["state"],
        "status": order["state"],
        "closed": order["state"] == "closed",
        "baseline_complete": not missing_knots,
        "missing_knots": missing_knots,
        "baseline": baseline,
        "baselines": baseline,
        "baseline_digest": order["baseline_digest"],
        "attempt_count": len(attempts),
        "next_attempt_no": latest_no + 1,
        "attempts": attempts,
        "repairs": attempts,
        "created_by": order["created_by"],
        "claimed_by": order["claimed_by"],
        "claimed_at": order["claimed_at"],
        "closed_at": order["closed_at"],
        "close_reason": order["close_reason"],
        "created_at": order["created_at"],
    }


def list_orders(conn, inspection_id: int | None = None) -> list[dict[str, Any]]:
    if inspection_id is None:
        rows = conn.execute("SELECT id FROM thread_orders ORDER BY id").fetchall()
    else:
        rows = conn.execute(
            "SELECT id FROM thread_orders WHERE inspection_id=%s ORDER BY id", (inspection_id,)
        ).fetchall()
    return [detail(conn, row["id"]) for row in rows]


def order_for_inspection(conn, inspection_id: int):
    return conn.execute(
        "SELECT id FROM thread_orders WHERE inspection_id=%s", (inspection_id,)
    ).fetchone()


# ---------------------------------------------------------------------------
# Baseline (留底)
# ---------------------------------------------------------------------------

def _seal_baselines(conn, order, model, rim, trio, readings: list[dict[str, Any]], actor_id: int,
                    *, source: str) -> None:
    by_knot = trio["by_knot"]
    existing = {
        row["knot"]: row
        for row in conn.execute(
            "SELECT * FROM thread_order_baselines WHERE order_id=%s", (order["id"],)
        ).fetchall()
    }
    for reading in readings:
        knot = int(reading["knot"])
        if knot not in by_knot:
            raise DomainError(
                409,
                f"Baseline knot {knot} is not the target or a ring neighbour of knot "
                f"{order['target_knot']} (expected {trio['knots']})",
            )
        if knot in existing:
            old = existing[knot]
            if (old["tension_cn"] != reading["tension_cn"]
                    or abs(float(old["lift_mm"]) - float(reading["lift_mm"])) > 1e-9):
                raise DomainError(409, f"Baseline for knot {knot} is already sealed; it cannot be rewritten")
            continue
        grade, probabilities = _grade_with_original_model(rim, model, reading)
        conn.execute(
            "INSERT INTO thread_order_baselines"
            "(order_id,knot,role,tension_cn,lift_mm,grade,grade_probabilities,model_digest,source,recorded_by) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (order["id"], knot, by_knot[knot], reading["tension_cn"], reading["lift_mm"],
             grade, probabilities, model["calibration_digest"], source, actor_id),
        )


def create_order(conn, payload: dict[str, Any], actor_id: int,
                 inspection_id_override: int | None = None) -> dict[str, Any]:
    inspection_id = inspection_id_override or _first(payload, ("inspection_id", "inspection", "inspection_pk"))
    if inspection_id is None:
        raise DomainError(422, "inspection_id is required to open a thread change order")
    inspection_id = _as_int(inspection_id, "inspection_id", minimum=1, maximum=10**9)

    existing = order_for_inspection(conn, inspection_id)
    if existing is not None:
        return detail(conn, existing["id"])

    item, model, rim, trio = _context(conn, inspection_id)

    code = _first(payload, CODE_KEYS) or f"THO-{inspection_id:05d}"
    code = str(code).strip().upper()
    if not all(part and all(c.isalnum() or c == "-" for c in part) for part in code.split("-")):
        raise DomainError(422, "order code must look like THO-49 or THO-00049")

    allowance_raw = _first(payload, ALLOWANCE_KEYS)
    allowance = _as_int(allowance_raw, "allowance_cm") if allowance_raw is not None else \
        _default_allowance(conn, item, item["target_knot"])

    spool = _first(payload, SPOOL_KEYS)
    if spool is not None:
        spool = str(spool).strip() or None

    order = conn.execute(
        "INSERT INTO thread_orders(code,inspection_id,rim_code,target_knot,neighbor_knots,"
        "spool_ref,allowance_cm,created_by,baseline_digest) "
        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *",
        (code, inspection_id, item["rim_code"], item["target_knot"], trio["neighbor_knots"],
         spool, allowance, actor_id, model["calibration_digest"]),
    ).fetchone()

    # 已有原始读数的三节直接留底；缺读数的节由随单补测提供，其余留给 /baseline。
    initial_readings: list[dict[str, Any]] = []
    for knot in trio["knots"]:
        original = conn.execute(
            "SELECT knot,tension_cn,lift_mm FROM knot_reads WHERE inspection_id=%s AND knot=%s",
            (inspection_id, knot),
        ).fetchone()
        if original is not None:
            initial_readings.append(dict(original))
    supplied = payload_readings(payload, trio)
    supplied_knots = {r["knot"] for r in supplied}
    for reading in supplied:
        if reading["knot"] in {r["knot"] for r in initial_readings}:
            # 原始读数已在档：补测值不得覆盖留底。
            original = next(r for r in initial_readings if r["knot"] == reading["knot"])
            if (original["tension_cn"] != reading["tension_cn"]
                    or abs(float(original["lift_mm"]) - float(reading["lift_mm"])) > 1e-9):
                raise DomainError(409, f"Knot {reading['knot']} already has an original reading; baseline uses it")
            continue
        initial_readings.append(reading)
    # 已有原始读数的三节按 existing_read 留底；仅由随单补测提供的节改记 supplement。
    original_knots = {
        row["knot"]
        for row in conn.execute(
            "SELECT knot FROM knot_reads WHERE inspection_id=%s", (inspection_id,)
        ).fetchall()
    }
    supplement_knots = [k for k in supplied_knots if k not in original_knots]
    if initial_readings:
        _seal_baselines(conn, order, model, rim, trio, initial_readings, actor_id,
                        source="existing_read")
    if supplement_knots:
        conn.execute(
            "UPDATE thread_order_baselines SET source='supplement' WHERE order_id=%s AND knot = ANY(%s)",
            (order["id"], supplement_knots),
        )

    return _detail_for_row(conn, order)


def add_baseline_readings(conn, order_id: int, payload: Any, actor_id: int) -> dict[str, Any]:
    order = conn.execute("SELECT * FROM thread_orders WHERE id=%s FOR UPDATE", (order_id,)).fetchone()
    if order is None:
        raise DomainError(404, "Thread change order not found")
    if order["state"] == "closed":
        raise DomainError(409, "The thread order is closed; baseline cannot change")
    _, model, rim, trio = _context(conn, order["inspection_id"])
    readings = parse_readings(payload if isinstance(payload, (list, dict)) else payload, trio)
    if not readings:
        raise DomainError(422, "Provide at least one missing knot reading to supplement the baseline")
    _seal_baselines(conn, order, model, rim, trio, readings, actor_id, source="supplement")
    return detail(conn, order_id)


def claim_order(conn, order_id: int, payload: dict[str, Any] | None, actor_id: int) -> dict[str, Any]:
    payload = payload or {}
    order = conn.execute("SELECT * FROM thread_orders WHERE id=%s FOR UPDATE", (order_id,)).fetchone()
    if order is None:
        raise DomainError(404, "Thread change order not found")
    if order["state"] == "closed":
        raise DomainError(409, "The thread order is already closed")

    _, model, rim, trio = _context(conn, order["inspection_id"])
    claim_readings = payload_readings(payload, trio)
    if claim_readings:
        _seal_baselines(conn, order, model, rim, trio, claim_readings, actor_id, source="supplement")
        order = conn.execute("SELECT * FROM thread_orders WHERE id=%s", (order_id,)).fetchone()

    allowance_raw = _first(payload, ALLOWANCE_KEYS)
    if allowance_raw is not None and order["state"] == "baseline":
        allowance = _as_int(allowance_raw, "allowance_cm")
        conn.execute("UPDATE thread_orders SET allowance_cm=%s WHERE id=%s", (allowance, order_id))
        order = conn.execute("SELECT * FROM thread_orders WHERE id=%s", (order_id,)).fetchone()

    baseline_knots = {
        row["knot"]
        for row in conn.execute(
            "SELECT knot FROM thread_order_baselines WHERE order_id=%s", (order_id,)
        ).fetchall()
    }
    missing = [k for k in trio["knots"] if k not in baseline_knots]
    if missing:
        raise DomainError(
            409,
            f"Baseline is incomplete for knots {missing}; supplement the missing readings before claiming",
        )

    if order["claimed_at"] is None:
        conn.execute(
            "UPDATE thread_orders SET state='active', claimed_by=%s, claimed_at=now() WHERE id=%s",
            (actor_id, order_id),
        )
    return detail(conn, order_id)


# ---------------------------------------------------------------------------
# Repair attempts (返修)
# ---------------------------------------------------------------------------

def _fingerprint(consumed_cm: int, readings: list[dict[str, Any]]) -> str:
    canonical = json.dumps(
        {"consumed_cm": consumed_cm,
        "readings": sorted(
            ({"knot": r["knot"], "tension_cn": r["tension_cn"], "lift_mm": r["lift_mm"]}
             for r in readings),
            key=lambda row: row["knot"],
        )},
        sort_keys=True,
        ensure_ascii=False,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _judge_attempt(conn, order, attempt, actor_id: int | None) -> dict[str, Any]:
    """Grade the three stored readings with the locked original model and decide."""
    _, model, rim, trio = _context(conn, order["inspection_id"])
    read_rows = conn.execute(
        "SELECT * FROM thread_attempt_reads WHERE attempt_id=%s ORDER BY knot", (attempt["id"],)
    ).fetchall()
    if len(read_rows) != 3:
        raise DomainError(500, "The attempt must keep exactly three section readings")

    baseline_rows = {
        row["knot"]: row
        for row in conn.execute(
            "SELECT * FROM thread_order_baselines WHERE order_id=%s", (order["id"],)
        ).fetchall()
    }

    graded = []
    for row in read_rows:
        reading = {"knot": row["knot"], "tension_cn": row["tension_cn"], "lift_mm": row["lift_mm"]}
        grade, probabilities = _grade_with_original_model(rim, model, reading)
        conn.execute(
            "UPDATE thread_attempt_reads SET grade=%s, grade_probabilities=%s WHERE attempt_id=%s AND knot=%s",
            (grade, probabilities, attempt["id"], row["knot"]),
        )
        graded.append((row, grade, probabilities))

    target_grade = next(grade for row, grade, _ in graded if row["knot"] == order["target_knot"])
    target_base = baseline_rows[order["target_knot"]]
    target_downgraded = target_grade < int(target_base["grade"])

    neighbors = []
    neighbors_held = True
    for knot in trio["neighbor_knots"]:
        row, grade, _ = next((r, g, p) for r, g, p in graded if r["knot"] == knot)
        base = baseline_rows[knot]
        rose = grade > int(base["grade"])
        neighbors_held = neighbors_held and not rose
        neighbors.append({
            "knot": knot,
            "role": trio["by_knot"][knot],
            "baseline_grade": int(base["grade"]),
            "grade": grade,
            "grade_probabilities": None,
            "rose": rose,
            "unchanged_or_downgraded": not rose,
        })

    target_decision = {
        "knot": order["target_knot"],
        "role": ROLE_TARGET,
        "baseline_grade": int(target_base["grade"]),
        "grade": target_grade,
        "grade_probabilities": None,
        "downgraded": target_downgraded,
    }
    decision = {
        "model_digest": model["calibration_digest"],
        "model_cut_low": model["cut_low"],
        "model_cut_high": model["cut_high"],
        "target": target_decision,
        "neighbors": neighbors,
        "criteria": {
            "target_downgraded_vs_baseline": target_downgraded,
            "both_neighbors_not_upgraded": neighbors_held,
        },
        "passed": bool(target_downgraded and neighbors_held),
    }
    verdict = "passed" if decision["passed"] else "not_passed"

    conn.execute(
        "UPDATE thread_repair_attempts SET status='judged', verdict=%s, target_baseline_grade=%s, "
        "target_grade=%s, decision=%s, error=NULL, judged_by=%s, judged_at=now() WHERE id=%s",
        (verdict, int(target_base["grade"]), target_grade, Jsonb(decision), actor_id, attempt["id"]),
    )
    if verdict == "passed":
        conn.execute(
            "UPDATE thread_orders SET state='closed', closed_at=now(), "
            "close_reason='target_downgraded_and_neighbors_held' WHERE id=%s",
            (order["id"],),
        )
        # 换线单结单即该篮口本次修复闭环：同步消记检查单，释放同筐的
        # “一条在办检查单”约束，便于同一篮口后续开新检查。
        conn.execute(
            "UPDATE rim_inspections SET state='closed' WHERE id=%s AND state <> 'closed'",
            (order["inspection_id"],),
        )
    else:
        conn.execute("UPDATE thread_orders SET state='active' WHERE id=%s", (order["id"],))
    return decision


def _replay_existing(conn, order_id: int, existing) -> tuple[dict[str, Any], bool]:
    """Return an already-accepted attempt; re-run judging if it never settled.

    A replay never inserts an attempt or deducts line again.
    """
    if existing["status"] in ("received", "grade_failed"):
        order = conn.execute("SELECT * FROM thread_orders WHERE id=%s", (order_id,)).fetchone()
        try:
            _judge_attempt(conn, order, existing, existing["judged_by"] or existing["submitted_by"])
        except Exception:  # pragma: no cover - defensive; retry endpoint remains available
            log.exception("Replay re-judge failed for attempt %s", existing["id"])
    order_row = conn.execute("SELECT * FROM thread_orders WHERE id=%s", (order_id,)).fetchone()
    return _detail_for_row(conn, order_row, replayed_attempt_id=existing["id"]), True


def submit_attempt(conn, order_id: int, payload: Any, actor_id: int) -> tuple[dict[str, Any], bool]:
    """Record one repair round and judge it. Returns (order detail, replayed)."""
    if not isinstance(payload, dict):
        raise DomainError(422, "Attempt submission must be a JSON object")

    order = conn.execute("SELECT * FROM thread_orders WHERE id=%s FOR UPDATE", (order_id,)).fetchone()
    if order is None:
        raise DomainError(404, "Thread change order not found")
    if order["state"] == "closed":
        raise DomainError(409, "Thread order is closed; no further repair attempts are accepted")
    if order["state"] == "baseline":
        # 允许客户端跳过显式领单：只要三节留底已齐，首次返修即自动领单；
        # 留底未齐仍然拒收，保证“领单前先留底”的顺序。
        baseline_knots = {
            row["knot"]
            for row in conn.execute(
                "SELECT knot FROM thread_order_baselines WHERE order_id=%s", (order_id,)
            ).fetchall()
        }
        _, _, _, trio0 = _context(conn, order["inspection_id"])
        missing = [k for k in trio0["knots"] if k not in baseline_knots]
        if missing:
            raise DomainError(
                409,
                f"Complete the three-knot baseline (missing knots {missing}) and claim the "
                "thread order before submitting repairs",
            )
        conn.execute(
            "UPDATE thread_orders SET state='active', claimed_by=%s, claimed_at=now() WHERE id=%s",
            (actor_id, order_id),
        )
        order = conn.execute("SELECT * FROM thread_orders WHERE id=%s", (order_id,)).fetchone()
    if order["state"] == "judging":
        raise DomainError(
            409,
            "The latest repair attempt has not finished judging; retry its grading before the next attempt",
        )

    _, _, rim, trio = _context(conn, order["inspection_id"])

    consumed_raw = _first(payload, CONSUMED_KEYS)
    if consumed_raw is None:
        raise DomainError(422, "consumed_cm (actual thread used in cm) is required")
    consumed_cm = _as_int(consumed_raw, "consumed_cm")

    readings = parse_readings(payload_readings(payload, trio), trio)
    if len(readings) != 3:
        raise DomainError(422, "Each repair attempt must collect exactly three section readings")

    submitted_knots = {r["knot"] for r in readings}
    expected_knots = set(trio["knots"])
    if submitted_knots != expected_knots or len(submitted_knots) != 3:
        raise DomainError(
            409,
            f"Repair readings must cover exactly the target knot {order['target_knot']} and its "
            f"two ring neighbours {trio['neighbor_knots']} (expected knots {trio['knots']}); "
            f"received {sorted(submitted_knots)}",
        )

    explicit_no = _first(payload, ("attempt_no", "attempt_seq", "sequence", "round"))
    attempt_no = _as_int(explicit_no, "attempt_no", minimum=1, maximum=10_000) if explicit_no is not None else None
    ref = _first(payload, REF_KEYS)
    if ref is not None:
        ref = str(ref).strip()[:120] or None

    fingerprint = _fingerprint(consumed_cm, readings)

    # --- Identity-based dedup (client round number / idempotency key) ------
    if attempt_no is not None:
        existing = conn.execute(
            "SELECT * FROM thread_repair_attempts WHERE order_id=%s AND attempt_no=%s",
            (order_id, attempt_no),
        ).fetchone()
        if existing is not None:
            return _replay_existing(conn, order_id, existing)

    if ref is not None:
        existing = conn.execute(
            "SELECT * FROM thread_repair_attempts WHERE attempt_ref=%s", (ref,)
        ).fetchone()
        if existing is not None:
            if existing["order_id"] != order_id:
                raise DomainError(409, f"Attempt reference {ref} is already used by another order")
            return _replay_existing(conn, order_id, existing)

    # --- Content fingerprint dedup for keyless simultaneous identical posts ---
    if attempt_no is None and ref is None:
        duplicate = conn.execute(
            "SELECT * FROM thread_repair_attempts WHERE order_id=%s AND fingerprint=%s "
            "ORDER BY attempt_no DESC LIMIT 1",
            (order_id, fingerprint),
        ).fetchone()
        if duplicate is not None:
            return _replay_existing(conn, order_id, duplicate)

    # --- Allowance ledger: reject before any write when over remaining ------
    remaining = int(order["allowance_cm"]) - int(order["used_cm"])
    if consumed_cm > remaining:
        raise DomainError(
            409,
            f"Actual consumption {consumed_cm} cm exceeds the remaining allowance {remaining} cm; "
            "the submission was rejected and no line was deducted",
        )

    if attempt_no is None:
        latest = conn.execute(
            "SELECT COALESCE(MAX(attempt_no),0) AS n FROM thread_repair_attempts WHERE order_id=%s",
            (order_id,),
        ).fetchone()
        attempt_no = int(latest["n"]) + 1

    try:
        attempt = conn.execute(
            "INSERT INTO thread_repair_attempts"
            "(order_id,attempt_no,attempt_ref,fingerprint,consumed_cm,deducted_cm,status,"
            "target_knot,submitted_by) VALUES (%s,%s,%s,%s,%s,%s,'received',%s,%s) RETURNING *",
            (order_id, attempt_no, ref, fingerprint, consumed_cm, consumed_cm,
             order["target_knot"], actor_id),
        ).fetchone()
        with conn.cursor() as cursor:
            cursor.executemany(
                "INSERT INTO thread_attempt_reads(attempt_id,knot,role,tension_cn,lift_mm) "
                "VALUES (%s,%s,%s,%s,%s)",
                [(attempt["id"], r["knot"], trio["by_knot"][r["knot"]],
                  r["tension_cn"], r["lift_mm"]) for r in readings],
            )
        # 扣线后再判档：扣减与收单在同一事务内先落账。
        conn.execute(
            "UPDATE thread_orders SET used_cm=used_cm+%s, state='judging' WHERE id=%s",
            (consumed_cm, order_id),
        )
    except Exception as exc:  # unique race on (order_id, attempt_no) / attempt_ref
        from psycopg.errors import UniqueViolation
        if isinstance(exc, UniqueViolation):
            raise DomainError(
                409,
                "The same repair attempt was submitted concurrently; only one copy is accepted",
            ) from None
        raise

    # 判档使用锁定的原模型；任何判档异常都把已收读数与扣线保留为可重试状态。
    try:
        order = conn.execute("SELECT * FROM thread_orders WHERE id=%s", (order_id,)).fetchone()
        _judge_attempt(conn, order, attempt, actor_id)
    except Exception as exc:  # pragma: no cover - defensive recovery path
        log.exception("Thread attempt %s grading failed", attempt["id"])
        conn.execute(
            "UPDATE thread_repair_attempts SET status='grade_failed', error=%s WHERE id=%s",
            (str(exc)[:500], attempt["id"]),
        )
        conn.execute("UPDATE thread_orders SET state='judging' WHERE id=%s", (order_id,))

    return detail(conn, order_id), False


def regrade_attempt(conn, order_id: int, attempt_no: int, actor_id: int | None = None) -> dict[str, Any]:
    """Retry judging a failed (or pending) attempt from its stored readings.

    Never touches the line ledger: the consumption was deducted exactly once
    when the attempt was accepted.
    """
    order = conn.execute("SELECT * FROM thread_orders WHERE id=%s FOR UPDATE", (order_id,)).fetchone()
    if order is None:
        raise DomainError(404, "Thread change order not found")
    attempt = conn.execute(
        "SELECT * FROM thread_repair_attempts WHERE order_id=%s AND attempt_no=%s",
        (order_id, attempt_no),
    ).fetchone()
    if attempt is None:
        raise DomainError(404, f"Repair attempt {attempt_no} not found for this order")

    _judge_attempt(conn, order, attempt, actor_id)
    return detail(conn, order_id)
