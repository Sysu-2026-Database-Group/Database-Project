-- STEP A1
BEGIN TRANSACTION;
UPDATE dbo.week13_stock WITH (ROWLOCK) SET quantity=quantity+5 WHERE product='P';
UPDATE dbo.week13_document SET completed=1 WHERE document='R';

-- STEP A2
ROLLBACK;
