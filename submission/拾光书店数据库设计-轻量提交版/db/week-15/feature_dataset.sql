SET NOCOUNT ON;
GO

CREATE OR ALTER PROCEDURE week15.usp_build_feature_dataset
    @dataset_id VARCHAR(40)
AS
BEGIN
    SET NOCOUNT ON;
    SET XACT_ABORT ON;

    DECLARE @start_date DATE,
            @end_date DATE,
            @train_end_date DATE;

    SELECT
        @start_date = start_date,
        @end_date = end_date,
        @train_end_date = train_end_date
    FROM week15.dataset_manifest
    WHERE dataset_id = @dataset_id;

    IF @start_date IS NULL
        THROW 51501, N'dataset_manifest 中不存在指定数据集。', 1;

    BEGIN TRANSACTION;

    DELETE FROM week15.feature_dataset
    WHERE dataset_id = @dataset_id;

    ;WITH product_scope AS (
        SELECT g.id AS goods_id
        FROM week15.goods AS g
        WHERE g.on_shelf = 1
          AND g.launch_date <= @end_date
    ),
    date_product_skeleton AS (
        SELECT
            c.calendar_date AS sales_date,
            p.goods_id,
            c.day_of_week,
            c.day_type,
            c.is_weekend,
            c.is_holiday,
            c.holiday_name,
            c.is_makeup_workday
        FROM week15.calendar_day AS c
        CROSS JOIN product_scope AS p
        JOIN week15.goods AS g ON g.id = p.goods_id
        WHERE c.calendar_date >= @start_date
          AND c.calendar_date <= @end_date
          AND c.calendar_date >= g.launch_date
    ),
    sale_daily AS (
        SELECT
            CAST(s.sold_at AS DATE) AS sales_date,
            si.goods_id,
            SUM(si.quantity) AS gross_units,
            COUNT(DISTINCT s.id) AS sale_count
        FROM week15.sale AS s
        JOIN week15.sale_item AS si ON si.sale_id = s.id
        WHERE s.sold_at >= CAST(@start_date AS DATETIME2(0))
          AND s.sold_at < CAST(DATEADD(day, 1, @end_date) AS DATETIME2(0))
        GROUP BY CAST(s.sold_at AS DATE), si.goods_id
    ),
    return_daily AS (
        SELECT
            CAST(r.handled_at AS DATE) AS sales_date,
            si.goods_id,
            SUM(ri.quantity) AS return_units
        FROM week15.goods_return AS r
        JOIN week15.goods_return_item AS ri ON ri.return_id = r.id
        JOIN week15.sale_item AS si ON si.id = ri.sale_item_id
        WHERE r.handled_at >= CAST(@start_date AS DATETIME2(0))
          AND r.handled_at < CAST(DATEADD(day, 1, @end_date) AS DATETIME2(0))
        GROUP BY CAST(r.handled_at AS DATE), si.goods_id
    ),
    daily AS (
        SELECT
            @dataset_id AS dataset_id,
            sk.goods_id,
            sk.sales_date,
            COALESCE(sd.gross_units, 0) AS gross_units,
            COALESCE(rd.return_units, 0) AS return_units,
            COALESCE(sd.gross_units, 0) - COALESCE(rd.return_units, 0) AS net_units,
            COALESCE(sd.sale_count, 0) AS sale_count,
            sk.day_of_week,
            sk.day_type,
            sk.is_weekend,
            sk.is_holiday,
            sk.holiday_name,
            sk.is_makeup_workday,
            inv.closing_stock,
            inv.is_stockout,
            CAST(CASE WHEN sk.sales_date <= @train_end_date THEN 'train' ELSE 'test' END AS VARCHAR(5)) AS split
        FROM date_product_skeleton AS sk
        JOIN week15.inventory_snapshot AS inv
          ON inv.goods_id = sk.goods_id
         AND inv.snapshot_date = sk.sales_date
        LEFT JOIN sale_daily AS sd
          ON sd.goods_id = sk.goods_id
         AND sd.sales_date = sk.sales_date
        LEFT JOIN return_daily AS rd
          ON rd.goods_id = sk.goods_id
         AND rd.sales_date = sk.sales_date
    ),
    history_features AS (
        SELECT
            d.*,
            LAG(d.net_units, 1) OVER (
                PARTITION BY d.goods_id
                ORDER BY d.sales_date
            ) AS lag_1_net_units,
            CASE WHEN COUNT(*) OVER (
                PARTITION BY d.goods_id
                ORDER BY d.sales_date
                ROWS BETWEEN 7 PRECEDING AND 1 PRECEDING
            ) = 7 THEN AVG(CAST(d.net_units AS DECIMAL(12,4))) OVER (
                PARTITION BY d.goods_id
                ORDER BY d.sales_date
                ROWS BETWEEN 7 PRECEDING AND 1 PRECEDING
            ) END AS rolling_7_net_units,
            CASE WHEN COUNT(*) OVER (
                PARTITION BY d.goods_id
                ORDER BY d.sales_date
                ROWS BETWEEN 7 PRECEDING AND 1 PRECEDING
            ) = 7 THEN SUM(CAST(d.is_stockout AS INT)) OVER (
                PARTITION BY d.goods_id
                ORDER BY d.sales_date
                ROWS BETWEEN 7 PRECEDING AND 1 PRECEDING
            ) END AS rolling_7_stockout_days
        FROM daily AS d
    )
    INSERT INTO week15.feature_dataset (
        dataset_id,
        goods_id,
        sales_date,
        gross_units,
        return_units,
        net_units,
        sale_count,
        day_of_week,
        day_type,
        is_weekend,
        is_holiday,
        holiday_name,
        is_makeup_workday,
        closing_stock,
        is_stockout,
        lag_1_net_units,
        rolling_7_net_units,
        rolling_7_stockout_days,
        split
    )
    SELECT
        dataset_id,
        goods_id,
        sales_date,
        gross_units,
        return_units,
        net_units,
        sale_count,
        day_of_week,
        day_type,
        is_weekend,
        is_holiday,
        holiday_name,
        is_makeup_workday,
        closing_stock,
        is_stockout,
        lag_1_net_units,
        CAST(rolling_7_net_units AS DECIMAL(12,4)) AS rolling_7_net_units,
        CAST(rolling_7_stockout_days AS TINYINT) AS rolling_7_stockout_days,
        split
    FROM history_features;

    DECLARE @expected_rows INT = (
        SELECT expected_rows
        FROM week15.dataset_manifest
        WHERE dataset_id = @dataset_id
    );
    DECLARE @actual_rows INT = (
        SELECT COUNT(*)
        FROM week15.feature_dataset
        WHERE dataset_id = @dataset_id
    );

    IF @actual_rows <> @expected_rows
    BEGIN
        ROLLBACK TRANSACTION;
        THROW 51502, N'特征数据集行数与 manifests 中登记的商品数×日期数不一致。', 1;
    END;

    COMMIT TRANSACTION;
END;
GO
