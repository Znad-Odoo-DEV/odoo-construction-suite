# -*- coding: utf-8 -*-
from odoo import Command
from odoo.exceptions import AccessError
from odoo.tests import tagged
from odoo.tests.common import TransactionCase
from odoo.tools import mute_logger
from psycopg2 import IntegrityError


@tagged('post_install', '-at_install')
class TestBoqMaterial(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.project = cls.env['project.project'].create({'name': "Cedar Tower"})
        cls.other_project = cls.env['project.project'].create({'name': "Marina"})
        cls.units = cls.env.ref('uom.product_uom_unit')
        cls.cement = cls._product("Cement OPC (test)")
        cls.sand = cls._product("Sand (test)")
        cls.boq = cls._make_boq(cls.project)
        cls.block_item = cls.boq.line_ids.filtered(lambda l: l.code == '3.01')
        cls.plaster_item = cls.boq.line_ids.filtered(lambda l: l.code == '3.02')
        cls.Material = cls.env['construction.boq.material']

    @classmethod
    def _product(cls, name):
        return cls.env['product.product'].create({
            'name': name, 'type': 'consu', 'uom_id': cls.units.id})

    @classmethod
    def _make_boq(cls, project):
        return cls.env['construction.boq'].create({
            'project_id': project.id,
            'company_id': cls.company.id,
            'currency_id': cls.company.currency_id.id,
            'section_ids': [Command.create({
                'name': "Block Works", 'code': '3',
                'line_ids': [
                    Command.create({'name': "Blockwork 200 mm", 'code': '3.01',
                                    'quantity': 1200.0, 'unit_price': 60.0}),
                    Command.create({'name': "Internal plaster", 'code': '3.02',
                                    'sequence': 20, 'quantity': 500.0,
                                    'unit_price': 30.0}),
                ],
            })],
        })

    def _add(self, item, product, quantity):
        return self.Material.create({
            'boq_line_id': item.id, 'product_id': product.id,
            'quantity': quantity})

    def test_budget_sums_across_lines(self):
        self._add(self.block_item, self.cement, 100.0)
        self._add(self.plaster_item, self.cement, 40.0)
        self._add(self.plaster_item, self.sand, 7.0)
        self.boq.action_approve()
        budget = self.Material.construction_material_budget
        self.assertEqual(budget(self.project.id, self.cement.id), 140.0)
        self.assertEqual(
            budget(self.project.id, self.cement.id, self.plaster_item.id), 40.0)
        self.assertEqual(budget(self.other_project.id, self.cement.id), 0.0)
        many = self.Material.construction_material_budgets(
            self.project.id, [self.cement.id, self.sand.id])
        self.assertEqual(many, {self.cement.id: 140.0, self.sand.id: 7.0})

    def test_only_approved_bill_counts(self):
        self._add(self.block_item, self.cement, 100.0)
        budget = self.Material.construction_material_budget
        self.assertEqual(budget(self.project.id, self.cement.id), 0.0,
                         "a draft bill budgets nothing")
        self.boq.action_approve()
        self.assertEqual(budget(self.project.id, self.cement.id), 100.0)
        # the revision (copy) is a draft: still the first one that counts
        self.boq.action_new_revision()
        new = self.env['construction.boq'].search(
            [('project_id', '=', self.project.id), ('state', '=', 'draft')])
        new.line_ids.material_ids.quantity = 250.0
        self.assertEqual(budget(self.project.id, self.cement.id), 100.0)
        new.action_approve()
        self.assertEqual(self.boq.state, 'superseded')
        self.assertEqual(budget(self.project.id, self.cement.id), 250.0,
                         "the superseded bill no longer counts")

    def test_variant_precision(self):
        attribute = self.env['product.attribute'].create({
            'name': "Thickness (test)",
            'value_ids': [Command.create({'name': "100"}),
                          Command.create({'name': "200"})],
        })
        template = self.env['product.template'].create({
            'name': "Block (test)", 'type': 'consu', 'uom_id': self.units.id,
            'attribute_line_ids': [Command.create({
                'attribute_id': attribute.id,
                'value_ids': [Command.set(attribute.value_ids.ids)],
            })],
        })
        variants = template.product_variant_ids
        self.assertEqual(len(variants), 2)
        self._add(self.block_item, variants[0], 30.0)
        self.boq.action_approve()
        budget = self.Material.construction_material_budget
        self.assertEqual(budget(self.project.id, variants[0].id), 30.0)
        self.assertEqual(budget(self.project.id, variants[1].id), 0.0)

    def test_materials_follow_new_revision(self):
        self._add(self.block_item, self.cement, 100.0)
        self._add(self.block_item, self.sand, 12.0)
        self.boq.action_approve()
        self.boq.action_new_revision()
        new = self.env['construction.boq'].search(
            [('project_id', '=', self.project.id), ('id', '!=', self.boq.id)])
        copied = new.line_ids.filtered(lambda l: l.code == '3.01')
        self.assertNotEqual(copied, self.block_item)
        self.assertEqual(
            sorted(copied.material_ids.mapped('quantity')), [12.0, 100.0])
        self.assertEqual(copied.material_count, 2)
        self.assertEqual(len(self.block_item.material_ids), 2)

    def test_unique_product_per_line(self):
        self._add(self.block_item, self.cement, 1.0)
        with self.assertRaises(IntegrityError), mute_logger('odoo.sql_db'), \
                self.cr.savepoint():
            self._add(self.block_item, self.cement, 2.0)

    def test_access(self):
        reader = self.env['res.users'].create({
            'name': "Reader", 'login': "boq_mat_reader",
            'group_ids': [Command.link(
                self.env.ref('construction_project.group_project_reader').id)]})
        manager = self.env['res.users'].create({
            'name': "Manager", 'login': "boq_mat_manager",
            'group_ids': [Command.link(
                self.env.ref('construction_project.group_project_manager').id)]})
        material = self._add(self.block_item, self.cement, 10.0)
        self.assertEqual(material.with_user(reader).quantity, 10.0)
        with self.assertRaises(AccessError):
            material.with_user(reader).write({'quantity': 99.0})
        with self.assertRaises(AccessError):
            self.Material.with_user(reader).create({
                'boq_line_id': self.block_item.id,
                'product_id': self.sand.id, 'quantity': 1.0})
        material.with_user(manager).write({'quantity': 20.0})
        self.assertEqual(material.quantity, 20.0)
        # editable after approval, no re-approval
        self.boq.action_approve()
        material.with_user(manager).write({'quantity': 25.0})
        self.assertEqual(self.boq.state, 'approved')
        material.with_user(manager).unlink()

    def test_portal_cannot_read_figures(self):
        self._add(self.block_item, self.cement, 10.0)
        self.boq.action_approve()
        portal = self.env['res.users'].create({
            'name': "Portal", 'login': "boq_mat_portal",
            'group_ids': [Command.link(self.env.ref('base.group_portal').id)]})
        stock_user = self.env['res.users'].create({
            'name': "Storekeeper", 'login': "boq_mat_stock",
            'group_ids': [Command.link(self.env.ref('stock.group_stock_user').id)]})
        with self.assertRaises(AccessError):
            self.Material.with_user(portal).construction_material_budget(
                self.project.id, self.cement.id)
        with self.assertRaises(AccessError):
            self.Material.with_user(portal).construction_material_budgets(
                self.project.id, [self.cement.id])
        self.assertEqual(self.Material.with_user(stock_user).construction_material_budget(
            self.project.id, self.cement.id), 10.0)
