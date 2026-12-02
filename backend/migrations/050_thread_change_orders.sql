-- 换线单：环上待修节与两邻节的留底、逐次返修的用线扣减与原模型分档。
-- 换线的“紧劲”会带到环上相邻两节，因此每张单固定登记三节，所有判档
-- 都复用该检查单锁定的 inspected_models 参数（原模型）。

CREATE TABLE thread_orders (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    code text NOT NULL UNIQUE,
    inspection_id bigint NOT NULL UNIQUE REFERENCES rim_inspections,
    rim_code text NOT NULL REFERENCES basket_rims,
    target_knot integer NOT NULL CHECK (target_knot BETWEEN 1 AND 48),
    neighbor_knots integer[] NOT NULL CHECK (cardinality(neighbor_knots) = 2),
    spool_ref text,
    -- 领单核定的线料额度（cm），即初始余量；每次返修实耗从这里扣减。
    allowance_cm integer NOT NULL CHECK (allowance_cm BETWEEN 1 AND 100000),
    used_cm integer NOT NULL DEFAULT 0 CHECK (used_cm >= 0),
    -- baseline：三节留底未齐/未领单；active：已领单可返修；
    -- judging：最近一次返修已扣线、判档尚未落定（含判档失败待重试）；
    -- closed：待修节降档且两邻节均未升档，结单退余线。
    state text NOT NULL DEFAULT 'baseline'
        CHECK (state IN ('baseline', 'active', 'judging', 'closed')),
    baseline_digest text,
    created_by bigint NOT NULL REFERENCES users,
    claimed_by bigint REFERENCES users,
    claimed_at timestamptz,
    closed_at timestamptz,
    close_reason text,
    created_at timestamptz NOT NULL DEFAULT now(),
    CHECK (used_cm <= allowance_cm),
    CHECK ((claimed_by IS NULL) = (claimed_at IS NULL)),
    CHECK (state <> 'active' OR claimed_at IS NOT NULL)
);

-- 领单前的三节留底：每节一行， grade/probabilities 由原模型对留底读数推断。
CREATE TABLE thread_order_baselines (
    order_id bigint NOT NULL REFERENCES thread_orders ON DELETE CASCADE,
    knot integer NOT NULL CHECK (knot BETWEEN 1 AND 48),
    role text NOT NULL CHECK (role IN ('target', 'neighbor_prev', 'neighbor_next')),
    tension_cn integer NOT NULL CHECK (tension_cn BETWEEN 5 AND 65),
    lift_mm double precision NOT NULL CHECK (lift_mm BETWEEN 0 AND 12),
    grade integer NOT NULL CHECK (grade BETWEEN 1 AND 3),
    grade_probabilities double precision[] NOT NULL CHECK (cardinality(grade_probabilities) = 3),
    model_digest text NOT NULL,
    source text NOT NULL DEFAULT 'existing_read'
        CHECK (source IN ('existing_read', 'supplement')),
    recorded_by bigint REFERENCES users,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (order_id, knot)
);

-- 每次返修（同次提交只收一份）。attempt_no 单内递增；attempt_ref 为可选的
-- 客户端幂等键；fingerprint 用于无键并发/重复提交的内容去重。
CREATE TABLE thread_repair_attempts (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    order_id bigint NOT NULL REFERENCES thread_orders ON DELETE CASCADE,
    attempt_no integer NOT NULL CHECK (attempt_no >= 1),
    attempt_ref text UNIQUE,
    fingerprint text NOT NULL,
    -- 本次实耗（cm）。超余量的提交在扣线前拒收，不会产生本行。
    consumed_cm integer NOT NULL CHECK (consumed_cm BETWEEN 1 AND 100000),
    deducted_cm integer NOT NULL DEFAULT 0 CHECK (deducted_cm >= 0),
    -- received：已收三节读数并扣线、待判档；judged：判档完成；
    -- grade_failed：判档失败，可用已收读数重试且不重复扣线。
    status text NOT NULL DEFAULT 'received'
        CHECK (status IN ('received', 'judged', 'grade_failed')),
    verdict text CHECK (verdict IN ('passed', 'not_passed')),
    target_knot integer NOT NULL CHECK (target_knot BETWEEN 1 AND 48),
    target_baseline_grade integer CHECK (target_baseline_grade BETWEEN 1 AND 3),
    target_grade integer CHECK (target_grade BETWEEN 1 AND 3),
    decision jsonb,
    error text,
    submitted_by bigint NOT NULL REFERENCES users,
    judged_by bigint REFERENCES users,
    created_at timestamptz NOT NULL DEFAULT now(),
    judged_at timestamptz,
    UNIQUE (order_id, attempt_no)
);
CREATE INDEX thread_attempts_order_no ON thread_repair_attempts(order_id, attempt_no);

-- 每次返修收齐的三节复测读数及其原模型分档。
CREATE TABLE thread_attempt_reads (
    attempt_id bigint NOT NULL REFERENCES thread_repair_attempts ON DELETE CASCADE,
    knot integer NOT NULL CHECK (knot BETWEEN 1 AND 48),
    role text NOT NULL CHECK (role IN ('target', 'neighbor_prev', 'neighbor_next')),
    tension_cn integer NOT NULL CHECK (tension_cn BETWEEN 5 AND 65),
    lift_mm double precision NOT NULL CHECK (lift_mm BETWEEN 0 AND 12),
    grade integer CHECK (grade BETWEEN 1 AND 3),
    grade_probabilities double precision[]
        CHECK (grade_probabilities IS NULL OR cardinality(grade_probabilities) = 3),
    PRIMARY KEY (attempt_id, knot)
);
CREATE INDEX thread_attempt_reads_knot ON thread_attempt_reads(knot);
