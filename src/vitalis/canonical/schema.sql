-- Vitalis v2 — Single embedded DuckDB schema (offline file-export portfolio edition).
-- Executed once at store initialization via DuckDBStore.init_schema().

CREATE SEQUENCE IF NOT EXISTS seq_obs_id START 1;
CREATE SEQUENCE IF NOT EXISTS seq_import_id START 1;
CREATE SEQUENCE IF NOT EXISTS seq_quarantine_id START 1;
CREATE SEQUENCE IF NOT EXISTS seq_lab_review_id START 1;
CREATE SEQUENCE IF NOT EXISTS seq_audit_seq START 1;

-- --------------------------------------------------------------------------- Reference tables

CREATE TABLE IF NOT EXISTS metric (
    metric_id            VARCHAR PRIMARY KEY,
    label_en             VARCHAR NOT NULL,
    label_es             VARCHAR NOT NULL,
    category             VARCHAR NOT NULL,
    loinc_code           VARCHAR,
    ucum_unit            VARCHAR NOT NULL,
    baseline_window_days INTEGER NOT NULL DEFAULT 60
);

CREATE TABLE IF NOT EXISTS source_alias (
    source_system VARCHAR NOT NULL,
    source_code   VARCHAR NOT NULL,
    metric_id     VARCHAR NOT NULL,
    PRIMARY KEY (source_system, source_code)
);

CREATE TABLE IF NOT EXISTS source_precedence (
    source_system VARCHAR PRIMARY KEY,
    rank          INTEGER NOT NULL
);

INSERT OR IGNORE INTO source_precedence (source_system, rank) VALUES
    ('lab_pdf', 10),
    ('fhir_bundle', 15),
    ('apple_export', 20),
    ('garmin_export', 22),
    ('google_export', 25),
    ('renpho_csv', 30),
    ('manual', 50),
    ('synthetic', 80);

-- --------------------------------------------------------------------------- Analytical tables

CREATE TABLE IF NOT EXISTS obs_numeric (
    obs_id        UBIGINT PRIMARY KEY DEFAULT nextval('seq_obs_id'),
    metric_id     VARCHAR NOT NULL,
    ts            TIMESTAMPTZ NOT NULL,
    granularity   VARCHAR NOT NULL DEFAULT 'day',
    value         DOUBLE NOT NULL,
    unit          VARCHAR NOT NULL,
    source_system VARCHAR NOT NULL,
    device_id     VARCHAR,
    quality       SMALLINT NOT NULL DEFAULT 100
);

CREATE TABLE IF NOT EXISTS lab_observation (
    lab_id             VARCHAR PRIMARY KEY,
    metric_id          VARCHAR NOT NULL,
    panel              VARCHAR NOT NULL DEFAULT 'labs',
    report_id          VARCHAR NOT NULL,
    value              DOUBLE NOT NULL,
    unit               VARCHAR NOT NULL,
    ref_low            DOUBLE,
    ref_high           DOUBLE,
    ref_text           VARCHAR,
    method             VARCHAR,
    flag_raw           VARCHAR,
    mapping_confidence DOUBLE,
    extract_confidence DOUBLE,
    reported_at        TIMESTAMPTZ NOT NULL
);

CREATE TABLE IF NOT EXISTS lab_panel (
    report_id   VARCHAR PRIMARY KEY,
    panel_name  VARCHAR NOT NULL,
    reported_at TIMESTAMPTZ NOT NULL,
    source_name VARCHAR
);

-- --------------------------------------------------------------------------- Operational & audit

CREATE TABLE IF NOT EXISTS import_runs (
    import_id            UBIGINT PRIMARY KEY DEFAULT nextval('seq_import_id'),
    source_id            VARCHAR NOT NULL,
    input_name           VARCHAR NOT NULL,
    input_sha256         VARCHAR NOT NULL,
    status               VARCHAR NOT NULL DEFAULT 'ok',
    records_total        INTEGER NOT NULL DEFAULT 0,
    observations_written INTEGER NOT NULL DEFAULT 0,
    daily_rows_written   INTEGER NOT NULL DEFAULT 0,
    skipped_existing     INTEGER NOT NULL DEFAULT 0,
    quarantined_count    INTEGER NOT NULL DEFAULT 0,
    detail_json          VARCHAR NOT NULL DEFAULT '{}',
    imported_at          TIMESTAMPTZ NOT NULL
);

CREATE TABLE IF NOT EXISTS quarantine_items (
    qid                 UBIGINT PRIMARY KEY DEFAULT nextval('seq_quarantine_id'),
    import_id           UBIGINT,
    source_id           VARCHAR NOT NULL,
    reason              VARCHAR NOT NULL,
    source_code         VARCHAR NOT NULL,
    count               INTEGER NOT NULL DEFAULT 1,
    example_payload_hash VARCHAR,
    recorded_at         TIMESTAMPTZ NOT NULL
);

