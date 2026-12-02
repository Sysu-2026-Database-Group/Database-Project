-- STEP A1
BEGIN TRANSACTION;
UPDATE dbo.week13_stock WITH (ROWLOCK) SET quantity=quantity-2 WHERE product='P';
SELECT quantity FROM dbo.week13_stock WHERE product='P';

-- STEP A2_COMMIT
UPDATE dbo.week13_document SET completed=1 WHERE document='S';
COMMIT;

-- STEP A2_ROLLBACK
ROLLBACK;
