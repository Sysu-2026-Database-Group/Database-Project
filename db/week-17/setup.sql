:On Error exit
-- 第 17 周：预测驱动补货的数据库对象。
-- 目标为含 week15 数据与经营侧 dbo/api 的单库副本；不改源库、不重建 week16 已有表。
USE [$(DatabaseName)];
GO
SET NOCOUNT ON;
SET XACT_ABORT ON;
SET ANSI_NULLS ON;
SET QUOTED_IDENTIFIER ON;
SET ANSI_PADDING ON;
SET ANSI_WARNINGS ON;
SET CONCAT_NULL_YIELDS_NULL ON;
SET ARITHABORT ON;
SET NUMERIC_ROUNDABORT OFF;
IF DB_NAME() NOT LIKE N'ShiguangBookstoreWeek7%'
    THROW 53400, N'Week17 对象只允许部署到 Week7 隔离验收副本。', 1;
IF @@TRANCOUNT <> 0
    THROW 53400, N'部署时不得存在外层事务。', 1;
IF OBJECT_ID(N'week15.goods', N'U') IS NULL
    THROW 53400, N'请先在本库准备第 15 周 week15 数据集。', 1;
IF OBJECT_ID(N'dbo.goods', N'U') IS NULL OR OBJECT_ID(N'dbo.stock_movement', N'U') IS NULL
    THROW 53400, N'请先在本库部署经营侧 dbo 结构。', 1;

-- 第一阶段：week16 表（验收副本在同一库内保存预测批次；与 db/week-16/schema.sql 定义一致）。
BEGIN TRANSACTION;
IF SCHEMA_ID(N'week16') IS NULL
    EXEC(N'CREATE SCHEMA week16 AUTHORIZATION dbo');
IF OBJECT_ID(N'week16.prediction_calendar', N'U') IS NULL
CREATE TABLE week16.prediction_calendar (
    calendar_date date PRIMARY KEY,
    is_weekend bit NOT NULL,
    is_holiday bit NOT NULL
);
IF NOT EXISTS (SELECT 1 FROM week16.prediction_calendar WHERE calendar_date='20261216')
    INSERT week16.prediction_calendar (calendar_date,is_weekend,is_holiday)
    VALUES ('20261216',0,0);

IF OBJECT_ID(N'week16.prediction_run', N'U') IS NULL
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
IF OBJECT_ID(N'week16.prediction_result', N'U') IS NULL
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
GO

-- 第二阶段：新增流水列单独成批，后续批次才能引用。
IF SCHEMA_ID(N'week17') IS NULL
    EXEC(N'CREATE SCHEMA week17 AUTHORIZATION dbo');
IF COL_LENGTH(N'dbo.stock_movement', N'prediction_run_id') IS NULL
    ALTER TABLE dbo.stock_movement ADD prediction_run_id bigint NULL;
GO

-- 第三阶段：外键、重写来源检查、反馈表与索引。
BEGIN TRANSACTION;
IF NOT EXISTS (SELECT 1 FROM sys.foreign_keys
    WHERE name=N'FK_stock_movement_prediction_run_id'
      AND parent_object_id=OBJECT_ID(N'dbo.stock_movement'))
    ALTER TABLE dbo.stock_movement ADD CONSTRAINT FK_stock_movement_prediction_run_id
        FOREIGN KEY (prediction_run_id) REFERENCES week16.prediction_run(run_id);
IF OBJECT_ID(N'dbo.CK_stock_movement_source', N'C') IS NOT NULL
    ALTER TABLE dbo.stock_movement DROP CONSTRAINT CK_stock_movement_source;
ALTER TABLE dbo.stock_movement ADD CONSTRAINT CK_stock_movement_source CHECK (
    (change_type=N'购入' AND stock_after>stock_before
        AND ((request_id IS NOT NULL AND prediction_run_id IS NULL)
          OR (request_id IS NULL AND prediction_run_id IS NOT NULL))
        AND sale_id IS NULL AND return_item_id IS NULL)
    OR (change_type=N'卖出' AND stock_after<stock_before AND sale_id IS NOT NULL
        AND request_id IS NULL AND return_item_id IS NULL AND prediction_run_id IS NULL)
    OR (change_type=N'退货' AND stock_after>stock_before AND return_item_id IS NOT NULL
        AND request_id IS NULL AND sale_id IS NULL AND prediction_run_id IS NULL)
    OR (change_type=N'损坏' AND stock_after<stock_before AND stock_before-stock_after BETWEEN 1 AND 1000
        AND request_id IS NULL AND sale_id IS NULL AND return_item_id IS NULL
        AND prediction_run_id IS NULL AND note IS NOT NULL AND LEN(LTRIM(RTRIM(note)))>0)
);

