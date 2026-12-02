CREATE TABLE thread_vouchers (
    inspection_id bigint PRIMARY KEY REFERENCES knot_rechecks,
    spool_ref text NOT NULL UNIQUE,
    lengths_cm integer NOT NULL CHECK (lengths_cm BETWEEN 10 AND 150),
    issued_by bigint NOT NULL REFERENCES users,
    issued_at timestamptz NOT NULL DEFAULT now(),
    used_at timestamptz,
    used_by bigint REFERENCES users,
    CHECK ((used_by IS NULL) = (used_at IS NULL))
);
