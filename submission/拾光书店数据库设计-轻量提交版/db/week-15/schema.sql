SET NOCOUNT ON;

IF SCHEMA_ID(N'week15') IS NULL
    EXEC(N'CREATE SCHEMA week15 AUTHORIZATION dbo');

IF OBJECT_ID(N'week15.goods', N'U') IS NULL
BEGIN
    CREATE TABLE week15.goods (
        id BIGINT NOT NULL,
        category NVARCHAR(10) NOT NULL,
        name NVARCHAR(100) NOT NULL,
        on_shelf BIT NOT NULL,
        price DECIMAL(10,2) NOT NULL,
        launch_date DATE NOT NULL,
        CONSTRAINT PK_week15_goods PRIMARY KEY (id),
        CONSTRAINT CK_week15_goods_category CHECK (category IN (N'图书', N'文创')),
        CONSTRAINT CK_week15_goods_price CHECK (price > 0)
    );
END;

IF OBJECT_ID(N'week15.sale', N'U') IS NULL
BEGIN
    CREATE TABLE week15.sale (
        id BIGINT NOT NULL,
        no VARCHAR(24) NOT NULL,
        status NVARCHAR(10) NOT NULL,
        sold_at DATETIME2(0) NOT NULL,
        subtotal_amount DECIMAL(12,2) NOT NULL,
        paid_amount DECIMAL(12,2) NOT NULL,
        CONSTRAINT PK_week15_sale PRIMARY KEY (id),
        CONSTRAINT UQ_week15_sale_no UNIQUE (no),
        CONSTRAINT CK_week15_sale_status CHECK (status IN (N'已付', N'部分退款', N'已全退')),
        CONSTRAINT CK_week15_sale_amount CHECK (
            subtotal_amount >= 0
            AND paid_amount >= 0
            AND paid_amount <= subtotal_amount
        )
    );
END;

IF OBJECT_ID(N'week15.sale_item', N'U') IS NULL
BEGIN
    CREATE TABLE week15.sale_item (
        id BIGINT NOT NULL,
        sale_id BIGINT NOT NULL,
        goods_id BIGINT NOT NULL,
        quantity INT NOT NULL,
        unit_price DECIMAL(10,2) NOT NULL,
        CONSTRAINT PK_week15_sale_item PRIMARY KEY (id),
        CONSTRAINT UQ_week15_sale_item_sale_goods UNIQUE (sale_id, goods_id),
        CONSTRAINT FK_week15_sale_item_sale FOREIGN KEY (sale_id) REFERENCES week15.sale(id),
        CONSTRAINT FK_week15_sale_item_goods FOREIGN KEY (goods_id) REFERENCES week15.goods(id),
        CONSTRAINT CK_week15_sale_item_quantity CHECK (quantity > 0),
        CONSTRAINT CK_week15_sale_item_price CHECK (unit_price > 0)
    );
END;

IF OBJECT_ID(N'week15.goods_return', N'U') IS NULL
BEGIN
    CREATE TABLE week15.goods_return (
        id BIGINT NOT NULL,
        no VARCHAR(24) NOT NULL,
        sale_id BIGINT NOT NULL,
        handled_at DATETIME2(0) NOT NULL,
        refund_amount DECIMAL(12,2) NOT NULL,
        CONSTRAINT PK_week15_goods_return PRIMARY KEY (id),
        CONSTRAINT UQ_week15_goods_return_no UNIQUE (no),
        CONSTRAINT FK_week15_goods_return_sale FOREIGN KEY (sale_id) REFERENCES week15.sale(id),
        CONSTRAINT CK_week15_goods_return_amount CHECK (refund_amount >= 0)
    );
END;

IF OBJECT_ID(N'week15.goods_return_item', N'U') IS NULL
BEGIN
    CREATE TABLE week15.goods_return_item (
        id BIGINT NOT NULL,
        return_id BIGINT NOT NULL,
        sale_item_id BIGINT NOT NULL,
        quantity INT NOT NULL,
        refund_amount DECIMAL(12,2) NOT NULL,
        CONSTRAINT PK_week15_goods_return_item PRIMARY KEY (id),
        CONSTRAINT FK_week15_goods_return_item_header FOREIGN KEY (return_id) REFERENCES week15.goods_return(id),
        CONSTRAINT FK_week15_goods_return_item_sale_item FOREIGN KEY (sale_item_id) REFERENCES week15.sale_item(id),
        CONSTRAINT CK_week15_goods_return_item_quantity CHECK (quantity > 0),
        CONSTRAINT CK_week15_goods_return_item_amount CHECK (refund_amount >= 0)
    );
END;

