:On Error exit
-- 第 17 周：预测补货事务与库存调整过程扩展。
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
    THROW 53400, N'Week17 过程只允许部署到 Week7 隔离验收副本。', 1;
IF OBJECT_ID(N'week17.restock_feedback', N'U') IS NULL
    OR OBJECT_ID(N'week17.fn_latest_valid_run', N'IF') IS NULL
    OR OBJECT_ID(N'api.usp_require_employee', N'P') IS NULL
    THROW 53400, N'请先部署 week-17/setup.sql 与经营侧入口基础。', 1;
GO
-- 库存调整过程：保留既有调用方式，在末尾追加预测批次来源参数。
CREATE OR ALTER PROCEDURE api.usp_adjust_stock
    @goods_id bigint,@delta int,@change_type nvarchar(10),@employee_phone varchar(11),
    @session_version int,@source_id bigint=NULL,@reason nvarchar(max)=NULL,@changed_at datetime2=NULL,
    @prediction_run_id bigint=NULL
AS
BEGIN
    SET NOCOUNT ON;
    SET ANSI_PADDING ON;
    SET ANSI_WARNINGS ON;
    SET CONCAT_NULL_YIELDS_NULL ON;
    SET ARITHABORT ON;
    SET NUMERIC_ROUNDABORT OFF;
    IF @@TRANCOUNT=0 THROW 52301,N'库存调整需要调用方事务。',1;
    IF @goods_id IS NULL OR @goods_id<=0 OR @delta IS NULL OR @delta=0
       OR @change_type IS NULL OR @change_type NOT IN(N'购入',N'卖出',N'退货',N'损坏')
       OR (@change_type IN(N'购入',N'退货') AND @delta<0)
       OR (@change_type=N'卖出' AND @delta>0)
       OR (@change_type=N'购入' AND NOT (
             (@source_id IS NOT NULL AND @source_id>0 AND @prediction_run_id IS NULL)
          OR (@source_id IS NULL AND @prediction_run_id IS NOT NULL AND @prediction_run_id>0)))
       OR (@change_type<>N'购入' AND @prediction_run_id IS NOT NULL)
       OR (@change_type NOT IN(N'损坏',N'购入') AND (@source_id IS NULL OR @source_id<=0))
       OR (@change_type=N'损坏' AND (@source_id IS NOT NULL OR @delta NOT BETWEEN -1000 AND -1
           OR NULLIF(LTRIM(RTRIM(@reason)),N'') IS NULL OR DATALENGTH(@reason)>400))
        THROW 52301,N'库存变动类型、来源或数量无效。',1;
    DECLARE @role nvarchar(10)=CASE WHEN @change_type=N'卖出' THEN N'收银员' ELSE N'库管' END;
    EXEC api.usp_require_employee @employee_phone,@session_version,@role;
    DECLARE @stock int,@reserved int;
    SELECT @stock=stock_total,@reserved=reserved_qty FROM dbo.goods WITH(UPDLOCK,HOLDLOCK) WHERE id=@goods_id;
    IF @stock IS NULL
    BEGIN
        IF @change_type=N'损坏' THROW 52302,N'可售量不足。',1;
        THROW 52304,N'商品不存在。',1;
    END;
    DECLARE @new_reserved bigint=@reserved;
    IF @change_type=N'卖出' AND EXISTS(SELECT 1 FROM dbo.sale WHERE id=@source_id AND reservation_id IS NOT NULL)
        SET @new_reserved=CONVERT(bigint,@reserved)+@delta;
    DECLARE @new_stock bigint=CONVERT(bigint,@stock)+@delta;
    IF @new_reserved<0 OR @new_stock<@new_reserved THROW 52302,N'可售量不足。',1;
    IF @new_stock>2147483647 THROW 52301,N'调整后库存超出支持范围。',1;
    UPDATE dbo.goods SET stock_total=@new_stock,reserved_qty=@new_reserved WHERE id=@goods_id;
    INSERT dbo.stock_movement(goods_id,change_type,stock_before,stock_after,quantity,note,changed_by,changed_at,
        request_id,sale_id,return_item_id,prediction_run_id)
    VALUES(@goods_id,@change_type,@stock,@new_stock,@delta,@reason,@employee_phone,COALESCE(@changed_at,SYSDATETIME()),
           CASE WHEN @change_type=N'购入' AND @source_id IS NOT NULL THEN @source_id END,
           CASE WHEN @change_type=N'卖出' THEN @source_id END,
           CASE WHEN @change_type=N'退货' THEN @source_id END,
           CASE WHEN @change_type=N'购入' THEN @prediction_run_id END);
END;
GO

CREATE OR ALTER PROCEDURE api.usp_restock_from_prediction
    @employee_phone varchar(11),
    @session_version int,
    @prediction_date date,
    @adjustments nvarchar(max)=NULL
