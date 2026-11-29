:On Error exit
USE [$(DatabaseName)];
GO
SET NOCOUNT ON;
SET XACT_ABORT ON;
IF DB_NAME() NOT LIKE N'ShiguangBookstoreWeek7%Tests%'
    THROW 53220,N'补货事务演示只允许在 Week7 隔离测试副本执行。',1;

DECLARE @employee_phone varchar(11)='13800000002',
    @session_version int=1,
    @request_key uniqueidentifier=NEWID(),
    @purchase_id bigint,
    @payload nvarchar(max);
DECLARE @purchase_list TABLE(result_json nvarchar(max));
DECLARE @purchase_detail TABLE(result_json nvarchar(max));
INSERT @purchase_list
EXEC api.usp_operation_read @employee_phone,@session_version,'purchases',NULL,1,100;
DECLARE @candidate_id bigint,@status nvarchar(20),@paid bit;
DECLARE purchase_cursor CURSOR LOCAL FAST_FORWARD FOR
    SELECT TRY_CONVERT(bigint,JSON_VALUE(record.value,'$.id'))
    FROM @purchase_list list
    CROSS APPLY OPENJSON(list.result_json,'$.records') record
    ORDER BY TRY_CONVERT(bigint,JSON_VALUE(record.value,'$.id'));
OPEN purchase_cursor;
FETCH NEXT FROM purchase_cursor INTO @candidate_id;
WHILE @@FETCH_STATUS=0 AND @purchase_id IS NULL
BEGIN
    DELETE @purchase_detail;
    INSERT @purchase_detail
    EXEC api.usp_operation_read @employee_phone,@session_version,'purchase',@candidate_id;
    SELECT @status=JSON_VALUE(result_json,'$.status'),
        @paid=CASE WHEN JSON_VALUE(result_json,'$.paid')='true' THEN 1 ELSE 0 END
    FROM @purchase_detail;
    IF @status=N'已审批' AND @paid=1 SET @purchase_id=@candidate_id;
    FETCH NEXT FROM purchase_cursor INTO @candidate_id;
END;
CLOSE purchase_cursor;
DEALLOCATE purchase_cursor;
IF @purchase_id IS NULL
    THROW 53221,N'需先准备一张已审批且已付款的采购单，再运行入库事务演示。',1;
SELECT @payload=(SELECT @purchase_id AS id FOR JSON PATH,WITHOUT_ARRAY_WRAPPER);

SELECT N'W12-R01 input' AS step,@employee_phone AS employee_phone,@session_version AS session_version,
    @purchase_id AS purchase_id,@request_key AS request_key,@payload AS payload;
EXEC api.usp_operation_write @employee_phone,@session_version,'receive',@request_key,@payload,NULL;
EXEC api.usp_operation_write @employee_phone,@session_version,'receive',@request_key,@payload,NULL;

SELECT N'W12-R01 commit/idempotent replay PASS' AS result;
GO
