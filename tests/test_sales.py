"""销售单元测试；真实事务测试需显式设置 BOOKSTORE_SALE_TEST_ADMIN_CONNECTION。

真实测试仅在固定专用副本运行，使用独立SQL服务连接；每例清理自建销售并恢复样例。
"""
import json
import os
import secrets
import re
import threading
import unittest
from decimal import Decimal
from concurrent.futures import ThreadPoolExecutor
from time import monotonic, sleep
from uuid import uuid4

import pyodbc
from werkzeug.security import generate_password_hash

from app import create_app
from app.dao import EmployeeDAO
from app.errors import AppError
from app.sales import SalesService
from sql_script_helpers import execute_sql_script


class QuoteDAO:
    def __init__(self):
        self.created = []

    def sale_quote(self, actor, payload):
        return json.dumps(dict(paid_amount=19, items=payload['items']))

    def sale_create(self, *arguments):
        self.created.append(arguments)
        return dict(no='unit-test-sale')


class SaleValidationTests(unittest.TestCase):
    def setUp(self):
        self.dao = QuoteDAO()
        self.service = SalesService(self.dao, 'sales-unit-test-secret-' * 3)
        self.actor = dict(phone='13800000003', role='收银员', session_version=1)
        self.payload = dict(request_key=str(uuid4()), items=[dict(goods_id=3, quantity=1)], used_points=0)

    def test_reject_invalid_lines_numbers_and_duplicate_items(self):
        for items in ([], [dict(goods_id=3, quantity=0)], [dict(goods_id=True, quantity=1)],
                      [dict(goods_id=3, quantity=1.5)], [dict(goods_id=3, quantity=1001)],
                      [dict(goods_id=3, quantity=1, unit_price=0.01)],
                      [dict(goods_id=3, quantity=1), dict(goods_id=3, quantity=2)]):
            with self.subTest(items=items), self.assertRaises(AppError):
                self.service.preview(self.actor, dict(self.payload, items=items))

    def test_reject_invalid_points_phone_and_request_key(self):
        for change in (dict(used_points=True), dict(used_points=-1), dict(used_points=1.5),
                       dict(member_phone='1390000000０'), dict(request_key='invalid')):
            with self.subTest(change=change), self.assertRaises(AppError):
                self.service.preview(self.actor, dict(self.payload, **change))

    def test_foreign_actor_and_tampered_confirmation_rejected(self):
        result = self.service.preview(self.actor, self.payload)
        for actor, token in ((dict(self.actor, phone='13800000004'), result['quote_token']),
                             (dict(self.actor, session_version=2), result['quote_token']),
                             (self.actor, result['quote_token']+'tampered')):
            with self.subTest(actor=actor), self.assertRaises(AppError):
                self.service.create(actor, token)
        self.assertEqual(self.dao.created, [])

    def test_payload_cannot_override_employee_or_prices(self):
        result = self.service.preview(self.actor, dict(self.payload, cashier_by='13800000001', paid_amount=0))
        self.service.create(self.actor, result['quote_token'])
        actor, key, request, quote = self.dao.created[0]
        self.assertEqual(actor['phone'], '13800000003')
        self.assertNotIn('paid_amount', request)
        self.assertNotIn('cashier_by', request)

    def test_non_cashier_cannot_preview_or_confirm(self):
        for role in ('店长', '库管'):
            with self.subTest(role=role), self.assertRaises(AppError) as error:
                self.service.preview(dict(self.actor, role=role), self.payload)
            self.assertEqual(error.exception.status, 403)

    def test_signed_but_incomplete_confirmation_is_rejected_cleanly(self):
        for value in (None, [], {}, dict(phone=self.actor['phone'], version=1)):
            with self.subTest(value=value), self.assertRaises(AppError) as caught:
                self.service.create(self.actor, self.service.signer.dumps(value))
            self.assertEqual(caught.exception.status, 400)
        self.assertEqual(self.dao.created, [])


TEST_DATABASE = os.environ.get('BOOKSTORE_SALE_TEST_DATABASE', 'ShiguangBookstoreWeek7SaleTests20261023')