AS
BEGIN
    SET NOCOUNT ON;
    SET XACT_ABORT ON;
    SET ANSI_NULLS ON;
    SET QUOTED_IDENTIFIER ON;
    SET ANSI_PADDING ON;
    SET ANSI_WARNINGS ON;
    SET CONCAT_NULL_YIELDS_NULL ON;
    SET ARITHABORT ON;
    SET NUMERIC_ROUNDABORT OFF;
    EXEC api.usp_require_employee @employee_phone,@session_version,N'库管';
    IF @prediction_date IS NULL
        THROW 53401,N'请提供有效的预测日期。',1;
    DECLARE @run_id bigint;
    SELECT @run_id=v.run_id FROM week17.fn_latest_valid_run(@prediction_date) v;
    IF @run_id IS NULL
        THROW 53401,N'指定预测日期没有有效的预测批次。',1;

    DECLARE @items TABLE(
        goods_id bigint NOT NULL PRIMARY KEY,
        actual_units int NULL,
        reason nvarchar(200) NULL
    );
    IF @adjustments IS NOT NULL
    BEGIN
        IF ISJSON(@adjustments)<>1 OR LEFT(LTRIM(@adjustments),1)<>N'[' OR DATALENGTH(@adjustments)>16000
            THROW 53402,N'补货调整明细必须为 JSON 数组。',1;
        IF EXISTS (
            SELECT 1 FROM OPENJSON(@adjustments) j
            WHERE j.type<>5
               OR EXISTS (SELECT 1 FROM OPENJSON(j.value) f
                          WHERE f.[key] NOT IN (N'goods_id',N'actual_units',N'reason'))
               OR (SELECT COUNT(*) FROM OPENJSON(j.value) f
                   WHERE f.[key]=N'goods_id' AND f.type=2
                     AND f.value NOT LIKE N'%[^0-9]%' AND TRY_CONVERT(bigint,f.value)>0)<>1
               OR (SELECT COUNT(*) FROM OPENJSON(j.value) f WHERE f.[key]=N'actual_units')>1
               OR (SELECT COUNT(*) FROM OPENJSON(j.value) f WHERE f.[key]=N'reason')>1
               OR EXISTS (
                   SELECT 1 FROM OPENJSON(j.value) f
                   WHERE f.[key]=N'actual_units'
                     AND (f.type<>2 OR f.value LIKE N'%[^0-9]%'
                          OR TRY_CONVERT(bigint,f.value)>2147483647))
               OR EXISTS (
                   SELECT 1 FROM OPENJSON(j.value) f
                   WHERE f.[key]=N'reason'
                     AND (f.type<>1 OR LEN(ISNULL(f.value,N''))>200))
        )
            THROW 53402,N'补货调整明细格式或数量无效。',1;
        IF EXISTS (
            SELECT 1 FROM OPENJSON(@adjustments) WITH(goods_id bigint '$.goods_id')
            GROUP BY goods_id HAVING COUNT(*)>1
        )
            THROW 53402,N'同一商品不可在调整明细中重复列出。',1;
        INSERT @items(goods_id,actual_units,reason)
        SELECT goods_id,actual_units,reason
        FROM OPENJSON(@adjustments) WITH(
            goods_id bigint '$.goods_id',
            actual_units int '$.actual_units',
            reason nvarchar(200) '$.reason'
        );
        IF EXISTS (
            SELECT 1 FROM @items i
            WHERE NOT EXISTS (
                SELECT 1 FROM week16.prediction_result pr
                WHERE pr.run_id=@run_id AND pr.goods_id=i.goods_id
            )
        )
            THROW 53402,N'调整明细包含不属于当前预测批次的商品。',1;
        IF EXISTS (
            SELECT 1 FROM @items i
            JOIN week16.prediction_result pr ON pr.run_id=@run_id AND pr.goods_id=i.goods_id
            WHERE i.actual_units IS NOT NULL AND pr.suggested_units=0 AND i.actual_units>0
        )
            THROW 53403,N'建议补货量为 0 时不能指定正的调整数量。',1;
        IF EXISTS (
            SELECT 1 FROM @items i
            JOIN week16.prediction_result pr ON pr.run_id=@run_id AND pr.goods_id=i.goods_id
            WHERE i.actual_units IS NOT NULL AND i.actual_units<>pr.suggested_units
              AND (i.reason IS NULL OR LEN(LTRIM(RTRIM(i.reason)))=0)
        )
            THROW 53403,N'实际补货量与建议量不同时必须填写原因。',1;
    END;

    DECLARE @summary TABLE(
        goods_id bigint NOT NULL,
        suggested_units int NOT NULL,
        actual_units int NULL,
        status nvarchar(10) NOT NULL,
        stock_before int NULL,
        stock_after int NULL,
        reason nvarchar(200) NULL
    );
    DECLARE @goods_id bigint,@suggested_units int,@input_actual int,@reason nvarchar(200);
    DECLARE @actual_units int,@stock_before int,@stock_after int,@row_status nvarchar(10);
    DECLARE @fail_goods bigint=NULL,@fail_suggested int=NULL,@fail_actual int=NULL,@fail_reason nvarchar(200)=NULL;
    DECLARE restock_cursor CURSOR LOCAL FAST_FORWARD FOR
        SELECT pr.goods_id,pr.suggested_units,i.actual_units,i.reason
        FROM week16.prediction_result pr
        LEFT JOIN @items i ON i.goods_id=pr.goods_id
        WHERE pr.run_id=@run_id
        ORDER BY pr.goods_id;

    BEGIN TRY
        BEGIN TRANSACTION;
        OPEN restock_cursor;
        FETCH NEXT FROM restock_cursor INTO @goods_id,@suggested_units,@input_actual,@reason;
        WHILE @@FETCH_STATUS=0
        BEGIN
            SET @stock_before=NULL;
            SET @stock_after=NULL;
            SET @actual_units=NULL;
            SET @row_status=NULL;
            SET @fail_goods=@goods_id;
            SET @fail_suggested=@suggested_units;
            SET @fail_actual=CASE WHEN @suggested_units=0 THEN 0
                                  ELSE COALESCE(@input_actual,@suggested_units) END;
            SET @fail_reason=@reason;
            IF EXISTS (
                SELECT 1 FROM week17.restock_feedback
                WHERE run_id=@run_id AND goods_id=@goods_id AND status IN (N'成功',N'无需补货')
            )
                THROW 53404,N'该预测批次的该商品已有成功或无需补货反馈，不能重复补货。',1;
            IF @suggested_units=0
            BEGIN
                SELECT @stock_before=stock_total FROM dbo.goods WITH(HOLDLOCK) WHERE id=@goods_id;
                IF @stock_before IS NOT NULL SET @stock_after=@stock_before;
                SET @actual_units=0;
                SET @row_status=N'无需补货';
                INSERT week17.restock_feedback(run_id,goods_id,suggested_units,actual_units,stock_before,stock_after,
                    status,reason,failure_reason,handled_by)
                VALUES(@run_id,@goods_id,@suggested_units,0,@stock_before,@stock_after,
                    N'无需补货',NULL,NULL,@employee_phone);
            END
            ELSE
            BEGIN
                SET @actual_units=COALESCE(@input_actual,@suggested_units);
                SELECT @stock_before=stock_total FROM dbo.goods WITH(UPDLOCK,HOLDLOCK) WHERE id=@goods_id;
                IF @stock_before IS NULL
                    THROW 53405,N'补货商品不存在。',1;
                IF @actual_units>0
                BEGIN
                    EXEC api.usp_adjust_stock @goods_id,@actual_units,N'购入',@employee_phone,@session_version,
                        @source_id=NULL,@reason=@reason,@prediction_run_id=@run_id;
                    SET @stock_after=@stock_before+@actual_units;
                END
                ELSE
                    SET @stock_after=@stock_before;
                SET @row_status=N'成功';
                INSERT week17.restock_feedback(run_id,goods_id,suggested_units,actual_units,stock_before,stock_after,
                    status,reason,failure_reason,handled_by)
                VALUES(@run_id,@goods_id,@suggested_units,@actual_units,@stock_before,@stock_after,
                    N'成功',@reason,NULL,@employee_phone);
            END;
            INSERT @summary(goods_id,suggested_units,actual_units,status,stock_before,stock_after,reason)
            VALUES(@goods_id,@suggested_units,@actual_units,@row_status,@stock_before,@stock_after,@reason);
            FETCH NEXT FROM restock_cursor INTO @goods_id,@suggested_units,@input_actual,@reason;
        END;
        CLOSE restock_cursor;
        DEALLOCATE restock_cursor;
        COMMIT TRANSACTION;
    END TRY
    BEGIN CATCH
        DECLARE @err nvarchar(4000)=ERROR_MESSAGE();
        IF CURSOR_STATUS(N'local',N'restock_cursor')=1 CLOSE restock_cursor;
        IF CURSOR_STATUS(N'local',N'restock_cursor')>=-1 DEALLOCATE restock_cursor;
        IF XACT_STATE()<>0 OR @@TRANCOUNT>0 ROLLBACK TRANSACTION;
        IF @fail_goods IS NOT NULL
        BEGIN
            BEGIN TRY
                INSERT week17.restock_feedback(run_id,goods_id,suggested_units,actual_units,stock_before,stock_after,
                    status,reason,failure_reason,handled_by)
                VALUES(@run_id,@fail_goods,@fail_suggested,@fail_actual,NULL,NULL,
                    N'失败',@fail_reason,LEFT(@err,400),@employee_phone);
            END TRY
            BEGIN CATCH
                -- 独立失败反馈写入异常时不覆盖原始错误；原始错误继续抛出。
            END CATCH;
        END;
        THROW;
    END CATCH;

    SELECT @run_id AS run_id,@prediction_date AS prediction_date,goods_id,suggested_units,actual_units,
           status,stock_before,stock_after,reason
    FROM @summary ORDER BY goods_id;
END;
GO
GRANT EXECUTE ON OBJECT::api.usp_restock_from_prediction TO bookstore_app_inventory;
GO
PRINT N'week17/procedure.sql PASS';
GO
