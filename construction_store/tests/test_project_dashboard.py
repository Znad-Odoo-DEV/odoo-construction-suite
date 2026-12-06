# -*- coding: utf-8 -*-
"""The Progress and Planning dashboard's single call.

A small job of its own: two bills (A and B), item A1 with cement as a
material, A2 without a rate or a material, B1 priced and with no material.
Sand worth 20 is issued on A1, sand worth 1000 on B1 (priced at 800, so over
budget), and a cement consumption on A1 waits for an engineer.
"""
from odoo import Command, fields
from odoo.exceptions import AccessError
from odoo.tests import new_test_user, tagged

from .common import ConstructionStoreCase


@tagged('post_install', '-at_install', 'construction_store')
class TestProjectDashboard(ConstructionStoreCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        company = cls.company
        users = dict(company_id=company.id,
                     company_ids=[Command.set(company.ids)])
        cls.manager = new_test_user(
            env, 'dash_manager', 'project.group_project_user,construction_project.group_project_manager',
            **users)
        cls.engineer = new_test_user(
            env, 'dash_engineer', 'project.group_project_user,construction_project.group_project_engineer',
            **users)
        cls.reader = new_test_user(
            env, 'dash_reader', 'project.group_project_user,construction_project.group_project_reader',
            **users)
        cls.clerk = new_test_user(env, 'dash_clerk', 'base.group_user', **users)

        cls.dash_project = env['project.project'].create({
            'name': "Dash Tower", 'company_id': company.id})
        cls.warehouse.lot_stock_id.construction_project_id = cls.dash_project
        work_type = env['construction.work.type'].create({'name': "Dash Works"})
        boq = env['construction.boq'].create({
            'project_id': cls.dash_project.id, 'company_id': company.id,
            'currency_id': company.currency_id.id,
            'section_ids': [
                Command.create({'name': "Bill A", 'code': 'A', 'line_ids': [
                    Command.create({
                        'name': "Item A1", 'code': 'A1', 'quantity': 100.0,
                        'unit_price': 50.0, 'cost_unit': 40.0,
                        'work_type_id': work_type.id}),
                    Command.create({
                        'name': "Item A2", 'code': 'A2', 'sequence': 20,
                        'quantity': 20.0, 'unit_price': 10.0,
                        'cost_unit': 0.0, 'work_type_id': work_type.id}),
                ]}),
                Command.create({'name': "Bill B", 'code': 'B', 'line_ids': [
                    Command.create({
                        'name': "Item B1", 'code': 'B1', 'quantity': 10.0,
                        'unit_price': 100.0, 'cost_unit': 80.0}),
                ]}),
            ],
        })
        boq.action_approve()
        lines = boq.line_ids
        cls.a1 = lines.filtered(lambda l: l.code == 'A1')
        cls.b1 = lines.filtered(lambda l: l.code == 'B1')
        env['construction.boq.material'].create({
            'boq_line_id': cls.a1.id, 'product_id': cls.cement.id,
            'quantity': 60.0})

        cls.sand = env['product.product'].create({
            'name': "Sand (dash test)", 'is_storable': True,
            'categ_id': cls.category.id, 'uom_id': cls.units.id,
            'standard_price': 2.0})
        cls._put_in_stock(cls.sand, 1000.0)
        cls._put_in_stock(cls.cement, 100.0)
        for quantity, item in ((10.0, cls.a1), (500.0, cls.b1)):
            picking = cls._consumption_of(quantity, item, cls.sand)
            picking.button_validate()
        cls.waiting = cls._consumption_of(4.0, cls.a1, cls.cement)
        cls.waiting.with_user(new_test_user(
            env, 'dash_keeper', 'construction_store.group_site_storekeeper',
            construction_warehouse_ids=[Command.set(cls.warehouse.ids)], **users),
        ).button_validate()
        cls.env.flush_all()

    @classmethod
    def _consumption_of(cls, quantity, item, product):
        # _consumption only reads class-level fixtures, so the class serves.
        return ConstructionStoreCase._consumption(
            cls, quantity=quantity, item=item, project=cls.dash_project,
            product=product)

    def _data(self, user=None, **kwargs):
        model = self.env['construction.project.dashboard']
        kwargs.setdefault('project_ids', [self.dash_project.id])
        return (model.with_user(user) if user else model).get_dashboard_data(
            **kwargs)

    def test_kpis(self):
        data = self._data(self.manager)
        kpis = data['kpis']
        # The filter still offers the other projects; the figures are this one's.
        self.assertIn({'id': self.dash_project.id, 'name': "Dash Tower"},
                      data['projects'])
        self.assertIn(self.project.id, [p['id'] for p in data['projects']])
        self.assertEqual(data['filters']['project_ids'], [self.dash_project.id])
        self.assertEqual(kpis['boq_value'], 6200.0)
        self.assertEqual(kpis['budget_cost'], 4800.0)
        # On the priced items only: A2 has no budget rate, so its 200 of
        # selling value is not counted as profit (6000 - 4800) / 6000.
        self.assertEqual(kpis['margin_pct'], 20.0)
        self.assertEqual(kpis['margin_amount'], 1200.0)
        self.assertEqual(kpis['actual_cost'], 1020.0)
        self.assertEqual(kpis['actual_pct_of_budget'], 21.3)
        self.assertEqual(kpis['materials_issued'], 1020.0)
        self.assertEqual(kpis['purchases'], 0.0)
        self.assertEqual(kpis['consumptions_waiting'], 1)
        self.assertEqual(kpis['items_no_rate'], 1)
        self.assertEqual(kpis['items_no_material'], 2)
        self.assertEqual(kpis['items_over_budget'], 1)
        self.assertEqual(data['currency']['digits'],
                         self.company.currency_id.decimal_places)

    def test_a_pending_variation_is_not_in_the_boq_value(self):
        boq = self.dash_project.construction_boq_ids.filtered(
            lambda b: b.state == 'approved')
        request = self.env['construction.request'].create({
            'request_type_id': self.env.ref('construction_requests.request_type_vo').id,
            'project_id': self.dash_project.id,
            'company_id': self.company.id,
            'description': "VO-01 extra works", 'amount': 1000.0})
        request.action_submit()
        action = boq.action_add_variation_items()
        self.env['construction.boq.line'].with_context(action['context']).create({
            'name': "Extra works", 'code': 'VO1.01', 'quantity': 10.0,
            'unit_price': 100.0, 'cost_unit': 80.0,
            'vo_request_id': request.id})
        self.env.flush_all()
        kpis = self._data(self.manager)['kpis']
        self.assertEqual(kpis['boq_value'], 6200.0)
        self.assertEqual(kpis['budget_cost'], 4800.0)
        request.write({'state': 'approved'})
        self.env.flush_all()
        kpis = self._data(self.manager)['kpis']
        self.assertEqual(kpis['boq_value'], 7200.0)
        self.assertEqual(kpis['budget_cost'], 5600.0)

    def test_blocks(self):
        data = self._data(self.manager)
        by_type = {row['name']: row for row in data['by_work_type']}
        self.assertEqual(by_type["Dash Works"]['boq_value'], 5200.0)
        self.assertEqual(by_type["Dash Works"]['budget_cost'], 4000.0)
        self.assertEqual(by_type["Dash Works"]['actual_cost'], 20.0)
        other = [r for n, r in by_type.items() if n != "Dash Works"]
        self.assertEqual(len(other), 1)
        self.assertEqual(other[0]['actual_cost'], 1000.0)

        self.assertEqual(len(data['monthly']), 12)
        this_month = fields.Date.today().strftime('%Y-%m')
        self.assertEqual(data['monthly'][-1]['month'], this_month)
        self.assertEqual(data['monthly'][-1]['materials'], 1020.0)
        self.assertEqual(data['monthly'][0]['materials'], 0.0)

        [top] = data['top_materials']
        self.assertEqual(top['product_id'], self.cement.id)
        self.assertEqual(top['budget'], 60.0)
        self.assertEqual(top['issued'], 0.0)

        [over] = data['over_budget_items']
        self.assertEqual(over['id'], self.b1.id)
        self.assertEqual(over['budget'], 800.0)
        self.assertEqual(over['actual'], 1000.0)
        self.assertEqual(over['used_pct'], 125.0)

    def test_alerts_and_drill(self):
        data = self._data(self.manager)
        alerts = {a['key']: a for a in data['alerts']}
        self.assertEqual(set(alerts), {
            'items_over_budget', 'consumptions_waiting', 'items_no_rate',
            'items_no_material'})
        self.assertEqual(
            [a['level'] for a in data['alerts']],
            ['danger', 'warning', 'warning', 'info'])
        self.assertEqual(alerts['consumptions_waiting']['count'], 1)
        self.assertEqual(alerts['items_no_material']['count'], 2)
        for alert in data['alerts']:
            action = alert['action']
            self.assertEqual(set(action), {'res_model', 'domain', 'name'})
            records = self.env[action['res_model']].search(action['domain'])
            self.assertEqual(len(records), alert['count'])
        self.assertEqual(
            self.env['stock.picking'].search(
                alerts['consumptions_waiting']['action']['domain']),
            self.waiting)
        # The drill-downs of the optional modules (subcontract certificates,
        # measurements and programme) come only where they are installed.
        optional = {'subcontract_certified', 'earned_value', 'planned_value'}
        self.assertEqual(set(data['drill']) - optional, {
            'boq_value', 'budget_cost', 'actual_cost', 'materials_issued',
            'purchases', 'consumptions_waiting', 'items_no_rate',
            'items_no_material', 'items_over_budget'})
        for action in data['drill'].values():
            self.env[action['res_model']].search(action['domain'])

    def test_date_range_limits_money_that_moves(self):
        data = self._data(self.manager, date_from='2000-01-01',
                          date_to='2000-12-31')
        self.assertEqual(data['kpis']['materials_issued'], 0.0)
        self.assertEqual(len(data['monthly']), 12)
        self.assertEqual(data['kpis']['boq_value'], 6200.0)

    def test_reader_gets_no_budget(self):
        data = self._data(self.reader)
        kpis = data['kpis']
        self.assertEqual(kpis['boq_value'], 6200.0)
        self.assertEqual(kpis['budget_cost'], 0.0)
        self.assertIsNone(kpis['margin_pct'])
        self.assertIsNone(kpis['actual_pct_of_budget'])
        self.assertEqual(data['over_budget_items'], [])
        self.assertEqual(kpis['items_over_budget'], 0)
        self.assertEqual(kpis['items_no_rate'], 0)
        for row in data['by_work_type']:
            self.assertEqual(row['budget_cost'], 0.0)
        for row in data['top_materials']:
            self.assertEqual(row['budget'], 0.0)
        self.assertNotIn('items_no_rate', {a['key'] for a in data['alerts']})

    def test_engineer_sees_budget(self):
        data = self._data(self.engineer)
        self.assertEqual(data['kpis']['budget_cost'], 4800.0)
        self.assertEqual(data['kpis']['items_over_budget'], 1)

    def test_without_the_reader_group_is_refused(self):
        with self.assertRaises(AccessError):
            self._data(self.clerk)

    def test_a_project_the_user_cannot_read_is_never_returned(self):
        self.dash_project.privacy_visibility = 'followers'
        self.env.flush_all()
        data = self._data(self.reader)
        self.assertNotIn(self.dash_project.id, [p['id'] for p in data['projects']])
        self.assertEqual(data['filters']['project_ids'], [])
        self.assertEqual(data['kpis']['boq_value'], 0.0)
        data = self._data(self.reader, project_ids=False)
        self.assertNotIn(self.dash_project.id,
                         [p['id'] for p in data['projects']])
        self.assertEqual(data['kpis']['consumptions_waiting'], 0)

    def test_without_project_ids_every_project_with_a_bill(self):
        data = self._data(self.manager, project_ids=False)
        ids = {p['id'] for p in data['projects']}
        self.assertIn(self.dash_project.id, ids)
        self.assertIn(self.project.id, ids)