IF OBJECT_ID(N'week15.calendar_day', N'U') IS NULL
BEGIN
    CREATE TABLE week15.calendar_day (
        calendar_date DATE NOT NULL,
        day_of_week TINYINT NOT NULL,
        day_type NVARCHAR(10) NOT NULL,
        is_weekend BIT NOT NULL,
        is_holiday BIT NOT NULL,
        holiday_name NVARCHAR(30) NULL,
        is_makeup_workday BIT NOT NULL,
        CONSTRAINT PK_week15_calendar_day PRIMARY KEY (calendar_date),
        CONSTRAINT CK_week15_calendar_weekday CHECK (day_of_week BETWEEN 1 AND 7),
        CONSTRAINT CK_week15_calendar_type CHECK (day_type IN (N'工作日', N'周末', N'节假日')),
        CONSTRAINT CK_week15_calendar_holiday_name CHECK (
            (is_holiday = 1 AND holiday_name IS NOT NULL)
            OR (is_holiday = 0 AND holiday_name IS NULL)
        )
    );
END;

IF OBJECT_ID(N'week15.inventory_snapshot', N'U') IS NULL
BEGIN
    CREATE TABLE week15.inventory_snapshot (
        goods_id BIGINT NOT NULL,
        snapshot_date DATE NOT NULL,
        opening_stock INT NOT NULL,
        stock_in INT NOT NULL,
        gross_out INT NOT NULL,
        return_in INT NOT NULL,
        closing_stock INT NOT NULL,
        unconstrained_demand INT NOT NULL,
        is_stockout BIT NOT NULL,
        CONSTRAINT PK_week15_inventory_snapshot PRIMARY KEY (goods_id, snapshot_date),
        CONSTRAINT FK_week15_inventory_goods FOREIGN KEY (goods_id) REFERENCES week15.goods(id),
        CONSTRAINT FK_week15_inventory_calendar FOREIGN KEY (snapshot_date) REFERENCES week15.calendar_day(calendar_date),
        CONSTRAINT CK_week15_inventory_nonnegative CHECK (
            opening_stock >= 0
            AND stock_in >= 0
            AND gross_out >= 0
            AND return_in >= 0
            AND closing_stock >= 0
            AND unconstrained_demand >= 0
        ),
        CONSTRAINT CK_week15_inventory_reconcile CHECK (
            closing_stock = opening_stock + stock_in + return_in - gross_out
        ),
        CONSTRAINT CK_week15_inventory_stockout CHECK (
            is_stockout = CASE
                WHEN gross_out < unconstrained_demand THEN 1
                ELSE 0
            END
        )
    );
END;

IF OBJECT_ID(N'week15.dataset_manifest', N'U') IS NULL
BEGIN
    CREATE TABLE week15.dataset_manifest (
        dataset_id VARCHAR(40) NOT NULL,
        start_date DATE NOT NULL,
        end_date DATE NOT NULL,
        train_end_date DATE NOT NULL,
        random_seed INT NOT NULL,
        product_count INT NOT NULL,
        expected_rows INT NOT NULL,
        status_rule NVARCHAR(200) NOT NULL,
        definition_note NVARCHAR(400) NOT NULL,
        CONSTRAINT PK_week15_dataset_manifest PRIMARY KEY (dataset_id),
        CONSTRAINT CK_week15_manifest_dates CHECK (
            start_date <= train_end_date AND train_end_date < end_date
        ),
        CONSTRAINT CK_week15_manifest_counts CHECK (
            product_count > 0
            AND expected_rows = product_count * (DATEDIFF(day, start_date, end_date) + 1)
        )
    );
END;

IF OBJECT_ID(N'week15.feature_dataset', N'U') IS NULL
BEGIN
    CREATE TABLE week15.feature_dataset (
        dataset_id VARCHAR(40) NOT NULL,
        goods_id BIGINT NOT NULL,
        sales_date DATE NOT NULL,
        gross_units INT NOT NULL,
        return_units INT NOT NULL,
        net_units INT NOT NULL,
        sale_count INT NOT NULL,
        day_of_week TINYINT NOT NULL,
        day_type NVARCHAR(10) NOT NULL,
        is_weekend BIT NOT NULL,
        is_holiday BIT NOT NULL,
        holiday_name NVARCHAR(30) NULL,
        is_makeup_workday BIT NOT NULL,
        closing_stock INT NOT NULL,
        is_stockout BIT NOT NULL,
        lag_1_net_units INT NULL,
        rolling_7_net_units DECIMAL(12,4) NULL,
        rolling_7_stockout_days TINYINT NULL,
        split VARCHAR(5) NOT NULL,
        CONSTRAINT PK_week15_feature_dataset PRIMARY KEY (dataset_id, goods_id, sales_date),
        CONSTRAINT FK_week15_dataset_manifest FOREIGN KEY (dataset_id)
            REFERENCES week15.dataset_manifest(dataset_id),
        CONSTRAINT FK_week15_dataset_goods FOREIGN KEY (goods_id) REFERENCES week15.goods(id),
        CONSTRAINT CK_week15_feature_units CHECK (
            gross_units >= 0
            AND return_units >= 0
            AND net_units = gross_units - return_units
            AND sale_count >= 0
        ),
        CONSTRAINT CK_week15_feature_stock CHECK (closing_stock >= 0),
        CONSTRAINT CK_week15_feature_split CHECK (split IN ('train', 'test'))
    );
END;
