SET XACT_ABORT ON;
IF DB_NAME() <> N'ShiguangBookstoreWeek15' OR OBJECT_ID('week15.feature_dataset') IS NULL
    THROW 51600, 'Expected Week15 lab database and dataset', 1;

BEGIN TRANSACTION;
IF SCHEMA_ID('week16') IS NULL EXEC('CREATE SCHEMA week16');
IF OBJECT_ID('week16.prediction_calendar','U') IS NULL
CREATE TABLE week16.prediction_calendar (
    calendar_date date PRIMARY KEY,
    is_weekend bit NOT NULL,
    is_holiday bit NOT NULL
);
-- Synthetic business calendar, independent of Week 15's 90 historical days.
IF NOT EXISTS (SELECT 1 FROM week16.prediction_calendar WHERE calendar_date='20261216')
    INSERT week16.prediction_calendar (calendar_date,is_weekend,is_holiday)
    VALUES ('20261216',0,0);

IF OBJECT_ID('week16.prediction_run','U') IS NULL
CREATE TABLE week16.prediction_run (
    run_id bigint IDENTITY PRIMARY KEY,
    started_at datetime2(3) NOT NULL DEFAULT SYSUTCDATETIME(),
    finished_at datetime2(3),
    status varchar(10) NOT NULL DEFAULT 'RUNNING' CHECK (status IN ('RUNNING','SUCCESS','FAILED')),
    dataset_id varchar(64) NOT NULL,
    input_sha256 char(64),
    prediction_date date NOT NULL,
    train_start date NOT NULL,
    train_end date NOT NULL,
    test_start date NOT NULL,
    test_end date NOT NULL,
    refit_start date NOT NULL,
    refit_end date NOT NULL,
    model_name varchar(100) NOT NULL,
    features varchar(200) NOT NULL,
    safety_rule varchar(100) NOT NULL,
    failure_reason nvarchar(300),
    CHECK ((status='RUNNING' AND finished_at IS NULL)
        OR (status='SUCCESS' AND finished_at IS NOT NULL AND input_sha256 IS NOT NULL)
        OR (status='FAILED' AND finished_at IS NOT NULL AND failure_reason IS NOT NULL))
);
IF OBJECT_ID('week16.prediction_result','U') IS NULL
CREATE TABLE week16.prediction_result (
    run_id bigint NOT NULL REFERENCES week16.prediction_run(run_id),
    goods_id int NOT NULL,
    raw_prediction float NOT NULL,
    prediction float NOT NULL CHECK (prediction >= 0),
    forecast_units int NOT NULL CHECK (forecast_units >= 0),
    avg_7 decimal(12,4) NOT NULL,
    stock_date date NOT NULL,
    current_stock int NOT NULL CHECK (current_stock >= 0),
    safety_stock int NOT NULL CHECK (safety_stock >= 0),
    suggested_units int NOT NULL CHECK (suggested_units >= 0),
    PRIMARY KEY (run_id, goods_id),
    CHECK (prediction = CASE WHEN raw_prediction < 0 THEN 0 ELSE raw_prediction END),
    CHECK (forecast_units = CEILING(prediction)),
    CHECK (safety_stock = CASE WHEN avg_7 < 0 THEN 0 ELSE CEILING(avg_7) END),
    CHECK (suggested_units = CASE WHEN forecast_units + safety_stock > current_stock
           THEN forecast_units + safety_stock - current_stock ELSE 0 END)
);
COMMIT;
