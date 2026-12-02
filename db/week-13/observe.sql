-- In an observer window, supply the two SPIDs before running this query:
-- DECLARE @a int=..., @b int=...;
SELECT session_id, blocking_session_id, wait_type, wait_resource
FROM sys.dm_exec_requests
WHERE session_id IN (@a,@b) AND blocking_session_id IN (@a,@b)
ORDER BY session_id;
SELECT l.request_session_id, l.resource_type, l.request_mode, l.request_status,
    OBJECT_NAME(p.object_id,DB_ID()) AS locked_table, RTRIM(l.resource_description) AS resource_description
FROM sys.dm_tran_locks l
LEFT JOIN sys.partitions p ON p.hobt_id=l.resource_associated_entity_id
WHERE l.resource_database_id=DB_ID() AND l.request_session_id IN (@a,@b)
  AND p.object_id=OBJECT_ID(N'dbo.week13_stock')
ORDER BY l.request_session_id,l.request_status,l.resource_description;
