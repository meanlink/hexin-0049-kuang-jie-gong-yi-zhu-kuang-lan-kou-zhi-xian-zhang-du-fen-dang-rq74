CREATE TABLE rim_inspections (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    code text NOT NULL UNIQUE,
    rim_code text NOT NULL REFERENCES basket_rims,
    opened_by bigint NOT NULL REFERENCES users,
    job_id bigint UNIQUE REFERENCES jobs,
    state text NOT NULL DEFAULT 'collecting'
        CHECK (state IN ('collecting','queued','graded','eligible','issued','closed','unsupported')),
    target_knot integer,
    hold_reason text
);
CREATE UNIQUE INDEX one_open_rim_inspection ON rim_inspections(rim_code)
    WHERE state IN ('collecting','queued','graded','eligible','issued');
CREATE TABLE knot_reads (
    inspection_id bigint NOT NULL REFERENCES rim_inspections,
    knot integer NOT NULL CHECK (knot BETWEEN 1 AND 48),
    tension_cn integer NOT NULL CHECK (tension_cn BETWEEN 5 AND 65),
    lift_mm double precision NOT NULL CHECK (lift_mm BETWEEN 0 AND 12),
    grade integer CHECK (grade BETWEEN 1 AND 3),
    grade_probabilities double precision[],
    PRIMARY KEY (inspection_id,knot),
    CHECK (grade_probabilities IS NULL OR cardinality(grade_probabilities)=3)
);
ALTER TABLE rim_inspections ADD FOREIGN KEY (id,target_knot) REFERENCES knot_reads(inspection_id,knot);
