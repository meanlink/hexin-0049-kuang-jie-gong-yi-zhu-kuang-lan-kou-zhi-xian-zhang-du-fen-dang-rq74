CREATE TABLE basket_rims (
    code text PRIMARY KEY,
    title text NOT NULL,
    knot_count integer NOT NULL CHECK (knot_count BETWEEN 8 AND 48),
    fiber text NOT NULL CHECK (fiber IN ('bamboo','rattan'))
);
CREATE TABLE tension_examples (
    code text PRIMARY KEY,
    knot_fraction double precision NOT NULL CHECK (knot_fraction BETWEEN 0 AND 1),
    tension_cn integer NOT NULL CHECK (tension_cn BETWEEN 5 AND 65),
    lift_mm double precision NOT NULL CHECK (lift_mm BETWEEN 0 AND 12),
    fiber text NOT NULL CHECK (fiber IN ('bamboo','rattan')),
    grade integer NOT NULL CHECK (grade BETWEEN 1 AND 3)
);
