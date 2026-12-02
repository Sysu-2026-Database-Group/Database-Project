-- STEP B1_REVERSE
SET DEADLOCK_PRIORITY LOW;
BEGIN TRANSACTION;
UPDATE dbo.week13_stock WITH (ROWLOCK) SET quantity=quantity+5 WHERE product='Q';

-- STEP B2_REVERSE
BEGIN TRY
    UPDATE dbo.week13_stock WITH (ROWLOCK) SET quantity=quantity+5 WHERE product='P';
    UPDATE dbo.week13_document SET completed=1 WHERE document='R';
    COMMIT;
    SELECT 0 AS error_number, @@TRANCOUNT AS open_transactions;
END TRY
BEGIN CATCH
    IF ERROR_NUMBER()<>1205 THROW;
    IF XACT_STATE()<>0 ROLLBACK;
    SELECT ERROR_NUMBER() AS error_number, @@TRANCOUNT AS open_transactions;
END CATCH;
SET DEADLOCK_PRIORITY NORMAL;

-- STEP B1_ORDERED
BEGIN TRANSACTION;
UPDATE dbo.week13_stock WITH (ROWLOCK) SET quantity=quantity+5 WHERE product='P';
UPDATE dbo.week13_stock WITH (ROWLOCK) SET quantity=quantity+5 WHERE product='Q';
UPDATE dbo.week13_document SET completed=1 WHERE document='R';
COMMIT;