IF OBJECT_ID(N'week17.restock_feedback', N'U') IS NULL
CREATE TABLE week17.restock_feedback (
    id bigint IDENTITY(1,1) NOT NULL CONSTRAINT PK_restock_feedback PRIMARY KEY,
    run_id bigint NOT NULL,
    goods_id int NOT NULL,
    suggested_units int NOT NULL CONSTRAINT CK_restock_feedback_suggested CHECK (suggested_units >= 0),
    actual_units int NULL CONSTRAINT CK_restock_feedback_actual CHECK (actual_units IS NULL OR actual_units >= 0),
    stock_before int NULL,
    stock_after int NULL,
    status nvarchar(10) NOT NULL CONSTRAINT CK_restock_feedback_status CHECK (status IN (N'成功', N'无需补货', N'失败')),
    reason nvarchar(200) NULL,
    failure_reason nvarchar(400) NULL,
    handled_by varchar(11) NOT NULL
        CONSTRAINT FK_restock_feedback_employee FOREIGN KEY REFERENCES dbo.employee(phone),
    created_at datetime2(3) NOT NULL CONSTRAINT DF_restock_feedback_created_at DEFAULT (SYSUTCDATETIME()),
    CONSTRAINT FK_restock_feedback_result FOREIGN KEY (run_id, goods_id)
        REFERENCES week16.prediction_result(run_id, goods_id),
    CONSTRAINT CK_restock_feedback_state CHECK (
        (status=N'成功' AND actual_units IS NOT NULL AND stock_before IS NOT NULL
            AND stock_after IS NOT NULL AND stock_after=stock_before+actual_units
            AND failure_reason IS NULL)
        OR (status=N'无需补货' AND actual_units=0 AND suggested_units=0
            AND failure_reason IS NULL
            AND ((stock_before IS NULL AND stock_after IS NULL)
              OR (stock_before IS NOT NULL AND stock_after=stock_before)))
        OR (status=N'失败' AND failure_reason IS NOT NULL
            AND LEN(LTRIM(RTRIM(failure_reason)))>0
            AND stock_before IS NULL AND stock_after IS NULL)
    ),
    CONSTRAINT CK_restock_feedback_reason CHECK (
        status<>N'成功' OR actual_units=suggested_units
        OR (reason IS NOT NULL AND LEN(LTRIM(RTRIM(reason)))>0)
    )
);
IF NOT EXISTS (SELECT 1 FROM sys.indexes
    WHERE object_id=OBJECT_ID(N'week17.restock_feedback') AND name=N'UX_restock_feedback_handled')
    CREATE UNIQUE INDEX UX_restock_feedback_handled ON week17.restock_feedback(run_id, goods_id)
        WHERE status IN (N'成功', N'无需补货');

-- 应用角色不得直接读写 week17 反馈表；只能通过 api 存储过程访问。
IF DATABASE_PRINCIPAL_ID(N'bookstore_app_auth') IS NOT NULL
    DENY SELECT, INSERT, UPDATE, DELETE ON SCHEMA::week17 TO bookstore_app_auth;
IF DATABASE_PRINCIPAL_ID(N'bookstore_app_cashier') IS NOT NULL
    DENY SELECT, INSERT, UPDATE, DELETE ON SCHEMA::week17 TO bookstore_app_cashier;
IF DATABASE_PRINCIPAL_ID(N'bookstore_app_inventory') IS NOT NULL
    DENY SELECT, INSERT, UPDATE, DELETE ON SCHEMA::week17 TO bookstore_app_inventory;
IF DATABASE_PRINCIPAL_ID(N'bookstore_app_manager') IS NOT NULL
    DENY SELECT, INSERT, UPDATE, DELETE ON SCHEMA::week17 TO bookstore_app_manager;
IF DATABASE_PRINCIPAL_ID(N'bookstore_app_guest') IS NOT NULL
    DENY SELECT, INSERT, UPDATE, DELETE ON SCHEMA::week17 TO bookstore_app_guest;
IF DATABASE_PRINCIPAL_ID(N'bookstore_app_task') IS NOT NULL
    DENY SELECT, INSERT, UPDATE, DELETE ON SCHEMA::week17 TO bookstore_app_task;
COMMIT;
GO

CREATE OR ALTER FUNCTION week17.fn_latest_valid_run(@prediction_date date)
RETURNS TABLE
AS
RETURN
(
    SELECT TOP (1)
        r.run_id, r.prediction_date, r.finished_at, r.dataset_id, r.model_name
    FROM week16.prediction_run r
    WHERE r.status=N'SUCCESS'
      AND r.finished_at IS NOT NULL
      AND r.prediction_date=@prediction_date
      AND EXISTS (SELECT 1 FROM week15.goods)
      AND NOT EXISTS (
          SELECT 1 FROM week15.goods g
          WHERE NOT EXISTS (
              SELECT 1 FROM week16.prediction_result pr
              WHERE pr.run_id=r.run_id AND pr.goods_id=g.id
          )
      )
      AND NOT EXISTS (
          SELECT 1 FROM week16.prediction_result pr
          WHERE pr.run_id=r.run_id
            AND NOT EXISTS (SELECT 1 FROM week15.goods g WHERE g.id=pr.goods_id)
      )
    ORDER BY r.finished_at DESC, r.run_id DESC
);
GO
PRINT N'week17/setup.sql PASS';
GO
