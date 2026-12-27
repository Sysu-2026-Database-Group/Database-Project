:On Error exit
USE [$(DatabaseName)];
GO
SET NOCOUNT ON;

-- A small teaching hierarchy, separate from the store's flat goods categories.
CREATE TABLE #category (
    category_id bigint NOT NULL PRIMARY KEY,
    parent_id bigint NULL,
    category_name nvarchar(40) NOT NULL
);
INSERT #category(category_id,parent_id,category_name) VALUES
    (1,NULL,N'图书'),
    (2,1,N'文学'),
    (3,1,N'计算机'),
    (4,2,N'中国文学'),
    (5,3,N'数据库'),
    (6,5,N'SQL Server');

DECLARE @requested TABLE(root_id bigint PRIMARY KEY);
INSERT @requested(root_id) VALUES(1),(2),(4),(999);
DECLARE @actual TABLE(
    root_id bigint NOT NULL,
    category_id bigint NOT NULL,
    parent_id bigint NOT NULL,
    level int NOT NULL,
    path nvarchar(4000) NOT NULL,
    PRIMARY KEY(root_id,category_id)
);

;WITH category_tree AS (
    SELECT requested.root_id,category.category_id,category.parent_id,CONVERT(int,0) AS level,
        CONVERT(nvarchar(4000),CONCAT(N'/',category.category_id,N'/')) AS path
    FROM @requested requested
    JOIN #category category ON category.category_id=requested.root_id

    UNION ALL

    SELECT tree.root_id,child.category_id,child.parent_id,tree.level+1,
        CONVERT(nvarchar(4000),CONCAT(tree.path,child.category_id,N'/'))
    FROM category_tree tree
    JOIN #category child ON child.parent_id=tree.category_id
    WHERE tree.level<100
      AND CHARINDEX(CONCAT(N'/',child.category_id,N'/'),tree.path)=0
)
INSERT @actual(root_id,category_id,parent_id,level,path)
SELECT root_id,category_id,parent_id,level,path
FROM category_tree
WHERE level>0
OPTION(MAXRECURSION 100);

DECLARE @expected TABLE(
    root_id bigint NOT NULL,
    category_id bigint NOT NULL,
    parent_id bigint NOT NULL,
    level int NOT NULL,
    path nvarchar(4000) NOT NULL,
    PRIMARY KEY(root_id,category_id)
);
INSERT @expected(root_id,category_id,parent_id,level,path) VALUES
    (1,2,1,1,N'/1/2/'),
    (1,3,1,1,N'/1/3/'),
    (1,4,2,2,N'/1/2/4/'),
    (1,5,3,2,N'/1/3/5/'),
    (1,6,5,3,N'/1/3/5/6/'),
    (2,4,2,1,N'/2/4/');

IF EXISTS(SELECT * FROM @expected EXCEPT SELECT * FROM @actual)
    OR EXISTS(SELECT * FROM @actual EXCEPT SELECT * FROM @expected)
    THROW 53201,N'Recursive category results do not match the sample hierarchy.',1;

SELECT requested.root_id,
    CONVERT(bit,CASE WHEN root.category_id IS NULL THEN 0 ELSE 1 END) AS root_exists,
    actual.category_id,actual.parent_id,actual.level,actual.path
FROM @requested requested
LEFT JOIN #category root ON root.category_id=requested.root_id
LEFT JOIN @actual actual ON actual.root_id=requested.root_id
ORDER BY requested.root_id,actual.level,actual.path;

SELECT N'root descendants' AS test_case,COUNT(*) AS actual_rows
FROM @actual WHERE root_id=1
UNION ALL
SELECT N'intermediate descendants',COUNT(*) FROM @actual WHERE root_id=2
UNION ALL
SELECT N'leaf descendants',COUNT(*) FROM @actual WHERE root_id=4
UNION ALL
SELECT N'missing root descendants',COUNT(*) FROM @actual WHERE root_id=999;

PRINT N'W12-R01 recursion PASS: root, intermediate, leaf and missing identifiers verified.';
GO
