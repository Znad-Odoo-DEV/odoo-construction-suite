# -*- coding: utf-8 -*-
from odoo.exceptions import UserError
from odoo.tests import tagged

from .common import ConstructionProgressCommon


@tagged('post_install', '-at_install')
class TestBoqRevisionAfterMeasurement(ConstructionProgressCommon):

    def test_revision_allowed_while_nothing_is_approved(self):
        self._sheet(self._d(1, 1), self._d(1, 31), [(self.paint, 10.0, self.zone_a)])
        self.assertFalse(self.boq._construction_revision_blockers())
        self.boq.with_user(self.manager).action_new_revision()
        revisions = self.env['construction.boq'].search([('project_id', '=', self.project.id)])
        self.assertEqual(len(revisions), 2)

    def test_revision_refused_once_a_measurement_is_approved(self):
        self._approved(self._d(1, 1), self._d(1, 31), [(self.paint, 10.0, self.zone_a)])
        with self.assertRaisesRegex(UserError, 'approved measurements'):
            self.boq.with_user(self.manager).action_new_revision()
        revisions = self.env['construction.boq'].search([('project_id', '=', self.project.id)])
        self.assertEqual(len(revisions), 1)
