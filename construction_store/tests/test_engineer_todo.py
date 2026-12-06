# -*- coding: utf-8 -*-
"""Sending a consumption for approval gives the site engineer one To-Do.

The To-Do goes to the project manager when he is a Site / Planning Engineer,
else to nobody; it sends no mail and no inbox notice, the approval marks it
done without a message, and cancelling the transfer removes it.
"""
from odoo import Command, fields
from odoo.exceptions import AccessError
from odoo.tests import new_test_user, tagged

from .common import ConstructionStoreCase


@tagged('post_install', '-at_install', 'construction_store')
class TestEngineerTodo(ConstructionStoreCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._put_in_stock(cls.cement, 100.0)
        cls.env['construction.boq.material'].create({
            'boq_line_id': cls.item_block.id, 'product_id': cls.cement.id,
            'quantity': 60.0})

        company = cls.company
        users = dict(company_id=company.id, company_ids=[Command.set(company.ids)])
        cls.keeper = new_test_user(
            cls.env, 'todo_keeper', 'construction_store.group_site_storekeeper',
            construction_warehouse_ids=[Command.set(cls.warehouse.ids)], **users)
        cls.manager = new_test_user(
            cls.env, 'todo_manager',
            'project.group_project_user,construction_project.group_project_engineer', **users)
        cls.clerk = new_test_user(cls.env, 'todo_clerk', 'base.group_user', **users)
        cls.project.user_id = cls.manager
        cls.todo_type = cls.env.ref('mail.mail_activity_data_todo')

    def _sent(self, quantity=4.0):
        """A cement consumption the storekeeper sent for approval."""
        picking = self._consumption(quantity=quantity, item=self.item_block)
        action = picking.with_user(self.keeper).button_validate()
        self.assertEqual(action['tag'], 'display_notification')
        return picking

    def _mail_counts(self):
        self.env.flush_all()
        return (self.env['mail.message'].search_count([]),
                self.env['mail.mail'].search_count([]),
                self.env['mail.notification'].search_count([]))

    def test_the_project_manager_gets_one_todo_and_no_mail(self):
        picking = self._consumption(quantity=4.0, item=self.item_block)
        before = self._mail_counts()
        picking.with_user(self.keeper).button_validate()
        activity = picking.construction_engineer_activity_id
        self.assertEqual(picking.activity_ids, activity)
        self.assertEqual(activity.user_id, self.manager)
        self.assertEqual(activity.activity_type_id, self.todo_type)
        self.assertEqual(activity.summary, "Approve the consumption")
        self.assertEqual(activity.date_deadline, fields.Date.context_today(activity))
        # Silent: no "assigned to you" message, mail or inbox notice.
        self.assertEqual(self._mail_counts(), before)

        # Validating again keeps the one To-Do.
        picking.with_user(self.keeper).button_validate()
        self.assertEqual(picking.activity_ids, activity)
        self.assertEqual(self._mail_counts(), before)

        # It is on his own list, and the transfer opens for him.
        mine = self.env['mail.activity'].with_user(self.manager).search(
            [('user_id', '=', self.manager.id)])
        self.assertEqual(mine, activity)
        picking.with_user(self.manager).read(['name'])

    def test_no_todo_when_nobody_is_an_engineer(self):
        self.project.user_id = self.clerk
        picking = self._sent()
        self.assertEqual(picking.construction_engineer_approval, 'requested')
        self.assertFalse(picking.activity_ids)
        self.assertFalse(picking.construction_engineer_activity_id)

    def test_approving_marks_it_done_without_a_message(self):
        picking = self._sent()
        activity = picking.construction_engineer_activity_id
        before = self._mail_counts()
        picking.with_user(self.manager).action_construction_engineer_approve()
        self.assertEqual(picking.construction_engineer_approval, 'approved')
        self.assertFalse(activity.active)
        self.assertTrue(activity.date_done)
        self.assertFalse(picking.activity_ids)
        self.assertEqual(self._mail_counts(), before)

        picking.with_user(self.keeper).button_validate()
        self.assertEqual(picking.state, 'done')
        self.assertFalse(picking.activity_ids)

    def test_a_changed_line_gives_a_new_todo(self):
        picking = self._sent()
        first = picking.construction_engineer_activity_id
        picking.with_user(self.manager).action_construction_engineer_approve()
        picking.move_ids.with_user(self.keeper).quantity = 6.0
        self.assertEqual(picking.construction_engineer_approval, 'requested')
        picking.with_user(self.keeper).button_validate()
        second = picking.construction_engineer_activity_id
        self.assertNotEqual(second, first)
        self.assertTrue(second.active)
        self.assertEqual(picking.activity_ids, second)

    def test_cancelling_removes_the_todo(self):
        picking = self._sent()
        activity = picking.construction_engineer_activity_id
        before = self._mail_counts()[1:]
        picking.with_user(self.keeper).action_cancel()
        self.assertEqual(picking.state, 'cancel')
        self.assertFalse(activity.exists())
        self.assertFalse(picking.activity_ids)
        self.assertEqual(self._mail_counts()[1:], before)

    def test_the_todo_is_not_set_by_hand(self):
        picking = self._sent()
        activity = picking.construction_engineer_activity_id
        with self.assertRaises(AccessError):
            picking.with_user(self.keeper).write({'construction_engineer_activity_id': False})
        self.assertEqual(picking.construction_engineer_activity_id, activity)
