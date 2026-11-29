# -*- coding: utf-8 -*-
from odoo import Command
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import Form, tagged
from odoo.tests.common import TransactionCase


@tagged('post_install', '-at_install')
class TestBoqMaterialNorm(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.project = cls.env['project.project'].create({'name': "Cedar Tower"})
        cls.m2 = cls.env.ref('uom.product_uom_unit')
        cls.painting = cls.env['construction.work.type'].create({'name': "Painting (test)"})
        cls.blockwork = cls.env['construction.work.type'].create({'name': "Blockwork (test)"})
        cls.primer = cls._product("Primer PVA (test)")
        cls.emulsion = cls._product("Emulsion (test)")
        cls.cement = cls._product("Cement (test)")
        cls.boq = cls.env['construction.boq'].create({
            'project_id': cls.project.id,
            'company_id': cls.company.id,
            'currency_id': cls.company.currency_id.id,
            'section_ids': [
                Command.create({
                    'name': "Finishes", 'code': '7', 'work_type_id': cls.painting.id,
                    'line_ids': [
                        Command.create({'name': "Internal paint", 'code': '7.01',
                                        'quantity': 1000.0, 'unit_price': 25.0}),
                        Command.create({'name': "Ceiling paint", 'code': '7.02',
                                        'sequence': 20, 'quantity': 400.0,
                                        'unit_price': 20.0}),
                    ],
                }),
                Command.create({
                    'name': "Blocks", 'code': '3', 'work_type_id': cls.blockwork.id,
                    'line_ids': [Command.create({'name': "Blockwork", 'code': '3.01',
                                                 'quantity': 500.0, 'unit_price': 60.0})],
                }),
            ],
        })
        lines = cls.boq.line_ids
        cls.wall = lines.filtered(lambda l: l.code == '7.01')
        cls.ceiling = lines.filtered(lambda l: l.code == '7.02')
        cls.blocks = lines.filtered(lambda l: l.code == '3.01')
        cls.norm = cls.env['construction.boq.material.norm'].create({
            'name': "Internal paint, 2 coats",
            'work_type_id': cls.painting.id,
            'line_ids': [
                Command.create({'product_id': cls.primer.id, 'rate': 0.006,
                                'waste_percent': 5.0}),
                Command.create({'product_id': cls.emulsion.id,
                                'formula': "ceil(qty * 0.12 * 2 / 18)"}),
            ],
        })
        cls.Material = cls.env['construction.boq.material']

    @classmethod
    def _product(cls, name):
        return cls.env['product.product'].create({'name': name, 'type': 'consu'})

    def _apply(self, items, norm=None, user=None):
        env = self.env(user=user) if user else self.env
        wizard = env['construction.boq.material.norm.apply'].with_context(
            active_model='construction.boq.line', active_ids=items.ids).create(
            {'norm_id': (norm or self.norm).id})
        return wizard.action_apply()

    def _material(self, item, product):
        return self.Material.search(
            [('boq_line_id', '=', item.id), ('product_id', '=', product.id)])

    def test_rate_waste_and_formula(self):
        self._apply(self.wall)
        primer = self._material(self.wall, self.primer)
        self.assertAlmostEqual(primer.quantity, 1000 * 0.006 * 1.05)
        self.assertEqual(primer.norm_line_id, self.norm.line_ids[0])
        emulsion = self._material(self.wall, self.emulsion)
        self.assertEqual(emulsion.quantity, 14.0, "ceil(1000 * 0.24 / 18) = ceil(13.33)")
        # The item's quantity drives the materials.
        self.wall.quantity = 2000.0
        self.assertAlmostEqual(primer.quantity, 2000 * 0.006 * 1.05)
        self.assertEqual(emulsion.quantity, 27.0)

    def test_typed_quantity_is_kept(self):
        material = self.Material.create({
            'boq_line_id': self.blocks.id, 'product_id': self.cement.id, 'quantity': 75.0})
        self.blocks.quantity = 900.0
        self.assertEqual(material.quantity, 75.0)
        material.rate = 0.1
        self.assertAlmostEqual(material.quantity, 90.0)

    def test_reapply_updates_without_duplicates(self):
        typed = self.Material.create({
            'boq_line_id': self.wall.id, 'product_id': self.cement.id, 'quantity': 3.0})
        self._apply(self.wall)
        self.norm.line_ids[0].rate = 0.01
        self._apply(self.wall)
        self.assertEqual(len(self.wall.material_ids), 3)
        self.assertAlmostEqual(self._material(self.wall, self.primer).quantity, 1000 * 0.01 * 1.05)
        self.assertEqual(typed.quantity, 3.0, "a material the norm does not list stays")

    def test_norm_offers_items_of_its_work_type(self):
        wizard = Form(self.env['construction.boq.material.norm.apply'].with_context(
            active_model='construction.boq', active_id=self.boq.id))
        wizard.norm_id = self.norm
        self.assertEqual({line.id for line in wizard.line_ids},
                         set((self.wall | self.ceiling).ids),
                         "the painting items, not the blockwork")

    def test_items_of_two_bills_are_refused(self):
        other = self.boq.copy()
        with self.assertRaises(UserError):
            self._apply(self.wall | other.line_ids.filtered(lambda l: l.code == '7.01'))

    def test_bad_formula_is_refused(self):
        line = self.norm.line_ids[1]
        for formula in ("qty * ", "__import__('os').getcwd()", "qty - 10",
                        "'many'", "unknown * 2"):
            with self.subTest(formula=formula), self.assertRaises(ValidationError):
                line.formula = formula
                line.flush_recordset()

    def test_revision_follows_quantity(self):
        self._apply(self.wall | self.ceiling)
        self.boq.action_approve()
        self.boq.action_new_revision()
        new = self.env['construction.boq'].search(
            [('project_id', '=', self.project.id), ('state', '=', 'draft')])
        new_wall = new.line_ids.filtered(lambda l: l.code == '7.01')
        new_wall.quantity = 1500.0
        primer = new_wall.material_ids.filtered(lambda m: m.product_id == self.primer)
        self.assertAlmostEqual(primer.quantity, 1500 * 0.006 * 1.05)
        self.assertAlmostEqual(self._material(self.wall, self.primer).quantity, 1000 * 0.006 * 1.05)

    def test_budget_reads_computed_quantity(self):
        self._apply(self.wall | self.ceiling)
        self.boq.action_approve()
        budget = self.Material.construction_material_budget(self.project.id, self.primer.id)
        self.assertAlmostEqual(budget, (1000 + 400) * 0.006 * 1.05)

    def test_access(self):
        group = self.env.ref
        engineer = self.env['res.users'].create({
            'name': "Engineer", 'login': 'boq_norm_engineer',
            'group_ids': [Command.link(group('construction_project.group_project_engineer').id)]})
        reader = self.env['res.users'].create({
            'name': "Reader", 'login': 'boq_norm_reader',
            'group_ids': [Command.link(group('construction_project.group_project_reader').id)]})
        # The engineer keeps the norms and applies them; he cannot edit the items.
        norm = self.env['construction.boq.material.norm'].with_user(engineer).create({
            'name': "Ceiling", 'line_ids': [Command.create(
                {'product_id': self.primer.id, 'rate': 0.004})]})
        norm.line_ids.formula = "qty * rate * 2"
        self._apply(self.ceiling, norm=norm, user=engineer)
        self.assertAlmostEqual(self._material(self.ceiling, self.primer).quantity, 3.2)
        with self.assertRaises(AccessError):
            self.ceiling.with_user(engineer).write({'quantity': 1.0})
        # A reader reads both and changes neither.
        self.assertEqual(norm.with_user(reader).name, "Ceiling")
        with self.assertRaises(AccessError):
            norm.with_user(reader).write({'name': "x"})
        with self.assertRaises(AccessError):
            self._apply(self.wall, user=reader)
