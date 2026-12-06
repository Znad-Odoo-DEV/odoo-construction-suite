# -*- coding: utf-8 -*-
"""A contractor's company, one site store, a Consumption operation to the
site, and a project with an approved bill of quantities.

The company is made here with the generic chart, so the accounts the
valuation and the bills need are there whatever the test database holds.
Material is valued at average cost in real time.
"""
from odoo import Command, fields
from odoo.tests import TransactionCase


class ConstructionStoreCase(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        company = cls.env['res.company'].create({'name': "Cedar Contracting (store test)"})
        cls.env['account.chart.template']._load('generic_coa', company, install_demo=False)
        cls.env.user.company_ids = [Command.link(company.id)]
        # The test runs in this one company. Odoo 20's with_company() would
        # also keep every company of the admin enabled, which the test users
        # below do not have (core stock/tests/common.py does the same).
        cls.env = cls.env(context=dict(cls.env.context, allowed_company_ids=[company.id]))
        cls.company = company.with_env(cls.env)

        cls.warehouse = cls.env['stock.warehouse'].search(
            [('company_id', '=', company.id)], limit=1)
        cls.stock_location = cls.warehouse.lot_stock_id
        cls.units = cls.env.ref('uom.product_uom_unit')
        cls.consumption_account = cls.env['account.account'].create({
            'code': '510951', 'name': "Site Consumption (test)",
            'account_type': 'expense'})
        cls.site_location = cls.env['stock.location'].create({
            'name': "Site Consumption Cedar", 'usage': 'production',
            'company_id': company.id,
            'valuation_account_id': cls.consumption_account.id})
        cls.consumption_type = cls.env['stock.picking.type'].create({
            'name': "Consumption", 'code': 'outgoing', 'sequence_code': 'CONS',
            'warehouse_id': cls.warehouse.id, 'company_id': company.id,
            'default_location_src_id': cls.stock_location.id,
            'default_location_dest_id': cls.site_location.id,
            'analytic_costs': True})

        cls.category = cls.env['product.category'].create({
            'name': "Site Materials (test)", 'property_valuation': 'real_time',
            'property_cost_method': 'average'})
        cls.cement = cls.env['product.product'].create({
            'name': "Cement OPC (test)", 'is_storable': True,
            'categ_id': cls.category.id, 'uom_id': cls.units.id,
            'standard_price': 5.0})
        cls.vendor = cls.env['res.partner'].create(
            {'name': "Gulf Building Supplies (test)", 'is_company': True})

        plan, _other_plans = cls.env['account.analytic.plan']._get_all_plans()
        cls.analytic = cls.env['account.analytic.account'].create({
            'name': "Cedar Tower", 'plan_id': plan.id, 'company_id': company.id})
        cls.project = cls.env['project.project'].create({
            'name': "Cedar Tower", 'account_id': cls.analytic.id,
            'company_id': company.id})
        cls.boq = cls._make_boq(cls.project)
        cls.boq.action_approve()
        lines = cls.boq.line_ids
        cls.item_block = lines.filtered(lambda l: l.code == '3.01')
        cls.item_plaster = lines.filtered(lambda l: l.code == '3.02')

        cls.other_project = cls.env['project.project'].create({
            'name': "Harbour Villas", 'company_id': company.id})
        cls.other_boq = cls._make_boq(cls.other_project)
        cls.other_item = cls.other_boq.line_ids.filtered(lambda l: l.code == '3.01')

    @classmethod
    def _make_boq(cls, project):
        return cls.env['construction.boq'].create({
            'project_id': project.id,
            'company_id': cls.company.id,
            'currency_id': cls.company.currency_id.id,
            'section_ids': [Command.create({
                'name': "Block Works", 'code': '3',
                'line_ids': [
                    Command.create({
                        'name': "Blockwork 200 mm", 'code': '3.01',
                        'quantity': 900.0, 'unit_price': 60.0, 'cost_unit': 45.0}),
                    Command.create({
                        'name': "Internal plaster", 'code': '3.02', 'sequence': 20,
                        'quantity': 500.0, 'unit_price': 30.0, 'cost_unit': 20.0}),
                    Command.create({
                        'name': "Rates include scaffolding", 'sequence': 30,
                        'display_type': 'line_note'}),
                ],
            })],
        })

    # --- helpers ------------------------------------------------------------

    @classmethod
    def _put_in_stock(cls, product, quantity):
        cls.env['stock.quant'].with_context(inventory_mode=True).create({
            'product_id': product.id, 'location_id': cls.stock_location.id,
            'inventory_quantity': quantity,
        }).action_apply_inventory()

    def _consumption(self, quantity=4.0, item=None, project=None, product=None):
        product = product or self.cement
        picking = self.env['stock.picking'].create({
            'picking_type_id': self.consumption_type.id,
            'location_id': self.stock_location.id,
            'location_dest_id': self.site_location.id,
            'project_id': (project or self.project).id,
            'move_ids': [Command.create({
                'product_id': product.id,
                'product_uom_qty': quantity,
                'uom_id': product.uom_id.id,
                'location_id': self.stock_location.id,
                'location_dest_id': self.site_location.id,
                'construction_boq_line_id': item.id if item else False,
            })],
        })
        picking.action_confirm()
        picking.action_assign()
        return picking

    def _return(self, picking, quantity):
        # Odoo 20 has no return wizard: the return is a draft picking.
        returned = self.env['stock.picking'].browse(
            picking.action_return()['res_id'])
        returned.move_ids.product_uom_qty = quantity
        returned.action_confirm()
        returned.action_assign()
        return returned

    def _bill_from(self, order):
        order.action_create_invoice()
        bill = order.invoice_ids
        bill.invoice_date = fields.Date.today()
        bill.action_post()
        return bill

    def _report(self, item):
        self.env.flush_all()
        Report = self.env['construction.boq.cost.report']
        Report.invalidate_model()
        return Report.search([('boq_line_id', '=', item.id)])
