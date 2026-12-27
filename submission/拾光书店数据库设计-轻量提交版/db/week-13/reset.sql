SET NOCOUNT ON;
IF @@TRANCOUNT<>0 THROW 53301,N'Close the current transaction before reset.',1;
SET TRANSACTION ISOLATION LEVEL READ COMMITTED;
SET XACT_ABORT ON;
BEGIN TRANSACTION;
UPDATE dbo.week13_stock SET quantity=CASE product WHEN 'P' THEN 10 ELSE 8 END;
UPDATE dbo.week13_document SET completed=0;
COMMIT;
SELECT product,quantity FROM dbo.week13_stock ORDER BY product;
