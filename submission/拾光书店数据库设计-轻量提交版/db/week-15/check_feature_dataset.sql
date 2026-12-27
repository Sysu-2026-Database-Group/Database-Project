SET NOCOUNT ON;

DECLARE @dataset_id VARCHAR(40) = 'week15-sales-v1';
DECLARE @start_date DATE,
        @end_date DATE,
        @train_end_date DATE,
        @product_count INT,
        @expected_rows INT;

SELECT
    @start_date = start_date,
    @end_date = end_date,
    @train_end_date = train_end_date,
    @product_count = product_count,
    @expected_rows = expected_rows
FROM week15.dataset_manifest
WHERE dataset_id = @dataset_id;

IF @start_date IS NULL
    THROW 51601, N'找不到 week15-sales-v1 的清单。', 1;

DECLARE @check_results TABLE (
    check_name NVARCHAR(100) NOT NULL,
    actual_value DECIMAL(20,2) NOT NULL,
    expected_value DECIMAL(20,2) NOT NULL,
    result VARCHAR(4) NOT NULL
);

;WITH checks AS (
    SELECT
        N'row_count' AS check_name,
        CAST(COUNT(*) AS INT) AS actual_value,
        @expected_rows AS expected_value
    FROM week15.feature_dataset
    WHERE dataset_id = @dataset_id

    UNION ALL

    SELECT
        N'unique_product_date',
        CAST(COUNT(*) AS INT),
        CAST(COUNT(DISTINCT CONCAT(goods_id, '|', sales_date)) AS INT)
    FROM week15.feature_dataset
    WHERE dataset_id = @dataset_id

    UNION ALL

    SELECT
        N'net_units_equation',
        COUNT(CASE WHEN net_units = gross_units - return_units THEN 1 END),
        COUNT(*)
    FROM week15.feature_dataset
    WHERE dataset_id = @dataset_id

    UNION ALL

    SELECT
        N'required_fields_not_null',
        COUNT(CASE
            WHEN gross_units IS NOT NULL
             AND return_units IS NOT NULL
             AND net_units IS NOT NULL
             AND sale_count IS NOT NULL
             AND closing_stock IS NOT NULL
             AND split IS NOT NULL
            THEN 1
        END),
        COUNT(*)
    FROM week15.feature_dataset
    WHERE dataset_id = @dataset_id

    UNION ALL

    SELECT
        N'no_transaction_days_are_zero',
        COUNT(CASE WHEN gross_units = 0 AND return_units = 0 AND net_units = 0 THEN 1 END),
        COUNT(CASE WHEN gross_units = 0 AND return_units = 0 THEN 1 END)
    FROM week15.feature_dataset
    WHERE dataset_id = @dataset_id

    UNION ALL

    SELECT
        N'train_rows',
        COUNT(*),
        @product_count * (DATEDIFF(day, @start_date, @train_end_date) + 1)
    FROM week15.feature_dataset
    WHERE dataset_id = @dataset_id AND split = 'train'

    UNION ALL

    SELECT
        N'test_rows',
        COUNT(*),
        @product_count * (DATEDIFF(day, @train_end_date, @end_date))
    FROM week15.feature_dataset
    WHERE dataset_id = @dataset_id AND split = 'test'

    UNION ALL

    SELECT
        N'split_matches_target_date',
        COUNT(CASE
            WHEN (sales_date <= @train_end_date AND split = 'train')
              OR (sales_date > @train_end_date AND split = 'test')
            THEN 1
        END),
        COUNT(*)
    FROM week15.feature_dataset
    WHERE dataset_id = @dataset_id

    UNION ALL

    SELECT
        N'gross_matches_sale_items',
        COALESCE((
            SELECT SUM(f.gross_units)
            FROM week15.feature_dataset AS f
            WHERE f.dataset_id = @dataset_id
        ), 0),
        COALESCE((
            SELECT SUM(si.quantity)
            FROM week15.sale AS s
            JOIN week15.sale_item AS si ON si.sale_id = s.id
            WHERE s.sold_at >= CAST(@start_date AS DATETIME2(0))
              AND s.sold_at < CAST(DATEADD(day, 1, @end_date) AS DATETIME2(0))
        ), 0)

    UNION ALL

    SELECT
        N'returns_match_return_items',
        COALESCE((
            SELECT SUM(f.return_units)
            FROM week15.feature_dataset AS f
            WHERE f.dataset_id = @dataset_id
        ), 0),
        COALESCE((
            SELECT SUM(ri.quantity)
            FROM week15.goods_return AS r
            JOIN week15.goods_return_item AS ri ON ri.return_id = r.id
            WHERE r.handled_at >= CAST(@start_date AS DATETIME2(0))
              AND r.handled_at < CAST(DATEADD(day, 1, @end_date) AS DATETIME2(0))
        ), 0)

    UNION ALL

    SELECT
        N'inventory_snapshots_match_rows',
        (SELECT COUNT(*) FROM week15.inventory_snapshot
         WHERE snapshot_date BETWEEN @start_date AND @end_date),
        @expected_rows

    UNION ALL

    SELECT
        N'calendar_has_workday_weekend_and_holiday',
        (SELECT COUNT(DISTINCT day_type) FROM week15.calendar_day
         WHERE calendar_date BETWEEN @start_date AND @end_date),
        3
)
INSERT INTO @check_results (
    check_name,
    actual_value,
    expected_value,
    result
)
SELECT
    check_name,
    CAST(actual_value AS DECIMAL(20,2)),
    CAST(expected_value AS DECIMAL(20,2)),
    CASE WHEN actual_value = expected_value THEN 'PASS' ELSE 'FAIL' END
FROM checks;

SELECT
    check_name,
    actual_value,
    expected_value,
    result
FROM @check_results
ORDER BY CASE result WHEN 'FAIL' THEN 0 ELSE 1 END, check_name;

IF EXISTS (
    SELECT
        f.goods_id
    FROM week15.feature_dataset AS f
    WHERE f.dataset_id = @dataset_id
    GROUP BY f.goods_id
    HAVING
        COUNT(*) <> DATEDIFF(day, @start_date, @end_date) + 1
        OR MIN(f.sales_date) <> @start_date
        OR MAX(f.sales_date) <> @end_date
)
    THROW 51602, N'存在商品未完整覆盖连续日期。', 1;

IF EXISTS (
    SELECT 1
    FROM @check_results
    WHERE result = 'FAIL'
)
    THROW 51603, N'特征数据集至少一项检查失败，请查看上方 FAIL 行。', 1;
