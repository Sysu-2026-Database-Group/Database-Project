SET NOCOUNT ON;
SET XACT_ABORT ON;
IF DB_NAME() NOT LIKE N'ShiguangBookstoreWeek7AuthTests%'
   AND DB_NAME() NOT LIKE N'ShiguangBookstoreWeek13Lab%'
    THROW 53300,N'Week 13 requires a dedicated test database.',1;
IF OBJECT_ID(N'dbo.week13_stock',N'U') IS NOT NULL
    THROW 53300,N'Week 13 tables already exist. Use a fresh test database.',1;
BEGIN TRANSACTION;
CREATE TABLE dbo.week13_stock(
    product char(1) NOT NULL PRIMARY KEY,
    quantity int NOT NULL CHECK (quantity>=0)
);
CREATE TABLE dbo.week13_document(
    document char(1) NOT NULL PRIMARY KEY,
    completed bit NOT NULL
);
INSERT dbo.week13_stock VALUES ('P',10),('Q',8);
INSERT dbo.week13_document VALUES ('S',0),('R',0);
COMMIT;
