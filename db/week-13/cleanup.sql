SET NOCOUNT ON;
IF @@TRANCOUNT<>0 THROW 53301,N'Close both session transactions before cleanup.',1;
IF DB_NAME() NOT LIKE N'ShiguangBookstoreWeek7AuthTests%'
   AND DB_NAME() NOT LIKE N'ShiguangBookstoreWeek13Lab%'
    THROW 53300,N'Week 13 requires a dedicated test database.',1;
SET XACT_ABORT ON;
BEGIN TRANSACTION;
DROP TABLE dbo.week13_document, dbo.week13_stock;
COMMIT;