CREATE TABLE IF NOT EXISTS lab_review_queue (
    review_id          UBIGINT PRIMARY KEY DEFAULT nextval('seq_lab_review_id'),
    report_id          VARCHAR NOT NULL,
    page               INTEGER NOT NULL DEFAULT 1,
    panel              VARCHAR NOT NULL DEFAULT 'labs',
    marker_raw         VARCHAR NOT NULL,
    value_raw          VARCHAR NOT NULL,
    unit_raw           VARCHAR NOT NULL DEFAULT '',
    source_line        VARCHAR NOT NULL,
    metric_id          VARCHAR,
    value_parsed       DOUBLE,
    value_canonical    DOUBLE,
    unit_canonical     VARCHAR,
    ref_low            DOUBLE,
    ref_high           DOUBLE,
    ref_text           VARCHAR,
    flag_raw           VARCHAR,
    extract_confidence      DOUBLE NOT NULL DEFAULT 0.0,
    mapping_confidence      DOUBLE,
    extraction_method       VARCHAR NOT NULL DEFAULT 'pymupdf_table',
    loinc_code              VARCHAR,
    suggested_mappings_json VARCHAR NOT NULL DEFAULT '[]',
    reasons_json            VARCHAR NOT NULL DEFAULT '[]',
    reported_at             VARCHAR,
    status             VARCHAR NOT NULL DEFAULT 'pending',
    created_at         TIMESTAMPTZ NOT NULL,
    resolved_at        TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS audit_log (
    seq        UBIGINT PRIMARY KEY DEFAULT nextval('seq_audit_seq'),
    ts         TIMESTAMPTZ NOT NULL,
    event_type VARCHAR NOT NULL,
    actor      VARCHAR NOT NULL,
    entity     VARCHAR NOT NULL,
    detail     VARCHAR NOT NULL DEFAULT '{}',
    prev_hash  VARCHAR NOT NULL,
    row_hash   VARCHAR NOT NULL
);

CREATE TABLE IF NOT EXISTS analysis_snapshot (
    snapshot_id   VARCHAR PRIMARY KEY,
    as_of_day     DATE NOT NULL,
    window_days   INTEGER NOT NULL,
    inputs_hash   VARCHAR NOT NULL,
    created_at    TIMESTAMPTZ NOT NULL,
    packet_json   VARCHAR NOT NULL
);

CREATE TABLE IF NOT EXISTS twin_body_state (
    day              DATE NOT NULL,
    presentation     VARCHAR NOT NULL,
    inputs_hash      VARCHAR NOT NULL,
    composition_tier VARCHAR NOT NULL,
    geometry_tier    VARCHAR NOT NULL,
    state_json       VARCHAR NOT NULL,
    updated_at       TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (day, presentation)
);

CREATE TABLE IF NOT EXISTS twin_solution (
    day              DATE NOT NULL,
    presentation     VARCHAR NOT NULL,
    model_version    VARCHAR NOT NULL,
    solver_version   VARCHAR NOT NULL,
    inputs_hash      VARCHAR NOT NULL,
    theta_json       VARCHAR NOT NULL,
    achieved_json    VARCHAR NOT NULL,
    uncertainty_json VARCHAR NOT NULL,
    delta_key        VARCHAR NOT NULL,
    delta_scale      DOUBLE NOT NULL,
    delta_bytes      INTEGER NOT NULL,
    vertex_count     INTEGER NOT NULL,
    out_of_envelope  BOOLEAN NOT NULL DEFAULT FALSE,
    solved_at        TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (day, presentation, model_version, solver_version)
);

-- Demo-reset idempotency lives outside USER_DATA_TABLES so purge cannot erase it.
CREATE TABLE IF NOT EXISTS demo_idempotency (
    source_id     VARCHAR NOT NULL,
    input_name    VARCHAR NOT NULL,
    request_hash  VARCHAR NOT NULL,
    status        VARCHAR NOT NULL,
    response_json VARCHAR NOT NULL,
    operation_id  VARCHAR NOT NULL,
    created_at    TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (source_id, input_name)
);

-- --------------------------------------------------------------------------- Conflict-resolved view

-- O(N log N) windowed precedence view replacing the v1 O(N^2) correlated NOT EXISTS view.
CREATE OR REPLACE VIEW obs_numeric_preferred AS
SELECT
    o.obs_id,
    o.metric_id,
    o.ts,
    o.granularity,
    o.value,
    o.unit,
    o.source_system,
    o.device_id,
    o.quality
FROM obs_numeric AS o
LEFT JOIN source_precedence AS sp ON sp.source_system = o.source_system
QUALIFY ROW_NUMBER() OVER (
    PARTITION BY o.metric_id, o.granularity, CAST(o.ts AT TIME ZONE 'UTC' AS DATE)
    ORDER BY COALESCE(sp.rank, 99) ASC, o.quality DESC NULLS LAST, o.ts DESC, o.obs_id DESC
) = 1;