@unittest.skipUnless(os.environ.get('BOOKSTORE_SALE_TEST_ADMIN_CONNECTION'), '未配置专用销售数据库测试连接')
class SaleDatabaseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not re.fullmatch(r'ShiguangBookstoreWeek7SaleTests[A-Za-z0-9_]+', TEST_DATABASE):
            raise RuntimeError('销售测试必须使用独立 SaleTests 专用库。')
        cls.login_prefix = os.environ['BOOKSTORE_SALE_TEST_LOGIN_PREFIX']
        if not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{0,90}', cls.login_prefix):
            raise RuntimeError('无效的测试登录前缀。')
        # 专用配置必须显式提供；绝不从运行连接进行字符串替换或回退。
        cls.connections = {role: os.environ['BOOKSTORE_SALE_TEST_DB_' + role.upper()]
                           for role in ('auth', 'cashier', 'inventory', 'manager', 'guest', 'task')}
        cls.admin = pyodbc.connect(os.environ['BOOKSTORE_SALE_TEST_ADMIN_CONNECTION'], autocommit=True, timeout=5)
        cls.addClassCleanup(cls.admin.close)
        cursor = cls.admin.cursor()
        cls.addClassCleanup(cursor.close)
        cursor.execute('SET ANSI_NULLS ON; SET QUOTED_IDENTIFIER ON; SET ANSI_PADDING ON; SET ANSI_WARNINGS ON; SET CONCAT_NULL_YIELDS_NULL ON; SET ARITHABORT ON; SET NUMERIC_ROUNDABORT OFF;')
        if cursor.execute('SELECT DB_NAME()').fetchval() != TEST_DATABASE:
            raise RuntimeError('销售集成测试只允许在固定专用副本运行。')
        if cursor.execute('SELECT COUNT(*) FROM auth.employee_credential').fetchval() or cursor.execute("SELECT COUNT(*) FROM dbo.sale WHERE no LIKE 'W7S%'").fetchval():
            raise RuntimeError('测试副本已存在凭据或销售测试数据；拒绝覆盖。')
        cls.created_users = []
        cls.inserted_credentials = False
        cls.original_expiries = []
        cls.addClassCleanup(cls.cleanup_class)
        for role in ('auth','cashier','inventory','manager','guest','task'):
            login = cls.login_prefix + '_' + role
            if cursor.execute('SELECT DATABASE_PRINCIPAL_ID(?)', (login,)).fetchval() is not None:
                raise RuntimeError('测试数据库中服务用户已存在，请核对前次清理。')
            cursor.execute(f'CREATE USER [{login}] FOR LOGIN [{login}];')
            cls.created_users.append(login)
            cursor.execute(f'ALTER ROLE [bookstore_app_{role}] ADD MEMBER [{login}];')
        expected_server = cursor.execute("SELECT CONVERT(nvarchar(128),SERVERPROPERTY('ServerName'))").fetchval()
        cls.dao = EmployeeDAO(cls.connections, expected_database=TEST_DATABASE)
        # 在写入凭据或业务数据前逐条实连，核对目标库、实例、真实登录和受限角色。
        for role in cls.connections:
            with cls.dao.connection(role) as connection:
                check = connection.cursor()
                try:
                    identity = check.execute("SELECT DB_NAME(),CONVERT(nvarchar(128),SERVERPROPERTY('ServerName')),ORIGINAL_LOGIN()").fetchone()
                    if tuple(identity) != (TEST_DATABASE, expected_server, cls.login_prefix + '_' + role):
                        raise RuntimeError('测试服务连接指向了错误的数据库、实例或登录。')
                finally:
                    check.close()
        cls.password = secrets.token_urlsafe(24)
        cursor.execute('INSERT auth.employee_credential(employee_phone,password_hash) SELECT phone,? FROM dbo.employee', (generate_password_hash(cls.password),))
        cls.inserted_credentials = True
        cls.original_expiries = [tuple(row) for row in cursor.execute('SELECT phone,expires_at FROM dbo.member')]
        cursor.execute("UPDATE dbo.member SET expires_at=DATEADD(year,1,CONVERT(date,SYSUTCDATETIME() AT TIME ZONE 'UTC' AT TIME ZONE 'China Standard Time'))")
        cls.goods = [tuple(row) for row in cursor.execute('SELECT id,price,stock_total,reserved_qty,on_shelf FROM dbo.goods').fetchall()]
        cls.members = [tuple(row) for row in cursor.execute('SELECT phone,expires_at,points_balance FROM dbo.member').fetchall()]
        cls.cards = [tuple(row) for row in cursor.execute('SELECT level,discount_rate FROM dbo.card_type').fetchall()]
        cls.reservation_states = [tuple(row) for row in cursor.execute('SELECT id,status,cancelled_by_employee,cancelled_at FROM dbo.reservation').fetchall()]
        cls.service = SalesService(cls.dao, 'real-sales-test-secret-' * 3)
        cls.actor = dict(phone='13800000003', role='收银员', session_version=1)
        cls.app = create_app({'TESTING':True, 'SECRET_KEY':'real-sales-test-secret-' * 3}, dao=cls.dao)
        cls.baseline = cls.snapshot()

    @classmethod
    def cleanup_class(cls):
        cursor = cls.admin.cursor()
        try:
            if cls.inserted_credentials:
                cursor.execute('DELETE auth.employee_credential')
            for phone, expires in cls.original_expiries:
                cursor.execute('UPDATE dbo.member SET expires_at=? WHERE phone=?', (expires, phone))
            for login in reversed(cls.created_users):
                cursor.execute(f'DROP USER [{login}]')
        finally:
            cursor.close()

    @classmethod
    def snapshot(cls):
        cursor = cls.admin.cursor()
        result = []
        try:
            for table, key in (('dbo.goods','id'),('dbo.member','phone'),('dbo.card_type','level'),('dbo.sale','id'),('dbo.sale_item','id'),
                               ('dbo.stock_movement','id'),('dbo.point_movement','id'),('dbo.fund_flow','id'),('api.sale_request','employee_phone,request_key')):
                result.append(''.join(row[0] for row in cursor.execute(f'SELECT * FROM {table} ORDER BY {key} FOR JSON PATH,INCLUDE_NULL_VALUES').fetchall()))
            return result
        finally:
            cursor.close()

    def tearDown(self):
        cursor = self.admin.cursor()
        try:
            cursor.execute("IF OBJECT_ID('dbo.sale_test_fail_fund','TR') IS NOT NULL DROP TRIGGER dbo.sale_test_fail_fund")
            cursor.execute('''DELETE f FROM dbo.fund_flow f JOIN api.operation_request r
                ON f.id=TRY_CONVERT(bigint,JSON_VALUE(r.result_json,'$.id')) WHERE r.action='inject';
                DELETE api.operation_request;''')
            cursor.execute('''
                DELETE f FROM dbo.fund_flow f JOIN dbo.purchase_request p ON p.id=f.request_id WHERE p.no LIKE 'W7P%';
                DELETE m FROM dbo.stock_movement m JOIN dbo.purchase_request p ON p.id=m.request_id WHERE p.no LIKE 'W7P%';
                DELETE i FROM dbo.purchase_request_item i JOIN dbo.purchase_request p ON p.id=i.request_id WHERE p.no LIKE 'W7P%';
                DELETE dbo.purchase_request WHERE no LIKE 'W7P%';
            ''')
            cursor.execute('''
                DELETE r FROM api.sale_request r JOIN dbo.sale s ON s.id=r.sale_id WHERE s.no LIKE 'W7S%';
                DELETE f FROM dbo.fund_flow f JOIN dbo.sale s ON s.id=f.sale_id WHERE s.no LIKE 'W7S%';
                DELETE p FROM dbo.point_movement p JOIN dbo.sale s ON s.id=p.sale_id WHERE s.no LIKE 'W7S%';
                DELETE m FROM dbo.stock_movement m JOIN dbo.sale s ON s.id=m.sale_id WHERE s.no LIKE 'W7S%';
                DELETE i FROM dbo.sale_item i JOIN dbo.sale s ON s.id=i.sale_id WHERE s.no LIKE 'W7S%';
                DELETE dbo.sale WHERE no LIKE 'W7S%';
            ''')
            cursor.execute('''DECLARE @reservations TABLE(id bigint);
                INSERT @reservations SELECT reservation_id FROM api.reservation_request;
                DELETE i FROM dbo.reservation_item i JOIN @reservations r ON r.id=i.reservation_id;
                DELETE api.reservation_request;
                DELETE api.reservation_cancellation;
                DELETE x FROM dbo.reservation x JOIN @reservations r ON r.id=x.id;''')
            for goods, price, stock, reserved, on_shelf in self.goods:
                cursor.execute('UPDATE dbo.goods SET price=?,stock_total=?,reserved_qty=?,on_shelf=? WHERE id=?', (price,stock,reserved,on_shelf,goods))
            for identifier,status,cancelled_by,cancelled_at in self.reservation_states:
                cursor.execute('UPDATE dbo.reservation SET status=?,cancelled_by_employee=?,cancelled_at=? WHERE id=?',
                               (status,cancelled_by,cancelled_at,identifier))
            for phone, expires, points in self.members:
                cursor.execute('UPDATE dbo.member SET expires_at=?,points_balance=? WHERE phone=?', (expires,points,phone))
            # Both tiers must be restored in one statement: an intermediate
            # per-tier update can violate the cross-row relation enforced by P0.
            cursor.execute('''UPDATE c SET discount_rate=j.discount_rate
                FROM dbo.card_type c JOIN OPENJSON(?)
                WITH(level nvarchar(10),discount_rate decimal(3,2)) j ON j.level=c.level''',
                (json.dumps([dict(level=level,discount_rate=str(rate)) for level,rate in self.cards]),))
        finally:
            cursor.close()
        self.assertEqual(self.snapshot(), self.baseline, '测试后业务数据未恢复为基线')

    def sql(self, sql, parameters=()):
        cursor = self.admin.cursor()
        try:
            cursor.execute(sql, parameters)
            return [tuple(row) for row in cursor.fetchall()] if cursor.description else None
        finally:
            cursor.close()

    def payload(self, goods=3, quantity=1, member=None, points=0, key=None):
        return dict(items=[dict(goods_id=goods,quantity=quantity)],member_phone=member,used_points=points,request_key=key or str(uuid4()))

    def create_sale(self, payload=None, actor=None):
        actor = actor or self.actor
        preview = self.service.preview(actor, payload or self.payload())
        return self.service.create(actor, preview['quote_token'])

    def test_quote_does_not_write_and_nonmember_sale_reconciles(self):
        preview = self.service.preview(self.actor, self.payload())
        self.assertEqual(self.snapshot(), self.baseline)
        result = self.service.create(self.actor, preview['quote_token'])
        self.assertEqual(result['paid_amount'], 19)
        self.assertEqual(result['cashier_by'], self.actor['phone'])
        self.assertIsNone(result['card_level'])
        self.assertEqual(self.sql('SELECT stock_total,reserved_qty FROM dbo.goods WHERE id=3'), [(9,0)])
        self.assertEqual(self.sql('SELECT stock_before,stock_after,quantity,changed_by FROM dbo.stock_movement WHERE sale_id=?',(result['id'],)),[(10,9,-1,self.actor['phone'])])
        self.assertEqual(self.sql('SELECT fund_before,fund_after,amount,recorded_by FROM dbo.fund_flow WHERE sale_id=?',(result['id'],)),[(Decimal('555.30'),Decimal('574.30'),19,self.actor['phone'])])
        self.assertEqual(self.sql('SELECT COUNT(*) FROM dbo.point_movement WHERE sale_id=?',(result['id'],)),[(0,)])

    def test_concurrent_manager_injection_and_cashier_sale_keep_fund_chain(self):
        from app.operations import OperationsService
        operations = OperationsService(self.dao, 'p2-concurrent-secret' * 3)
        manager = dict(phone='13800000001', role='店长', session_version=1)
        envelope = dict(request_key=str(uuid4()), payload=dict(amount='50.00'))
        injection = operations.preview(manager, 'inject', envelope)
        sale = self.service.preview(self.actor, self.payload())
        barrier = threading.Barrier(3)

        def inject():
            barrier.wait(timeout=10)
            return operations.confirm(manager, injection['quote_token'])

        def sell():
            barrier.wait(timeout=10)
            return self.service.create(self.actor, sale['quote_token'])

        before = self.sql('SELECT TOP(1) fund_after FROM dbo.fund_flow ORDER BY id DESC')[0][0]
        with ThreadPoolExecutor(max_workers=3) as pool:
            futures = [pool.submit(inject), pool.submit(inject), pool.submit(sell)]
            results = [future.result(timeout=25) for future in futures]
        self.assertEqual(results[0], results[1])
        self.assertEqual(self.sql('SELECT COUNT(*) FROM api.operation_request'), [(1,)])
        self.assertEqual(self.sql('SELECT TOP(1) fund_after FROM dbo.fund_flow ORDER BY id DESC')[0][0],
                         before + Decimal('50.00') + Decimal(str(results[2]['paid_amount'])))
        self.assertEqual(self.sql('''SELECT id FROM (
            SELECT id,fund_before,LAG(fund_after) OVER(ORDER BY id) previous FROM dbo.fund_flow
            ) f WHERE previous IS NOT NULL AND previous<>fund_before'''), [])

    def purchase_fixture(self, *, submitted=True):
        from app.operations import OperationsService
        operations = OperationsService(self.dao, 'p2-concurrent-secret' * 3)
        inventory = dict(phone='13800000002', role='库管', session_version=1)
        manager = dict(phone='13800000001', role='店长', session_version=1)
        supplier, goods, cost = self.sql('SELECT TOP(1) supplier_id,goods_id,quote_amount FROM dbo.supplier_quote ORDER BY supplier_id,goods_id')[0]
        payload = dict(supplier_id=supplier, items=[dict(goods_id=goods, quantity=3, unit_cost=str(cost))])
        def write(actor, action, value, key=None):
            return operations.write(actor, action, dict(request_key=key or str(uuid4()), payload=value))
        purchase = write(inventory, 'draft', payload)['id']
        if submitted:
            write(inventory, 'submit', dict(id=purchase))
        return operations, inventory, manager, purchase, goods, cost, write

    def race_operations(self, *actions):
        barrier = threading.Barrier(len(actions))
        def call(action):
            barrier.wait(timeout=10)
            # SQL can choose a deadlock victim when distinct request ranges and
            # one document compete. Retry the SAME key after the victim rolls back.
            for attempt in range(3):
                try:
                    return action()
                except AppError as error:
                    if error.code == 'sale_busy' and attempt < 2:
                        continue
                    return error
        with ThreadPoolExecutor(max_workers=len(actions)) as pool:
            return [future.result(timeout=40) for future in [pool.submit(call, action) for action in actions]]

    def test_concurrent_payment_and_receipt_each_happen_once(self):
        operations, inventory, manager, purchase, goods, cost, write = self.purchase_fixture()
        write(manager, 'approve', dict(id=purchase))
        amount = cost * 3
        stock = self.sql('SELECT stock_total FROM dbo.goods WHERE id=?', (goods,))[0][0]
        balance = self.sql('SELECT TOP(1) fund_after FROM dbo.fund_flow ORDER BY id DESC')[0][0]
        previews = [operations.preview(manager, 'pay', dict(request_key=str(uuid4()), payload=dict(id=purchase))) for _ in range(2)]
        payments = self.race_operations(*(lambda p=p: operations.confirm(manager, p['quote_token']) for p in previews))
        self.assertEqual(sum(isinstance(result, dict) for result in payments), 1)
        self.assertEqual([result.code for result in payments if isinstance(result, AppError)], ['operation_conflict'])
        self.assertEqual(self.sql('SELECT amount,fund_after FROM dbo.fund_flow WHERE request_id=?', (purchase,)), [(amount, balance-amount)])
        keys = [str(uuid4()), str(uuid4())]
        receipts = self.race_operations(*(lambda key=key: write(inventory, 'receive', dict(id=purchase), key) for key in keys))
        self.assertEqual(sum(isinstance(result, dict) for result in receipts), 1)
        self.assertEqual([result.code for result in receipts if isinstance(result, AppError)], ['operation_conflict'])
        self.assertEqual(self.sql('SELECT stock_total FROM dbo.goods WHERE id=?', (goods,)), [(stock+3,)])
        self.assertEqual(self.sql('SELECT stock_before,stock_after,quantity,COUNT(*) FROM dbo.stock_movement WHERE request_id=? GROUP BY stock_before,stock_after,quantity', (purchase,)), [(stock,stock+3,3,1)])
        self.assertEqual(self.sql('SELECT COUNT(*) FROM dbo.fund_flow WHERE request_id=?', (purchase,)), [(1,)])

    def test_concurrent_approval_and_cancel_produce_one_terminal_decision(self):
        operations, inventory, manager, purchase, goods, cost, write = self.purchase_fixture()
        approve_key, cancel_key = str(uuid4()), str(uuid4())
        results = self.race_operations(lambda: write(manager, 'approve', dict(id=purchase), approve_key),
                                       lambda: write(inventory, 'cancel', dict(id=purchase), cancel_key))
        self.assertEqual(sum(isinstance(result, dict) for result in results), 1)
        self.assertEqual([result.code for result in results if isinstance(result, AppError)], ['operation_conflict'])
        state = self.sql('SELECT status,approved_by,cancelled_by FROM dbo.purchase_request WHERE id=?', (purchase,))[0]
        self.assertIn(state, [('已审批', manager['phone'], None), ('已取消', None, inventory['phone'])])
        self.assertEqual(self.sql('SELECT COUNT(*) FROM dbo.fund_flow WHERE request_id=?', (purchase,)), [(0,)])

    def test_successful_request_conflict_and_submitted_content_are_immutable(self):
        operations, inventory, manager, purchase, goods, cost, write = self.purchase_fixture()
        before = self.sql('SELECT goods_id,request_qty,unit_cost FROM dbo.purchase_request_item WHERE request_id=?', (purchase,))
        supplier = self.sql('SELECT supplier_id FROM dbo.purchase_request WHERE id=?', (purchase,))[0][0]
        with self.assertRaises(AppError) as frozen:
            write(inventory, 'draft', dict(id=purchase, supplier_id=supplier, items=[]))
        self.assertEqual(frozen.exception.code, 'operation_conflict')
        self.assertEqual(self.sql('SELECT goods_id,request_qty,unit_cost FROM dbo.purchase_request_item WHERE request_id=?', (purchase,)), before)
        key = str(uuid4())
        first = operations.preview(manager, 'inject', dict(request_key=key, payload=dict(amount='1')))
        result = operations.confirm(manager, first['quote_token'])
        changed = operations.preview(manager, 'inject', dict(request_key=key, payload=dict(amount='2')))
        with self.assertRaises(AppError) as conflict:
            operations.confirm(manager, changed['quote_token'])
        self.assertEqual(conflict.exception.code, 'request_conflict')
        self.assertEqual(operations.confirm(manager, first['quote_token']), result)
        self.assertEqual(self.sql('SELECT amount FROM dbo.fund_flow WHERE id=?', (result['id'],)), [(Decimal('1'),)])

    def test_public_catalog_hides_internal_data_and_unlisted_goods(self):
        listing = self.dao.shop_catalog(page_size=100)
        expected = {row[0] for row in self.sql('SELECT id FROM dbo.goods WHERE on_shelf=1 AND price IS NOT NULL')}
        self.assertEqual({row['id'] for row in listing['records']}, expected)
        prohibited = {'stock_total','reserved_qty','available_qty','created_by','updated_by','unit_cost','quote_amount'}
        for row in listing['records']:
            self.assertFalse(set(row) & prohibited)
            self.assertIsInstance(row['price'], str)
            self.assertIsInstance(row['available'], bool)
        self.sql('UPDATE dbo.goods SET on_shelf=0 WHERE id=3')
        with self.assertRaises(AppError) as missing:
            self.dao.shop_catalog(id=3)
        self.assertEqual(missing.exception.status, 404)
        self.assertEqual(self.dao.shop_catalog(page=1000000)['records'], [])

    def test_reservation_pickup_consumes_only_own_reserved_stock_and_replays(self):
        from app.reservations import ReservationService
        reservations=ReservationService(self.dao,'reservation-test-secret-'*3)
        before=self.sql('SELECT stock_total,reserved_qty FROM dbo.goods WHERE id=3')[0]
        request=dict(request_key=str(uuid4()),phone='13912345678',items=[dict(goods_id=3,quantity=2)])
        receipt=reservations.create(request)
        self.assertEqual(reservations.create(request),receipt)
        self.assertEqual(self.sql('SELECT stock_total,reserved_qty FROM dbo.goods WHERE id=3'),[(before[0],before[1]+2)])
        preview=reservations.preview(self.actor,dict(phone=receipt['phone'],code=receipt['code'],request_key=str(uuid4())))
        result=reservations.confirm(self.actor,preview['quote_token'])
        self.assertEqual(reservations.confirm(self.actor,preview['quote_token']),result)
        self.assertEqual(self.sql('SELECT stock_total,reserved_qty FROM dbo.goods WHERE id=3'),[(before[0]-2,before[1])])
        self.assertEqual(self.dao.reservation_lookup(receipt['phone'],receipt['code'])['status'],'已取')
        self.assertEqual(self.sql('SELECT COUNT(*) FROM dbo.sale WHERE reservation_id=(SELECT id FROM dbo.reservation WHERE code=?)',(receipt['code'],)),[(1,)])

    def test_reservation_cancel_and_real_expiry_release_once(self):
        from app.reservations import ReservationService
        reservations=ReservationService(self.dao,'reservation-test-secret-'*3)
        before=self.sql('SELECT stock_total,reserved_qty FROM dbo.goods WHERE id=3')[0]
        receipt=reservations.create(dict(request_key=str(uuid4()),phone='13912345678',items=[dict(goods_id=3,quantity=2)]))
        cancel_key=str(uuid4())
        first=self.dao.reservation_cancel(receipt['phone'],receipt['code'],request_key=cancel_key)
        self.assertEqual(self.dao.reservation_cancel(receipt['phone'],receipt['code'],request_key=cancel_key),first)
        with self.assertRaises(AppError):
            self.dao.reservation_cancel(receipt['phone'],receipt['code'],request_key=str(uuid4()))
        self.assertEqual(first['status'],'已取消')
        receipt=reservations.create(dict(request_key=str(uuid4()),phone='13912345678',items=[dict(goods_id=3,quantity=2)]))
        self.sql('UPDATE dbo.reservation SET created_at=DATEADD(day,-4,created_at),expires_at=DATEADD(day,-4,expires_at) WHERE code=?',(receipt['code'],))
        self.assertGreaterEqual(self.dao.reservations_expire(),1)
        self.assertEqual(self.dao.reservations_expire(),0)
        self.assertEqual(self.dao.reservation_lookup(receipt['phone'],receipt['code'])['status'],'已过期')
        self.assertEqual(self.sql('SELECT stock_total,reserved_qty FROM dbo.goods WHERE id=3'),[before])

    def test_reservation_and_sale_compete_for_last_available_unit(self):
        from app.reservations import ReservationService
        reservations=ReservationService(self.dao,'reservation-test-secret-'*3)
        self.sql('UPDATE dbo.goods SET stock_total=reserved_qty+1 WHERE id=3')
        preview=self.service.preview(self.actor,self.payload())
        request=dict(request_key=str(uuid4()),phone='13912345678',items=[dict(goods_id=3,quantity=1)])
        results=self.race_operations(lambda:reservations.create(request),lambda:self.service.create(self.actor,preview['quote_token']))
        self.assertEqual(sum(not isinstance(result,AppError) for result in results),1)
        self.assertEqual(self.sql('SELECT stock_total-reserved_qty FROM dbo.goods WHERE id=3'),[(0,)])

    def test_pickup_and_cancel_compete_without_double_release(self):
        from app.reservations import ReservationService
        reservations=ReservationService(self.dao,'reservation-test-secret-'*3)
        before=self.sql('SELECT stock_total,reserved_qty FROM dbo.goods WHERE id=3')[0]
        receipt=reservations.create(dict(request_key=str(uuid4()),phone='13912345678',items=[dict(goods_id=3,quantity=1)]))
        preview=reservations.preview(self.actor,dict(phone=receipt['phone'],code=receipt['code'],request_key=str(uuid4())))
        key=str(uuid4())
        results=self.race_operations(lambda:reservations.confirm(self.actor,preview['quote_token']),
                                    lambda:self.dao.reservation_cancel(receipt['phone'],receipt['code'],request_key=key))
        self.assertEqual(sum(not isinstance(result,AppError) for result in results),1)
        state=self.dao.reservation_lookup(receipt['phone'],receipt['code'])['status']
        self.assertIn(state,('已取','已取消'))
        self.assertEqual(self.sql('SELECT stock_total,reserved_qty FROM dbo.goods WHERE id=3'),
                         [(before[0]-(1 if state=='已取' else 0),before[1])])

    def test_expired_sale_preview_rejects_new_write_but_successful_request_replays(self):
        preview=self.service.preview(self.actor,self.payload())
        value=self.service.signer.loads(preview['quote_token'])
        quote=json.loads(value['quote']); quote['confirmation_expires_at']='2000-01-01T00:00:00'
        value['quote']=json.dumps(quote)
        with self.assertRaises(AppError) as caught:
            self.service.create(self.actor,self.service.signer.dumps(value))
        self.assertEqual(caught.exception.code,'quote_changed')
        result=self.service.create(self.actor,preview['quote_token'])
        self.assertEqual(self.service.create(self.actor,self.service.signer.dumps(value)),result)

    def test_guest_login_cannot_access_employee_or_business_tables(self):
        with self.dao.connection('guest') as connection:
            cursor = connection.cursor()
            try:
                for sql in ('SELECT * FROM dbo.goods', 'SELECT * FROM auth.employee_credential',
                            "EXEC api.usp_employee_login_lookup '13800000001'",
                            "EXEC api.usp_operation_read '13800000001',1,'finance'"):
                    with self.subTest(sql=sql), self.assertRaises(pyodbc.Error) as caught:
                        cursor.execute(sql)
                    self.assertIn('(229)', str(caught.exception))
            finally:
                cursor.close()
        for role in ('auth','cashier','inventory','manager'):
            with self.dao.connection(role) as connection:
                cursor = connection.cursor()
                try:
                    with self.assertRaises(pyodbc.Error) as denied:
                        cursor.execute('EXEC api.usp_shop_catalog')
                    self.assertIn('(229)', str(denied.exception))
                finally:
                    cursor.close()

    def test_member_discount_points_and_three_ledgers_reconcile(self):
        result = self.create_sale(self.payload(member='13900000003',points=100))
        self.assertEqual((result['paid_amount'],result['point_deduction_amount'],result['earned_points']), (17.05,1,17))
        self.assertEqual(self.sql("SELECT points_balance FROM dbo.member WHERE phone='13900000003'"),[(39,)])
        self.assertEqual(self.sql('SELECT points FROM dbo.point_movement WHERE sale_id=? ORDER BY points',(result['id'],)),[(-100,),(17,)])
        self.assertEqual(self.sql('SELECT g.id FROM dbo.goods g LEFT JOIN dbo.stock_movement m ON m.goods_id=g.id GROUP BY g.id,g.stock_total HAVING g.stock_total<>ISNULL(SUM(m.quantity),0)'),[])
        self.assertEqual(self.sql('''WITH x AS (
            SELECT goods_id,stock_before,stock_after,
                   LAG(stock_after) OVER (PARTITION BY goods_id ORDER BY changed_at,id) AS previous_after
            FROM dbo.stock_movement)
            SELECT goods_id FROM x WHERE previous_after IS NOT NULL AND stock_before<>previous_after'''),[])
        self.assertEqual(self.sql('SELECT m.phone FROM dbo.member m LEFT JOIN dbo.point_movement p ON p.member_phone=m.phone GROUP BY m.phone,m.points_balance HAVING m.points_balance<>ISNULL(SUM(p.points),0)'),[])

    def test_round_to_zero_creates_sale_without_zero_amount_ledgers(self):
        self.sql('UPDATE dbo.goods SET price=0.01 WHERE id=3')
        self.sql('UPDATE dbo.card_type SET discount_rate=0.01')
        result=self.create_sale(self.payload(member='13900000003'))
        self.assertEqual((result['paid_amount'],result['earned_points']),(0,0))
        self.assertEqual(self.sql('SELECT COUNT(*) FROM dbo.fund_flow WHERE sale_id=?',(result['id'],)),[(0,)])
        self.assertEqual(self.sql('SELECT COUNT(*) FROM dbo.point_movement WHERE sale_id=?',(result['id'],)),[(0,)])
        self.assertEqual(self.sql('SELECT stock_total FROM dbo.goods WHERE id=3'),[(9,)])

    def test_negative_balance_can_earn_but_cannot_redeem(self):
        with self.assertRaises(AppError) as error:
            self.service.preview(self.actor,self.payload(member='13900000001',points=1))
        self.assertEqual(error.exception.code,'points_limit')
        result = self.create_sale(self.payload(member='13900000001'))
        self.assertEqual(result['earned_points'],17)
        self.assertEqual(self.sql("SELECT points_balance FROM dbo.member WHERE phone='13900000001'"),[(-9,)])

    def test_expired_member_full_price_no_points_balance_preserved(self):
        self.sql("UPDATE dbo.member SET expires_at=DATEADD(day,-1,CONVERT(date,SYSUTCDATETIME() AT TIME ZONE 'UTC' AT TIME ZONE 'China Standard Time')) WHERE phone='13900000003'")
        result = self.create_sale(self.payload(member='13900000003'))
        self.assertEqual((result['paid_amount'],result['earned_points'],result['card_level']),(19,0,None))
        self.assertEqual(self.sql("SELECT points_balance FROM dbo.member WHERE phone='13900000003'"),[(122,)])

    def test_expiry_day_inclusive_and_rounding_points_cap(self):
        self.sql("UPDATE dbo.member SET expires_at=CONVERT(date,SYSUTCDATETIME() AT TIME ZONE 'UTC' AT TIME ZONE 'China Standard Time') WHERE phone='13900000003'")
        self.sql('UPDATE dbo.goods SET price=0.07 WHERE id=3')
        preview = self.service.preview(self.actor,self.payload(member='13900000003',points=1))
        self.assertEqual((preview['quote']['discounted_amount'],preview['quote']['paid_amount'],preview['quote']['earned_points']),(0.07,0.06,0))
        with self.assertRaises(AppError) as error:
            self.service.preview(self.actor,self.payload(member='13900000003',points=2))
        self.assertEqual(error.exception.code,'points_limit')
        result = self.service.create(self.actor,preview['quote_token'])
        self.assertEqual(result['earned_points'],0)
        self.assertEqual(self.sql('SELECT points FROM dbo.point_movement WHERE sale_id=?',(result['id'],)),[(-1,)])

    def test_reserved_unshelved_and_missing_goods_rejected_without_writes(self):
        reserved_book = self.sql("SELECT id FROM dbo.goods WHERE book_isbn='9787111000002'")[0][0]
        unshelved_book = self.sql("SELECT id FROM dbo.goods WHERE book_isbn='9787300000001'")[0][0]
        for goods,quantity,code in ((1,1,'insufficient_stock'),(reserved_book,8,'insufficient_stock'),(unshelved_book,1,'goods_unavailable'),(999999,1,'goods_unavailable')):
            with self.subTest(goods=goods),self.assertRaises(AppError) as error:
                self.service.preview(self.actor,self.payload(goods=goods,quantity=quantity))
            self.assertEqual(error.exception.code,code)
        self.assertEqual(self.snapshot(),self.baseline)

    def test_price_change_rejects_old_quote_and_keeps_all_writes_rolled_back(self):
        preview = self.service.preview(self.actor,self.payload())
        self.sql('UPDATE dbo.goods SET price=20 WHERE id=3')
        before = self.snapshot()
        with self.assertRaises(AppError) as error:
            self.service.create(self.actor,preview['quote_token'])
        self.assertEqual(error.exception.code,'quote_changed')
        self.assertEqual(self.snapshot(),before)

    def test_replay_returns_original_after_price_and_balance_changed(self):
        payload = self.payload(member='13900000003',points=100)
        preview = self.service.preview(self.actor,payload)
        first = self.service.create(self.actor,preview['quote_token'])
        historical_sql = '''SELECT s.discount_rate,s.subtotal_amount,
            s.subtotal_amount-ROUND(s.subtotal_amount*s.discount_rate,2) AS discount_amount,
            s.point_deduction_amount,s.paid_amount,i.unit_price,i.quantity
            FROM dbo.sale s JOIN dbo.sale_item i ON i.sale_id=s.id WHERE s.id=? ORDER BY i.id'''
        historical = self.sql(historical_sql,(first['id'],))
        self.assertEqual(historical,[(Decimal('0.95'),Decimal('19.00'),Decimal('0.95'),
                                      Decimal('1.00'),Decimal('17.05'),Decimal('19.00'),1)])
        self.sql('UPDATE dbo.goods SET price=20 WHERE id=3')
        self.sql('UPDATE dbo.card_type SET discount_rate=discount_rate-0.10')
        self.assertEqual(self.sql(historical_sql,(first['id'],)),historical)
        before = self.snapshot()
        self.assertEqual(self.service.create(self.actor,preview['quote_token']),first)
        self.assertEqual(self.snapshot(),before)
        changed = self.service.preview(self.actor,dict(payload,items=[dict(goods_id=3,quantity=2)],used_points=0))
        with self.assertRaises(AppError) as error:
            self.service.create(self.actor,changed['quote_token'])
        self.assertEqual(error.exception.code,'request_conflict')

    def test_week10_direct_sql_sale_and_pickup_completion(self):
        def call(statement, parameters):
            with self.dao.connection('cashier') as connection:
                cursor = connection.cursor()
                try:
                    cursor.execute(statement, parameters)
                    return tuple(cursor.fetchone())
                finally:
                    cursor.close()

        def caught_error(statement, parameters):
            return call(f'''BEGIN TRY
                {statement};
                SELECT 0,@@TRANCOUNT,XACT_STATE();
            END TRY
            BEGIN CATCH
                SELECT ERROR_NUMBER(),@@TRANCOUNT,XACT_STATE();
            END CATCH;''', parameters)

        def assert_movement(sale_id, expected_quantity):
            self.assertEqual(self.sql('''SELECT m.goods_id,m.quantity,i.quantity
                FROM dbo.stock_movement m JOIN dbo.sale_item i ON i.sale_id=m.sale_id AND i.goods_id=m.goods_id
                WHERE m.sale_id=? AND m.change_type=N'卖出' ''',(sale_id,)),
                [(3,-expected_quantity,expected_quantity)])
            self.assertEqual(self.sql('''SELECT COUNT(*) FROM api.sale_request WHERE sale_id=?''',(sale_id,)),[(1,)])

        actor = (self.actor['phone'],self.actor['session_version'])
        items = '[{"goods_id":3,"quantity":1}]'
        quote, = call('EXEC api.usp_sale_quote ?,?,?,?,?', (*actor,items,None,0))
        sale_sql = 'EXEC api.usp_sale_create ?,?,?,?,?,?,?'
        sale_input = (*actor,str(uuid4()),items,None,0,quote)
        sale, = call(sale_sql, sale_input)
        self.assertEqual(call(sale_sql,sale_input),(sale,))
        sale_id = json.loads(sale)['id']
        assert_movement(sale_id,1)
        self.assertEqual(self.sql('SELECT stock_total,reserved_qty FROM dbo.goods WHERE id=3'),[(9,0)])

        reservation = self.dao.reservation_create(str(uuid4()), '13912345678', 'WEEKCOURSEPICKUPCASE', [
            dict(goods_id=3, quantity=2),
        ])
        pickup_identity = (*actor,reservation['phone'],reservation['code'],None,0)
        pickup_quote,reservation_id,_ = call('EXEC api.usp_pickup_quote ?,?,?,?,?,?',pickup_identity)
        pickup_sql = 'EXEC api.usp_pickup_create ?,?,?,?,?,?,?,?'
        pickup_input = (*actor,str(uuid4()),*pickup_identity[2:],pickup_quote)
        pickup, = call(pickup_sql,pickup_input)
        self.assertEqual(call(pickup_sql,pickup_input),(pickup,))
        pickup_id = json.loads(pickup)['id']
        assert_movement(pickup_id,2)
        self.assertEqual(self.sql('SELECT reservation_id FROM dbo.sale WHERE id=?',(pickup_id,)),[(reservation_id,)])
        self.assertEqual(self.sql('SELECT status FROM dbo.reservation WHERE id=?',(reservation_id,)),[('已取',)])
        self.assertEqual(self.sql('SELECT stock_total,reserved_qty FROM dbo.goods WHERE id=3'),[(7,0)])
        self.assertEqual(self.sql("SELECT amount FROM dbo.fund_flow WHERE sale_id IN (?,?) ORDER BY sale_id",
                                  (sale_id,pickup_id)),[(Decimal('19.00'),),(Decimal('38.00'),)])

        before_failure = self.snapshot()
        self.assertEqual(caught_error(pickup_sql, (*actor,str(uuid4()),*pickup_identity[2:],pickup_quote)),
                         (52502,0,0))
        self.assertEqual(self.snapshot(),before_failure)
        self.assertEqual(self.sql('SELECT status FROM dbo.reservation WHERE id=?',(reservation_id,)),[('已取',)])

        fresh_quote, = call('EXEC api.usp_sale_quote ?,?,?,?,?',(*actor,items,None,0))
        self.sql("CREATE TRIGGER dbo.sale_test_fail_fund ON dbo.fund_flow AFTER INSERT AS THROW 52999,'injected fund failure',1;")
        self.assertEqual(caught_error(sale_sql,(*actor,str(uuid4()),items,None,0,fresh_quote)),(52999,0,0))
        self.assertEqual(self.snapshot(),before_failure)
        print('W10-O01 sale: stock=9, reserved=0, movement=-1, paid=19.00, replay=identical')
        print('W10-O02 pickup: stock=7, reserved=0, movement=-2, paid=38.00, replay=identical')
        print('W10-O03 pickup repeat with new key: error=52502, tran_count=0, xact_state=0, state=unchanged')
        print('W10-O04 sale fund failure after writes: error=52999, tran_count=0, xact_state=0, state=unchanged')

    def test_failure_after_stock_and_points_updates_rolls_back_everything(self):
        preview = self.service.preview(self.actor,self.payload(member='13900000003',points=100))
        self.sql("CREATE TRIGGER dbo.sale_test_fail_fund ON dbo.fund_flow AFTER INSERT AS THROW 52999,'injected fund failure',1;")
        with self.assertRaises(AppError) as error:
            self.service.create(self.actor,preview['quote_token'])
        self.assertEqual(error.exception.status,503)
        self.assertEqual(self.snapshot(),self.baseline)
        self.sql('DROP TRIGGER dbo.sale_test_fail_fund')
        self.create_sale(self.payload(member='13900000003',points=100))

    def test_order_transaction_sql_example_commits_once(self):
        before_sales = self.sql("SELECT COUNT(*) FROM dbo.sale WHERE no LIKE 'W7S%'")[0][0]
        before_requests = self.sql('SELECT COUNT(*) FROM api.sale_request')[0][0]
        with self.dao.connection('cashier') as connection:
            execute_sql_script(connection.cursor(), 'order_transaction.sql')
        self.assertEqual(self.sql("SELECT COUNT(*) FROM dbo.sale WHERE no LIKE 'W7S%'"),[(before_sales+1,)])
        self.assertEqual(self.sql('SELECT COUNT(*) FROM api.sale_request'),[(before_requests+1,)])
        sale_id = self.sql("SELECT TOP(1) id FROM dbo.sale WHERE no LIKE 'W7S%' ORDER BY id DESC")[0][0]
        self.assertEqual(self.sql('''SELECT SUM(m.quantity),SUM(i.quantity)
            FROM dbo.stock_movement m JOIN dbo.sale_item i ON i.sale_id=m.sale_id AND i.goods_id=m.goods_id
            WHERE m.sale_id=? AND m.change_type=N'卖出' ''',(sale_id,)),[(-1,1)])
        print('W12-SALE-RESULT ' + json.dumps(dict(
            database=TEST_DATABASE, sale_id=sale_id,
            new_sales=self.sql("SELECT COUNT(*) FROM dbo.sale WHERE no LIKE 'W7S%'")[0][0]-before_sales,
            new_requests=self.sql('SELECT COUNT(*) FROM api.sale_request')[0][0]-before_requests,
            movement_and_sold=self.sql('''SELECT SUM(m.quantity),SUM(i.quantity)
                FROM dbo.stock_movement m JOIN dbo.sale_item i
                  ON i.sale_id=m.sale_id AND i.goods_id=m.goods_id
                WHERE m.sale_id=? AND m.change_type=N'卖出' ''',(sale_id,))[0],
        ), ensure_ascii=False), flush=True)

    def concurrent_create(self, previews):
        barrier = threading.Barrier(len(previews))
        def execute(preview):
            barrier.wait(timeout=10)
            try:
                return ('ok',self.service.create(self.actor,preview['quote_token']))
            except AppError as error:
                return ('error',error.code)
        with ThreadPoolExecutor(max_workers=len(previews)) as pool:
            return list(pool.map(execute,previews))

    def test_concurrent_same_request_creates_one_sale(self):
        preview = self.service.preview(self.actor,self.payload())
        results = self.concurrent_create([preview,preview])
        self.assertEqual([result[0] for result in results],['ok','ok'])
        self.assertEqual(results[0][1],results[1][1])
        self.assertEqual(self.sql("SELECT COUNT(*) FROM dbo.sale WHERE no LIKE 'W7S%'"),[(1,)])
        self.assertEqual(self.sql('SELECT stock_total FROM dbo.goods WHERE id=3'),[(9,)])

    def test_concurrent_last_available_unit_only_one_sale(self):
        self.sql('UPDATE dbo.goods SET stock_total=1 WHERE id=3')
        previews = [self.service.preview(self.actor,self.payload()) for _ in range(2)]
        results = self.concurrent_create(previews)
        self.assertEqual(sum(result[0]=='ok' for result in results),1)
        self.assertIn(('error','insufficient_stock'),results)
        self.assertEqual(self.sql('SELECT stock_total FROM dbo.goods WHERE id=3'),[(0,)])

    def test_week13_two_orders_compete_for_ten_units(self):
        self.sql('UPDATE dbo.goods SET stock_total=10 WHERE id=3')
        payloads = [self.payload(quantity=6) for _ in range(2)]
        previews = [self.service.preview(self.actor, payload) for payload in payloads]
        results = self.concurrent_create(previews)
        winners = [payload['request_key'] for payload, result in zip(payloads, results)
                   if result[0] == 'ok']
        self.assertEqual(len(winners), 1)
        self.assertIn(('error', 'insufficient_stock'), results)
        self.assertEqual(self.sql('SELECT stock_total FROM dbo.goods WHERE id=3'), [(4,)])
        self.assertEqual(self.sql("""SELECT i.goods_id, i.quantity, m.quantity, m.stock_before, m.stock_after
            FROM dbo.sale s JOIN dbo.sale_item i ON i.sale_id=s.id
            JOIN dbo.stock_movement m ON m.sale_id=s.id AND m.goods_id=i.goods_id WHERE s.no LIKE 'W7S%'"""),
            [(3, 6, -6, 10, 4)])
        self.assertEqual(self.sql('SELECT LOWER(CONVERT(varchar(36),request_key)) FROM api.sale_request'), [(winners[0],)])
        print('Week 13 sale race: two requests of 6, one order/one stock movement, one insufficient_stock, P=4', flush=True)

    def week13_waiter(self, blocker):
        deadline = monotonic() + 5
        while monotonic() < deadline:
            rows = self.sql("""SELECT session_id,wait_type,wait_resource FROM sys.dm_exec_requests
                WHERE database_id=DB_ID() AND blocking_session_id=? AND wait_type LIKE 'LCK[_]M[_]%'""", (blocker,))
            if rows:
                self.assertEqual(len(rows), 1)
                return rows[0]
            sleep(0.02)
        self.fail(f'No Week 13 lock wait observed for blocker {blocker}.')

    def week13_real_write_wait(self, rollback):
        from app.operations import OperationsService

        operations = OperationsService(self.dao, 'week13-test-secret' * 3)
        inventory = dict(phone='13800000002', role='库管', session_version=1)
        manager = dict(phone='13800000001', role='店长', session_version=1)
        supplier, goods, second_goods = 2, 3, 4
        costs = dict(self.sql('SELECT goods_id,quote_amount FROM dbo.supplier_quote WHERE supplier_id=?', (supplier,)))
        self.sql('UPDATE dbo.goods SET stock_total=CASE id WHEN 3 THEN 10 ELSE 8 END WHERE id IN (3,4)')

        def write(actor, action, value, key=None):
            return operations.write(actor, action, dict(request_key=key or str(uuid4()), payload=value))

        purchase = write(inventory, 'draft', dict(supplier_id=supplier, items=[
            dict(goods_id=identifier, quantity=5, unit_cost=str(costs[identifier]))
            for identifier in (second_goods, goods)
        ]))['id']
        write(inventory, 'submit', dict(id=purchase))
        write(manager, 'approve', dict(id=purchase))
        payment = operations.preview(manager, 'pay', dict(request_key=str(uuid4()), payload=dict(id=purchase)))
        operations.confirm(manager, payment['quote_token'])
        sale = self.service.preview(self.actor, dict(self.payload(), items=[
            dict(goods_id=second_goods, quantity=1), dict(goods_id=goods, quantity=2),
        ]))
        receipt_key = str(uuid4())

        # Hold the real sale open after its stock and movement writes in the test database.
        rollback_sql = "THROW 52302,N'Week 13 requested rollback.',1;" if rollback else ''
        self.sql(f"""CREATE TRIGGER dbo.week13_sale_gate ON dbo.stock_movement AFTER INSERT AS
            BEGIN
                IF NOT EXISTS(SELECT 1 FROM inserted WHERE sale_id IS NOT NULL) RETURN;
                DECLARE @result int;
                EXEC @result=sys.sp_getapplock @Resource=N'week13-sale-gate', @LockMode='Shared',
                    @LockOwner='Transaction', @LockTimeout=12000;
                IF @result<0 THROW 53302,N'Week 13 sale gate timed out.',1;
                {rollback_sql}
            END;""")
        try:
            monitor = self.sql('SELECT @@SPID')[0][0]
            self.assertEqual(self.sql("""DECLARE @result int;
                EXEC @result=sys.sp_getapplock @Resource=N'week13-sale-gate', @LockMode='Exclusive',
                    @LockOwner='Session', @LockTimeout=0;
                SELECT @result;"""), [(0,)])
            with ThreadPoolExecutor(max_workers=2) as pool:
                sale_future = pool.submit(self.service.create, self.actor, sale['quote_token'])
                try:
                    session_a, gate_wait, _ = self.week13_waiter(monitor)
                    receipt_future = pool.submit(write, inventory, 'receive', dict(id=purchase), receipt_key)
                    session_b, write_wait, resource = self.week13_waiter(session_a)
                    self.assertNotEqual(session_a, session_b)
                    locks = self.sql("""SELECT l.request_session_id,l.resource_type,l.request_mode,l.request_status,
                            OBJECT_NAME(p.object_id),RTRIM(l.resource_description)
                        FROM sys.dm_tran_locks l JOIN sys.partitions p ON p.hobt_id=l.resource_associated_entity_id
                        WHERE l.resource_database_id=DB_ID() AND l.request_session_id IN (?,?)
                          AND p.object_id=OBJECT_ID('dbo.goods') ORDER BY l.request_session_id,l.request_status""",
                        (session_a, session_b))
                    self.assertTrue(any(row[0]==session_b and row[3]=='WAIT' for row in locks), locks)
                    print(f'Week 13 real goods={goods}: A={session_a} {gate_wait}, B={session_b} {write_wait}, {resource}; locks={locks}', flush=True)
                finally:
                    self.sql("EXEC sys.sp_releaseapplock @Resource=N'week13-sale-gate', @LockOwner='Session';")
                if rollback:
                    with self.assertRaises(AppError) as failure:
                        sale_future.result(timeout=20)
                    self.assertEqual(failure.exception.code, 'operation_conflict')
                else:
                    sale_future.result(timeout=20)
                receipt = receipt_future.result(timeout=20)
        finally:
            self.sql('DROP TRIGGER dbo.week13_sale_gate')

        expected = 15 if rollback else 13
        second_expected = 13 if rollback else 12
        self.assertEqual(write(inventory, 'receive', dict(id=purchase), receipt_key), receipt)
        self.assertEqual(self.sql('SELECT stock_total FROM dbo.goods WHERE id IN (?,?) ORDER BY id', (goods, second_goods)),
                         [(expected,), (second_expected,)])
        self.assertEqual(self.sql('SELECT status FROM dbo.purchase_request WHERE id=?', (purchase,)), [('已收货',)])
        self.assertEqual(self.sql('SELECT goods_id,quantity,stock_after FROM dbo.stock_movement WHERE request_id=? ORDER BY id', (purchase,)),
                         [(goods, 5, expected), (second_goods, 5, second_expected)])
        self.assertEqual(self.sql("""SELECT m.goods_id,m.quantity FROM dbo.stock_movement m
            JOIN dbo.sale s ON s.id=m.sale_id WHERE s.no LIKE 'W7S%' ORDER BY m.id"""),
                         [] if rollback else [(goods, -2), (second_goods, -1)])
        self.assertEqual(self.sql('SELECT COUNT(*) FROM api.sale_request'), [(0 if rollback else 1,)])
        self.assertEqual(self.sql("SELECT COUNT(*) FROM dbo.sale WHERE no LIKE 'W7S%'"), [(0 if rollback else 1,)])
        print(f'Week 13 real sale {"rollback" if rollback else "commit"}: ordered goods {goods},{second_goods}, '
              f'receipt committed once, P={expected}, Q={second_expected}', flush=True)

    def test_week13_real_write_wait_sale_commits(self):
        self.week13_real_write_wait(rollback=False)

    def test_week13_real_write_wait_sale_rolls_back(self):
        self.week13_real_write_wait(rollback=True)

    def test_concurrent_member_points_cannot_be_spent_twice(self):
        self.sql("UPDATE dbo.member SET points_balance=100 WHERE phone='13900000003'")
        previews = [self.service.preview(self.actor,self.payload(member='13900000003',points=100)) for _ in range(2)]
        results = self.concurrent_create(previews)
        self.assertEqual(sum(result[0]=='ok' for result in results),1)
        self.assertIn(('error','points_limit'),results)
        self.assertEqual(self.sql("SELECT points_balance FROM dbo.member WHERE phone='13900000003'"),[(17,)])

    def test_concurrent_different_goods_append_consistent_fund_chain(self):
        previews = [self.service.preview(self.actor,self.payload(goods=goods)) for goods in (3,4)]
        results = self.concurrent_create(previews)
        self.assertTrue(all(result[0]=='ok' for result in results),results)
        flows=self.sql("SELECT fund_before,fund_after,amount FROM dbo.fund_flow WHERE sale_id IN(SELECT id FROM dbo.sale WHERE no LIKE 'W7S%') ORDER BY id")
        self.assertEqual(flows[0][0],Decimal('555.30'))
        self.assertEqual(flows[0][1],flows[1][0])
        self.assertEqual(flows[1][1],Decimal('580.30'))

    def test_receipt_is_scoped_to_own_cashier_and_other_roles_denied(self):
        result=self.create_sale()
        self.assertEqual(self.dao.sale_get(self.actor,result['no'])['no'],result['no'])
        with self.assertRaises(AppError) as error:
            self.dao.sale_get(dict(self.actor,phone='13800000004'),result['no'])
        self.assertEqual(error.exception.status,404)
        for role in ('auth','inventory','manager'):
            connection=pyodbc.connect(self.connections[role],autocommit=True,timeout=5)
            try:
                cursor=connection.cursor()
                with self.assertRaises(pyodbc.Error) as error:
                    cursor.execute("EXEC api.usp_sale_catalog '13800000003',1")
                self.assertIn('(229)',str(error.exception))
                cursor.close()
            finally:
                connection.close()

    def test_database_rejects_malformed_lines_and_internal_access(self):
        connection=pyodbc.connect(self.connections['cashier'],autocommit=True,timeout=5)
        cursor=connection.cursor()
        try:
            for raw in ('{}','[]','[1]','[{"goods_id":3,"quantity":0}]',
                        '[{"goods_id":3,"quantity":1.5}]','[{"goods_id":3,"quantity":1},{"goods_id":3,"quantity":1}]',
                        '[{"goods_id":3,"quantity":1,"unit_price":0.01}]'):
                with self.subTest(raw=raw),self.assertRaises(pyodbc.Error) as error:
                    cursor.execute('EXEC api.usp_sale_quote ?,?,?,?,?',(self.actor['phone'],1,raw,None,0)).fetchall()
                self.assertIn('(52101)',str(error.exception))
            for sql in ('SELECT * FROM api.sale_request','SELECT NEXT VALUE FOR api.sale_number',
                        'DECLARE @q nvarchar(max); EXEC api.usp_sale_calculate N\'[]\',NULL,0,@q OUTPUT'):
                with self.subTest(sql=sql),self.assertRaises(pyodbc.Error) as error:
                    cursor.execute(sql).fetchall()
                self.assertIn('(229)',str(error.exception))
        finally:
            cursor.close()
            connection.close()
        self.assertEqual(self.snapshot(),self.baseline)

    def test_flask_sales_flow_csrf_session_actor_and_receipt(self):
        client=self.app.test_client()
        client.get('/auth/login')
        with client.session_transaction() as stored:
            csrf=stored['csrf_token']
        self.assertEqual(client.post('/auth/login',data=dict(phone=self.actor['phone'],password=self.password,csrf_token=csrf)).status_code,302)
        self.assertEqual(client.get('/sales/new').status_code,200)
        self.assertEqual(client.post('/api/sales/preview',json=self.payload()).status_code,403)
        with client.session_transaction() as stored:
            csrf=stored['csrf_token']
        preview=client.post('/api/sales/preview',json=dict(self.payload(),cashier_by='13800000001'),headers={'X-CSRF-Token':csrf})
        self.assertEqual(preview.status_code,200,preview.json)
        token=preview.json['data']['quote_token']
        result=client.post('/api/sales',json=dict(quote_token=token,cashier_by='13800000001'),headers={'X-CSRF-Token':csrf})
        self.assertEqual(result.status_code,200,result.json)
        self.assertEqual(result.json['data']['cashier_by'],self.actor['phone'])
        self.assertEqual(client.get('/sales/'+result.json['data']['no']).status_code,200)
        self.assertEqual(client.post('/api/sales',json={'quote_token':token},headers={'X-CSRF-Token':csrf}).json,result.json)
        for role,phone in (('店长','13800000001'),('库管','13800000002')):
            with client.session_transaction() as stored:
                stored['actor']=dict(phone=phone,role=role,session_version=1)
            self.assertEqual(client.get('/sales/new').status_code,403)

    def test_real_http_form_preview_confirm_receipt_and_repeat(self):
        import re
        from http.cookiejar import CookieJar
        from urllib.parse import urlencode
        from urllib.request import HTTPCookieProcessor, build_opener
        from werkzeug.serving import WSGIRequestHandler, make_server

        class QuietHandler(WSGIRequestHandler):
            def log_request(self, *arguments):
                pass

        server=make_server('127.0.0.1',0,self.app,request_handler=QuietHandler)
        thread=threading.Thread(target=server.serve_forever,daemon=True)
        thread.start()
        client=build_opener(HTTPCookieProcessor(CookieJar()))
        base=f'http://127.0.0.1:{server.server_port}'

        def read(path, data=None):
            body=urlencode(data).encode('utf-8') if data is not None else None
            with client.open(base+path,data=body,timeout=10) as response:
                return response.geturl(),response.read().decode('utf-8')

        def hidden(page, name):
            return re.search(r'name="'+name+r'" value="([^"]+)"',page).group(1)

        try:
            _,page=read('/auth/login')
            read('/auth/login',dict(phone=self.actor['phone'],password=self.password,csrf_token=hidden(page,'csrf_token')))
            _,page=read('/sales/new')
            _,preview=read('/sales/preview',dict(quantity_3=1,used_points=0,member_phone='',request_key=hidden(page,'request_key'),csrf_token=hidden(page,'csrf_token')))
            self.assertIn('应收：19.00',preview)
            confirmation=dict(quote_token=hidden(preview,'quote_token'),csrf_token=hidden(preview,'csrf_token'))
            url,receipt=read('/sales',confirmation)
            self.assertIn('销售完成',receipt)
            self.assertIn(self.actor['phone'],receipt)
            retry_url,retry_receipt=read('/sales',confirmation)
            self.assertEqual(retry_url,url)
            self.assertEqual(retry_receipt,receipt)
            self.assertEqual(self.sql("SELECT COUNT(*) FROM dbo.sale WHERE no LIKE 'W7S%'"),[(1,)])
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)

    def test_pickup_form_preview_confirms_and_replays_member_sale(self):
        receipt = self.dao.reservation_create(str(uuid4()), '13912345678', 'WEEKCOURSEPICKUPCASE', [
            dict(goods_id=3, quantity=2),
        ])
        client = self.app.test_client()
        client.get('/auth/login')
        with client.session_transaction() as session:
            csrf = session['csrf_token']
        self.assertEqual(client.post('/auth/login', data=dict(
            phone=self.actor['phone'], password=self.password, csrf_token=csrf)).status_code, 302)
        page = client.get('/pickups')
        self.assertEqual(page.status_code, 200)
        request_key = re.search(r'name="request_key" value="([^"]+)"', page.text).group(1)
        with client.session_transaction() as session:
            csrf = session['csrf_token']
        preview = client.post('/pickups/preview', data=dict(
            phone=receipt['phone'], code=receipt['code'], member_phone='13900000003',
            used_points='100', request_key=request_key, csrf_token=csrf))
        self.assertEqual(preview.status_code, 200)
        quote_token = re.search(r'name="quote_token" value="([^"]+)"', preview.text).group(1)
        confirmation = dict(quote_token=quote_token, csrf_token=csrf)
        first = client.post('/pickups', data=confirmation)
        replay = client.post('/pickups', data=confirmation)
        self.assertEqual(first.status_code, 303)
        self.assertEqual(replay.status_code, 303)
        self.assertEqual(first.location, replay.location)
        self.assertEqual(client.get(first.location).status_code, 200)
        self.assertEqual(self.sql("SELECT stock_total,reserved_qty FROM dbo.goods WHERE id=3"), [(8, 0)])
        self.assertEqual(self.sql("SELECT COUNT(*),MIN(paid_amount) FROM dbo.sale WHERE no LIKE 'W7S%'"),
                         [(1, Decimal('35.10'))])


if __name__=='__main__':
    unittest.main()
