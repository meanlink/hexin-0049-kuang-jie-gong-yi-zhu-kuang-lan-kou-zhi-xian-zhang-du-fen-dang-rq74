CREATE TABLE inspected_models (
    inspection_id bigint PRIMARY KEY REFERENCES rim_inspections,
    weights double precision[] NOT NULL CHECK (cardinality(weights)=4),
    cut_low double precision NOT NULL,
    cut_high double precision NOT NULL CHECK (cut_high > cut_low),
    loss double precision NOT NULL CHECK (loss >= 0),
    calibration_digest text NOT NULL
);
CREATE TABLE knot_rechecks (
    inspection_id bigint PRIMARY KEY REFERENCES rim_inspections,
    knot integer NOT NULL,
    tension_cn integer NOT NULL CHECK (tension_cn BETWEEN 5 AND 65),
    lift_mm double precision NOT NULL CHECK (lift_mm BETWEEN 0 AND 12),
    grade integer NOT NULL CHECK (grade BETWEEN 1 AND 3),
    checked_by bigint NOT NULL REFERENCES users,
    FOREIGN KEY (inspection_id,knot) REFERENCES knot_reads
);
