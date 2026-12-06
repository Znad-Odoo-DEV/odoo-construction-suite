# -*- coding: utf-8 -*-
from odoo.exceptions import AccessError
from odoo.tests import tagged

from .common import ConstructionProgressCommon


@tagged('post_install', '-at_install')
class TestProgressStateGuard(ConstructionProgressCommon):
    """The status is moved by the buttons, whoever has write on the sheet."""

    def _draft(self):
        return self._sheet(self._d(1, 1), self._d(1, 31),
                           [(self.paint, 10.0, self.zone_a)])

    def test_an_engineer_cannot_approve_their_own_sheet_by_writing(self):
        sheet = self._draft()
        for vals in ({'state': 'approved'}, {'state': 'submitted'},
                     {'approved_by': self.engineer.id},
                     {'approved_on': '2026-01-31'}):
            with self.assertRaises(AccessError, msg=str(vals)):
                sheet.write(vals)
        self.assertEqual(sheet.state, 'draft')

    def test_an_engineer_cannot_create_an_approved_sheet(self):
        with self.assertRaises(AccessError):
            self.env['construction.progress.period'].with_user(self.engineer).create({
                'project_id': self.project.id,
                'date_from': self._d(2, 1), 'date_to': self._d(2, 28),
                'state': 'approved',
            })

    def test_the_buttons_still_work_and_only_the_manager_approves(self):
        sheet = self._draft()
        sheet.action_submit()
        self.assertEqual(sheet.state, 'submitted')
        with self.assertRaises(AccessError):
            sheet.action_approve()
        sheet.with_user(self.manager).action_approve()
        self.assertEqual(sheet.state, 'approved')
        self.assertEqual(sheet.approved_by, self.manager)
        with self.assertRaises(AccessError):
            sheet.write({'state': 'draft'})
        sheet.with_user(self.manager).action_reset_to_draft()
        self.assertEqual(sheet.state, 'draft')

    def test_a_client_cannot_send_the_buttons_key(self):
        sheet = self._draft()
        with self.assertRaises(AccessError):
            sheet.with_context(construction_progress_period_action=True).write(
                {'state': 'approved'})
