"""Additive feedback migration, with parent-archive cascade and deduplication."""
FEEDBACK_TABLES = (
    """CREATE TABLE recommendation_feedback (
        id TEXT PRIMARY KEY, report_id TEXT NOT NULL,
        memory_id TEXT REFERENCES memory_records(id) ON DELETE CASCADE,
        recommendation_key TEXT NOT NULL,
        scope TEXT NOT NULL,
        target TEXT NOT NULL CHECK (target IN ('response','recommendation')),
        rating TEXT NOT NULL CHECK (rating IN ('helpful','partially_helpful','not_helpful','problem_resolved',
            'problem_persists','not_attempted','outcome_uncertain','incorrect_explanation')),
        attempted INTEGER CHECK (attempted IS NULL OR attempted IN (0,1)),
        outcome TEXT NOT NULL CHECK (outcome IN ('pending','resolved','persists','uncertain')),
        notes TEXT NOT NULL, evaluation TEXT, evaluation_state TEXT, evidence_utc TEXT NOT NULL,
        created_utc TEXT NOT NULL, updated_utc TEXT NOT NULL, expires_utc TEXT NOT NULL,
        UNIQUE (report_id, target, recommendation_key),
        CHECK ((target = 'response' AND recommendation_key = '' AND attempted IS NULL AND outcome = 'pending'
            AND evaluation IS NULL) OR (target = 'recommendation' AND recommendation_key <> ''
            AND attempted IS NOT NULL AND memory_id IS NOT NULL)),
        CHECK (attempted IS NULL OR attempted = 1 OR (outcome = 'pending' AND evaluation IS NULL))
    )""",
    "CREATE INDEX feedback_scope_time ON recommendation_feedback(scope, created_utc DESC)",
    "CREATE INDEX feedback_expiry ON recommendation_feedback(expires_utc)",
    "CREATE INDEX feedback_memory ON recommendation_feedback(memory_id)",
    """CREATE UNIQUE INDEX feedback_one_attempt_per_capture
       ON recommendation_feedback(scope, recommendation_key, evidence_utc) WHERE target = 'recommendation'""",
)
