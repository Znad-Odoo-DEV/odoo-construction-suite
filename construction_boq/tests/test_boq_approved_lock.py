# -*- coding: utf-8 -*-
from unittest.mock import patch

from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged

from odoo.addons.construction_boq.models.construction_boq import ConstructionBoq


@tagged('post_install', '-at_install')
class TestBoqApprovedLock(TransactionCase):
    """An approved bill keeps its quantities and rates; the budget stays open
    and every change of it leaves a note on the bill."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.manager = cls.env['res.users'].with_context(
            no_reset_password=True).create({
                'name': 'Lock Manager', 'login': 'lock_manager',
                'group_ids': [Command.set([
                    cls.env.ref('base.group_user').id,
                    cls.env.ref('construction_project.group_project_manager').id])]})
        cls.project = cls.env['project.project'].create({
            'name': "Cedar Tower", 'is_construction': True})
        cls.boq = cls.env['construction.boq'].create({
            'project_id': cls.project.id,
            'company_id': cls.company.id,
            'currency_id': cls.company.currency_id.id,
            'section_ids': [Command.create({
                'name': "Block Works", 'code': '3',
                'line_ids': [
                    Command.create({'name': "Blockwork 200 mm", 'code': '3.01',
                                    'quantity': 900.0, 'unit_price': 60.0}),
                    Command.create({'name': "Plaster", 'code': '3.02',
                                    'quantity': 100.0, 'unit_price': 20.0}),
                ],
            })],
        })
        cls.item, cls.item2 = cls.boq.line_ids.sorted('code')

    def _vo(self, state):
        vo = self.env['construction.request'].create({
            'request_type_id': self.env.ref('construction_requests.request_type_vo').id,
            'project_id': self.project.id,
            'company_id': self.company.id,
            'description': "VO extra tiling",
            'amount': 4000.0,
        })
        vo.action_submit()
        if state == 'approved':
            vo.write({'state': 'approved'})
        return vo

    def _variation_item(self, vo):
        action = self.boq.action_add_variation_items()
        return self.env['construction.boq.line'].with_context(action['context']).create({
            'name': "Porcelain tiling", 'code': 'VO1.01', 'quantity': 40.0,
            'unit_price': 100.0, 'vo_request_id': vo.id})

    def test_draft_bill_is_free(self):
        self.item.with_user(self.manager).write(
            {'quantity': 10.0, 'unit_price': 5.0, 'name': "Changed"})
        self.assertEqual(self.item.quantity, 10.0)
        self.item2.with_user(self.manager).unlink()
        self.assertFalse(self.item2.exists())

    def test_manager_cannot_reprice_an_approved_bill(self):
        self.boq.action_approve()
        item = self.item.with_user(self.manager)
        for vals in ({'quantity': 1.0}, {'unit_price': 1.0},
                     {'name': "Other"}, {'code': '9.99'},
                     {'uom_id': self.env.ref('uom.product_uom_meter').id}):
            with self.assertRaises(UserError, msg=str(vals)):
                item.write(vals)
        with self.assertRaises(UserError):
            item.unlink()
        self.assertEqual(self.item.quantity, 900.0)
        self.assertEqual(self.item.unit_price, 60.0)
        self.assertTrue(self.item.exists())
        # an install or upgrade (or sudo) still works
        self.item.with_context(install_mode=True).write({'quantity': 901.0})
        self.assertEqual(self.item.quantity, 901.0)

    def test_budget_changes_are_noted_in_the_chatter(self):
        self.boq.action_approve()
        before = self.boq.message_ids
        lines = (self.item + self.item2).with_user(self.manager)
        lines.write({'cost_unit': 45.0})
        notes = self.boq.message_ids - before
        self.assertEqual(len(notes), 1, "one note per write call")
        body = notes.body
        self.assertIn("3.01", body)
        self.assertIn("3.02", body)
        self.assertIn("budget rate 0.00 \u2192 45.00", body)
        self.assertEqual(self.item.cost_unit, 45.0)
        self.item.with_user(self.manager).write({'labour_hours_rate': 2.5})
        self.assertIn("2.5000", (self.boq.message_ids - before - notes).body)
        # no change, no note
        count = len(self.boq.message_ids)
        self.item.with_user(self.manager).write({'cost_unit': 45.0})
        self.assertEqual(len(self.boq.message_ids), count)

    def test_draft_budget_change_leaves_no_note(self):
        count = len(self.boq.message_ids)
        self.item.write({'cost_unit': 12.0})
        self.assertEqual(len(self.boq.message_ids), count)

    def test_pending_vo_item_editable_approved_vo_item_locked(self):
        self.boq.action_approve()
        vo = self._vo('pending')
        item = self._variation_item(vo)
        item.with_user(self.manager).write({'quantity': 50.0, 'unit_price': 90.0})
        self.assertEqual(item.quantity, 50.0)
        vo.write({'state': 'approved'})
        with self.assertRaises(UserError):
            item.with_user(self.manager).write({'quantity': 60.0})
        with self.assertRaises(UserError):
            item.with_user(self.manager).unlink()
        item.with_user(self.manager).write({'cost_unit': 70.0})
        self.assertEqual(item.cost_unit, 70.0)

    def test_reset_to_draft_refused_with_blockers(self):
        self.boq.action_approve()
        with patch.object(ConstructionBoq, '_construction_revision_blockers',
                          lambda self: ["approved measurements"]):
            with self.assertRaises(UserError) as cm:
                self.boq.action_reset_to_draft()
        self.assertIn("approved measurements", str(cm.exception))
        self.assertIn("Variation", str(cm.exception))
        self.assertEqual(self.boq.state, 'approved')
        self.boq.action_reset_to_draft()
        self.assertEqual(self.boq.state, 'draft')
        self.item.write({'quantity': 5.0})
