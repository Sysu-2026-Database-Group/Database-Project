SET NOCOUNT ON;
SET XACT_ABORT ON;
SET LOCK_TIMEOUT 15000;
SET TRANSACTION ISOLATION LEVEL READ COMMITTED;
SELECT @@SPID AS session_id, CONVERT(varchar(30),SERVERPROPERTY('ProductVersion')) AS engine,
    CONVERT(nvarchar(128),SERVERPROPERTY('Edition')) AS edition,
    d.is_read_committed_snapshot_on AS rcsi, s.transaction_isolation_level AS isolation_level
FROM sys.databases d CROSS JOIN sys.dm_exec_sessions s
WHERE d.database_id=DB_ID() AND s.session_id=@@SPID;
