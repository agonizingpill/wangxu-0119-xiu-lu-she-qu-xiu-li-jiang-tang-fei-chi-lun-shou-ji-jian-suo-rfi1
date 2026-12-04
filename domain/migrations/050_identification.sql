CREATE TABLE identification_sessions (
    search INTEGER PRIMARY KEY REFERENCES searches(id),
    state TEXT NOT NULL CHECK(state IN ('open','resolved','exhausted')),
    answers INTEGER NOT NULL DEFAULT 0 CHECK(answers BETWEEN 0 AND 2),
    resolved_specimen TEXT REFERENCES specimens(serial)
);
CREATE TABLE identification_questions (
    id INTEGER PRIMARY KEY,
    search INTEGER NOT NULL REFERENCES searches(id),
    slot INTEGER NOT NULL CHECK(slot IN (1,2)),
    field TEXT NOT NULL,
    prompt TEXT NOT NULL,
    option_snapshot TEXT NOT NULL,
    state TEXT NOT NULL CHECK(state IN ('open','answered','invalid'))
);
CREATE INDEX identification_question_slot ON identification_questions(search,slot);
CREATE TABLE identification_answers (
    question INTEGER PRIMARY KEY REFERENCES identification_questions(id),
    choice TEXT,
    outcome TEXT NOT NULL,
    resolved_specimen TEXT
);
