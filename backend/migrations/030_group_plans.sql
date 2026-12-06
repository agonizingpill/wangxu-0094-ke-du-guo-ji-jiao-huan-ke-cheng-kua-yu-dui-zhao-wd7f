-- Multi-course equivalency plans: several exchange courses may together cover
-- one home course. Plans are produced by the comparison job and re-validated
-- against the live catalog at submission time.

ALTER TABLE equivalency_request ADD COLUMN concepts jsonb;

CREATE TABLE course_plan (
    request_id bigint NOT NULL REFERENCES equivalency_request(id) ON DELETE CASCADE,
    role text NOT NULL CHECK (role IN ('primary', 'backup')),
    course_code text NOT NULL REFERENCES partner_course(code),
    rank integer NOT NULL CHECK (rank >= 1),
    PRIMARY KEY (request_id, role, course_code),
    UNIQUE (request_id, role, rank)
);

CREATE TABLE course_closure (
    course_code text PRIMARY KEY REFERENCES partner_course(code),
    reason text NOT NULL,
    registered_by text NOT NULL,
    registered_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE equivalency_selection (
    request_id bigint PRIMARY KEY REFERENCES equivalency_request(id),
    backup_course text REFERENCES partner_course(code),
    submitted_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE selection_course (
    request_id bigint NOT NULL REFERENCES equivalency_selection(request_id) ON DELETE CASCADE,
    course_code text NOT NULL REFERENCES partner_course(code),
    rank integer NOT NULL CHECK (rank >= 1),
    PRIMARY KEY (request_id, course_code),
    UNIQUE (request_id, rank)
);
