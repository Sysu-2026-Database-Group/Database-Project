-- STEP A1
BEGIN TRANSACTION;
UPDATE dbo.week13_stock WITH (ROWLOCK) SET quantity=quantity-2 WHERE product='P';

-- STEP A2
UPDATE dbo.week13_stock WITH (ROWLOCK) SET quantity=quantity-1 WHERE product='Q';
UPDATE dbo.week13_document SET completed=1 WHERE document='S';
COMMIT;
