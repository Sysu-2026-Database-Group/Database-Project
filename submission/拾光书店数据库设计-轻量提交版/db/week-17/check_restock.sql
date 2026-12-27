:On Error exit
-- 第 17 周独立验收 SQL：只读核对选定批次、反馈、库存与流水。
-- 运行前须已执行一次 api.usp_restock_from_prediction；可在顶部修改 @prediction_date。
USE [$(DatabaseName)];
GO
SET NOCOUNT ON;
SET XACT_ABORT ON;
SET ANSI_NULLS ON;
SET QUOTED_IDENTIFIER ON;
IF DB_NAME() NOT LIKE N'ShiguangBookstoreWeek7%'
    THROW 53490, N'check_restock.sql 只允许在 Week7 验收副本执行。', 1;

DECLARE @prediction_date date = '2026-12-16';
DECLARE @check TABLE(seq int IDENTITY(1,1) PRIMARY KEY,name nvarchar(80) NOT NULL,passed bit NOT NULL,detail nvarchar(400) NULL);
DECLARE @goods_count int=(SELECT COUNT(*) FROM week15.goods);

-- 不调用 week17.fn_latest_valid_run，独立复算最近有效批次。
DECLARE @indep_run_id bigint=(
    SELECT TOP (1) r.run_id
    FROM week16.prediction_run r
    WHERE r.status='SUCCESS' AND r.finished_at IS NOT NULL AND r.prediction_date=@prediction_date
      AND (SELECT COUNT(*) FROM week16.prediction_result pr WHERE pr.run_id=r.run_id)=@goods_count
      AND NOT EXISTS (
          SELECT 1 FROM week16.prediction_result pr
          WHERE pr.run_id=r.run_id
            AND NOT EXISTS (SELECT 1 FROM week15.goods g WHERE g.id=pr.goods_id)
      )
    ORDER BY r.finished_at DESC, r.run_id DESC
);
DECLARE @fn_run_id bigint=(SELECT run_id FROM week17.fn_latest_valid_run(@prediction_date));
DECLARE @run_id bigint=ISNULL(@indep_run_id,-1);

INSERT @check(name,passed,detail)
VALUES(N'有效批次独立复算与函数结果一致',
       CASE WHEN @indep_run_id IS NOT NULL AND @indep_run_id=@fn_run_id THEN 1 ELSE 0 END,
       CONCAT(N'indep=',ISNULL(CONVERT(nvarchar(20),@indep_run_id),N'NULL'),
              N', fn=',ISNULL(CONVERT(nvarchar(20),@fn_run_id),N'NULL'),
              N', goods_count=',@goods_count));
INSERT @check(name,passed,detail)
VALUES(N'选中批次为指定预测日的 SUCCESS 批次',
       CASE WHEN EXISTS(SELECT 1 FROM week16.prediction_run
                        WHERE run_id=@run_id AND status='SUCCESS'
                          AND prediction_date=@prediction_date AND finished_at IS NOT NULL)
            THEN 1 ELSE 0 END,
       CONCAT(N'run_id=',@run_id,N', prediction_date=',CONVERT(nvarchar(20),@prediction_date)));
INSERT @check(name,passed,detail)
SELECT N'选中批次结果恰好覆盖 week15.goods',
       CASE WHEN (SELECT COUNT(*) FROM week16.prediction_result WHERE run_id=@run_id)=@goods_count
             AND NOT EXISTS (SELECT 1 FROM week16.prediction_result pr
                             WHERE pr.run_id=@run_id
                               AND NOT EXISTS (SELECT 1 FROM week15.goods g WHERE g.id=pr.goods_id))
            THEN 1 ELSE 0 END,
       CONCAT(N'result_rows=',(SELECT COUNT(*) FROM week16.prediction_result WHERE run_id=@run_id));
INSERT @check(name,passed,detail)
SELECT N'每个商品有且仅有一条成功/无需补货反馈',
       CASE WHEN COUNT(*)=@goods_count AND COUNT(DISTINCT goods_id)=@goods_count THEN 1 ELSE 0 END,
       CONCAT(N'handled_rows=',COUNT(*))
