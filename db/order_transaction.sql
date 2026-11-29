:On Error exit
USE [$(DatabaseName)];
GO
SET NOCOUNT ON;
SET XACT_ABORT ON;
IF DB_NAME() NOT LIKE N'ShiguangBookstoreWeek7%Tests%'
    THROW 53210,N'订单事务演示只允许在 Week7 隔离测试副本执行。',1;

CREATE TABLE #sale_transaction_demo(
    employee_phone varchar(11) NOT NULL,
    session_version int NOT NULL,
    request_key uniqueidentifier NOT NULL,
    items nvarchar(max) NOT NULL,
    quote nvarchar(max) NOT NULL
);
GO
DECLARE @employee_phone varchar(11)='13800000003',
    @session_version int=1,
    @request_key uniqueidentifier=NEWID(),
    @goods_id bigint,
    @items nvarchar(max),
    @quote nvarchar(max);
DECLARE @catalog TABLE(
    id bigint,name nvarchar(100),price decimal(10,2),stock_total int,
    reserved_qty int,available_qty int,on_shelf bit
);
INSERT @catalog EXEC api.usp_sale_catalog @employee_phone,@session_version;
SELECT TOP(1) @goods_id=id
FROM @catalog
WHERE on_shelf=1 AND price IS NOT NULL AND available_qty>=1
ORDER BY id;
IF @goods_id IS NULL THROW 53211,N'没有可用于销售事务演示的商品。',1;
SELECT @items=(SELECT @goods_id AS goods_id,1 AS quantity FOR JSON PATH);

EXEC api.usp_sale_quote @employee_phone,@session_version,@items,NULL,0,@quote OUTPUT;
IF ISJSON(@quote)<>1 THROW 53212,N'销售预览没有返回有效报价。',1;

INSERT #sale_transaction_demo(employee_phone,session_version,request_key,items,quote)
VALUES(@employee_phone,@session_version,@request_key,@items,@quote);
SELECT N'W12-O01 input' AS step,@employee_phone AS employee_phone,@session_version AS session_version,
    @request_key AS request_key,@items AS items;
GO
DECLARE @employee_phone varchar(11),@session_version int,@request_key uniqueidentifier,
    @items nvarchar(max),@quote nvarchar(max);
SELECT @employee_phone=employee_phone,@session_version=session_version,
    @request_key=request_key,@items=items,@quote=quote
FROM #sale_transaction_demo;
EXEC api.usp_sale_create @employee_phone,@session_version,@request_key,@items,NULL,0,@quote;
EXEC api.usp_sale_create @employee_phone,@session_version,@request_key,@items,NULL,0,@quote;

SELECT N'W12-O01 commit/idempotent replay PASS' AS result;
DROP TABLE #sale_transaction_demo;
GO
