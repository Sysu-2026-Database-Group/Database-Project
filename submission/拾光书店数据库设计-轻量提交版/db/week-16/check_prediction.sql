SET NOCOUNT ON;
DECLARE @run_id bigint = NULL; -- 可指定成功批次，默认取最近一次成功运行
IF @run_id IS NULL
    SELECT TOP(1) @run_id=run_id FROM week16.prediction_run
    WHERE status='SUCCESS' ORDER BY finished_at DESC, run_id DESC;

SELECT r.run_id,r.started_at,r.prediction_date,r.status,COUNT(p.goods_id) AS result_count,
       r.dataset_id,r.failure_reason
FROM week16.prediction_run r LEFT JOIN week16.prediction_result p ON p.run_id=r.run_id
GROUP BY r.run_id,r.started_at,r.prediction_date,r.status,r.dataset_id,r.failure_reason
ORDER BY r.run_id;

IF NOT EXISTS (SELECT 1 FROM week16.prediction_run WHERE run_id=@run_id AND status='SUCCESS'
               AND dataset_id='week15-sales-v1' AND prediction_date='20261216')
    THROW 51601,'Missing successful prediction',1;
IF EXISTS (
    SELECT r.run_id FROM week16.prediction_run r
    LEFT JOIN week16.prediction_result p ON p.run_id=r.run_id
    GROUP BY r.run_id,r.status
    HAVING COUNT(p.goods_id) <> CASE WHEN r.status='SUCCESS' THEN 6 ELSE 0 END
) THROW 51602,'Unexpected result count',1;

SELECT p.goods_id,g.name,p.raw_prediction,p.prediction,p.forecast_units,p.avg_7,
       p.current_stock,p.safety_stock,p.suggested_units
FROM week16.prediction_result p JOIN week15.goods g ON g.id=p.goods_id
WHERE p.run_id=@run_id ORDER BY p.goods_id;

IF EXISTS (
    SELECT 1 FROM week16.prediction_result p
    JOIN week16.prediction_run r ON p.run_id=r.run_id
    LEFT JOIN week15.inventory_snapshot i ON i.goods_id=p.goods_id AND i.snapshot_date=p.stock_date
    OUTER APPLY (
        SELECT AVG(CAST(f.net_units AS decimal(12,4))) AS avg7, COUNT(*) AS n
        FROM week15.feature_dataset f WHERE f.dataset_id=r.dataset_id
          AND f.goods_id=p.goods_id AND f.sales_date>=DATEADD(day,-7,r.prediction_date)
          AND f.sales_date<r.prediction_date
    ) h
    WHERE r.status='SUCCESS' AND (
        p.stock_date<>DATEADD(day,-1,r.prediction_date) OR h.n<>7 OR i.closing_stock IS NULL OR i.closing_stock<>p.current_stock
        OR CAST(h.avg7 AS decimal(12,4))<>p.avg_7
        OR p.prediction<>CASE WHEN p.raw_prediction<0 THEN 0 ELSE p.raw_prediction END
        OR p.forecast_units<>CEILING(p.prediction)
        OR p.safety_stock<>CASE WHEN h.avg7<0 THEN 0 ELSE CEILING(h.avg7) END
        OR p.suggested_units<>CASE WHEN p.forecast_units+p.safety_stock>i.closing_stock
           THEN p.forecast_units+p.safety_stock-i.closing_stock ELSE 0 END)
) THROW 51603,'History or calculation mismatch',1;
IF NOT EXISTS (SELECT 1 FROM week16.prediction_calendar WHERE calendar_date='20261216')
    THROW 51604,'Missing prediction calendar',1;
SELECT calendar_date,is_weekend,is_holiday FROM week16.prediction_calendar
WHERE calendar_date='20261216';

-- Read-only teaching example. No inventory or prediction records are changed.
SELECT 'demo_only' AS scenario, raw_prediction, avg_7, current_stock,
       forecast_units, safety_stock,
       CASE WHEN forecast_units+safety_stock>current_stock
            THEN forecast_units+safety_stock-current_stock ELSE 0 END AS suggested_units
FROM (VALUES (5.2,3.4,7)) demo(raw_prediction,avg_7,current_stock)
CROSS APPLY (SELECT CEILING(raw_prediction),CEILING(avg_7)) units(forecast_units,safety_stock);
PRINT 'PASS: batch counts, source inventory, rolling average, rounding and replenishment';