FROM week17.restock_feedback
WHERE run_id=@run_id AND status IN (N'成功',N'无需补货');
INSERT @check(name,passed,detail)
SELECT N'反馈建议量与预测结果一致且状态匹配建议量',
       CASE WHEN COUNT(*)=0 THEN 1 ELSE 0 END,
       CONCAT(N'mismatch_rows=',COUNT(*))
FROM week17.restock_feedback f
JOIN week16.prediction_result pr ON pr.run_id=f.run_id AND pr.goods_id=f.goods_id
WHERE f.run_id=@run_id AND f.status IN (N'成功',N'无需补货')
  AND (f.suggested_units<>pr.suggested_units
       OR (pr.suggested_units=0 AND (f.status<>N'无需补货' OR f.actual_units<>0))
       OR (pr.suggested_units>0 AND f.status<>N'成功'));
INSERT @check(name,passed,detail)
SELECT N'商品当前库存等于预测 current_stock 加预测购入流水之和',
       CASE WHEN COUNT(*)=0 THEN 1 ELSE 0 END,
       CONCAT(N'mismatch_rows=',COUNT(*))
FROM dbo.goods g
JOIN week16.prediction_result pr ON pr.run_id=@run_id AND pr.goods_id=g.id
WHERE g.stock_total<>pr.current_stock
    +ISNULL((SELECT SUM(CONVERT(bigint,m.quantity)) FROM dbo.stock_movement m
             WHERE m.prediction_run_id=@run_id AND m.goods_id=g.id AND m.change_type=N'购入'),0);
INSERT @check(name,passed,detail)
SELECT N'预测流水均为购入且无其他来源列',
       CASE WHEN COUNT(*)=0 THEN 1 ELSE 0 END,
       CONCAT(N'invalid_rows=',COUNT(*))
FROM dbo.stock_movement m
WHERE m.prediction_run_id=@run_id
  AND (m.change_type<>N'购入' OR m.request_id IS NOT NULL OR m.sale_id IS NOT NULL OR m.return_item_id IS NOT NULL);
INSERT @check(name,passed,detail)
SELECT N'成功反馈与预测购入流水一一对应',
       CASE WHEN COUNT(*)=0 THEN 1 ELSE 0 END,
       CONCAT(N'mismatch_rows=',COUNT(*))
FROM week17.restock_feedback f
LEFT JOIN dbo.stock_movement m
       ON m.prediction_run_id=@run_id AND m.goods_id=f.goods_id AND m.change_type=N'购入'
WHERE f.run_id=@run_id AND f.status=N'成功'
  AND (
      (f.actual_units>0 AND (m.id IS NULL OR m.quantity<>f.actual_units
          OR m.stock_before<>f.stock_before OR m.stock_after<>f.stock_after))
      OR (f.actual_units=0 AND m.id IS NOT NULL)
  );
INSERT @check(name,passed,detail)
SELECT N'不存在无反馈对应的预测流水',
       CASE WHEN COUNT(*)=0 THEN 1 ELSE 0 END,
       CONCAT(N'orphan_rows=',COUNT(*))
FROM dbo.stock_movement m
WHERE m.prediction_run_id=@run_id
  AND NOT EXISTS (
      SELECT 1 FROM week17.restock_feedback f
      WHERE f.run_id=@run_id AND f.goods_id=m.goods_id AND f.status=N'成功'
  );

SELECT seq,name,passed,detail FROM @check ORDER BY seq;
IF EXISTS (SELECT 1 FROM @check WHERE passed=0)
BEGIN
    DECLARE @failed int=(SELECT COUNT(*) FROM @check WHERE passed=0);
    DECLARE @message nvarchar(2048)=CONCAT(N'check_restock.sql 存在未通过项：',@failed);
    THROW 53490,@message,1;
END;
SELECT N'week17 反馈总览（验收批次）' AS section;
SELECT goods_id,suggested_units,actual_units,stock_before,stock_after,status,reason
FROM week17.restock_feedback WHERE run_id=@run_id ORDER BY goods_id;
SELECT N'状态计数' AS section,status,COUNT(*) AS rows
FROM week17.restock_feedback GROUP BY status ORDER BY status;
PRINT N'check_restock.sql PASS';
GO
