# -*- coding: utf-8 -*-
from odoo import Command
from odoo.tests import tagged

from .common import ConstructionProgressCommon


@tagged('post_install', '-at_install')
class TestProgressCurve(ConstructionProgressCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        d = cls._d
        package = cls.env['construction.boq.package'].create({
            'name': "Painting", 'boq_id': cls.boq.id,
            'line_ids': [Command.set(cls.paint.ids)],
        })
        # A programme that lays out the paint only: 1,000 of a 2,000 bill.
        cls.programme = cls.env['construction.programme'].create({
            'project_id': cls.project.id,
        })
        summary = cls.env['construction.programme.activity'].create({
            'programme_id': cls.programme.id, 'name': "Finishes", 'code': '1',
        })
        cls.activity = cls.env['construction.programme.activity'].create({
            'programme_id': cls.programme.id, 'name': "Paint", 'code': '1.1',
            'parent_id': summary.id, 'package_id': package.id,
            'date_start': d(1, 1), 'date_finish': d(2, 28),
        })
        cls.summary = summary

    def _curve(self, user=None):
        self.env.flush_all()
        Curve = self.env['construction.progress.curve']
        if user:
            Curve = Curve.with_user(user)
        return Curve.search([('project_id', '=', self.project.id)])

    def test_planned_is_the_weight_times_the_bill_by_month(self):
        self.assertFalse(self._curve().filtered(lambda r: r.kind == 'planned'),
                         "a draft programme plans nothing")
        self.programme.with_user(self.manager).action_set_baseline()
        self.assertTrue(self.summary.is_summary)
        planned = self._curve().filtered(lambda r: r.kind == 'planned')
        # The summary is left out (its child carries the money) and the paint,
        # the whole programme, weighs the whole bill: 2,000 over 59 days.
        self.assertEqual(sorted(planned.mapped('date')),
                         [self._d(1, 1), self._d(2, 1)])
        by_month = {row.date.month: row.amount for row in planned}
        self.assertAlmostEqual(by_month[1], 2000.0 * 31 / 59, places=2)
        self.assertAlmostEqual(by_month[2], 2000.0 * 28 / 59, places=2)
        self.assertAlmostEqual(sum(planned.mapped('amount')), 2000.0, places=2)
        self.assertEqual(planned.programme_id, self.programme)

    def test_earned_is_the_approved_measurements(self):
        d = self._d
        self._approved(d(1, 1), d(1, 31), [(self.paint, 20.0, self.zone_a)])
        self._approved(d(2, 1), d(2, 28), [(self.tiles, 10.0, None)])
        # neither a draft nor a submitted sheet has earned anything
        self._sheet(d(3, 1), d(3, 31), [(self.paint, 5.0, self.zone_a)])
        self._sheet(d(4, 1), d(4, 30), [(self.tiles, 5.0, None)]).action_submit()
        earned = self._curve().filtered(lambda r: r.kind == 'earned')
        self.assertEqual(sorted(earned.mapped('date')), [d(1, 31), d(2, 28)])
        self.assertEqual(sum(earned.mapped('amount')), 400.0)
        self.assertEqual(earned.currency_id, self.company.currency_id)
        # The programme moves with the measurement: the paint activity earned
        # the paint, the tiles are on no activity.
        self.assertEqual(self.activity.amount_earned, 200.0)
        self.assertEqual(self.summary.amount_earned, 200.0)
        self.assertEqual(self.programme.amount_earned, 200.0)

    def test_project_button_opens_its_own_curve(self):
        self.programme.with_user(self.manager).action_set_baseline()
        self._approved(self._d(1, 1), self._d(1, 31),
                       [(self.paint, 20.0, self.zone_a)])
        action = self.project.with_user(self.reader).action_open_s_curve()
        self.assertEqual(action['res_model'], 'construction.progress.curve')
        self.assertEqual(action['domain'], [('project_id', '=', self.project.id)])
        # a reader sees it, both lines
        rows = self._curve(self.reader)
        self.assertEqual(set(rows.mapped('kind')), {'planned', 'earned'})
        groups = self.env['construction.progress.curve'].with_user(self.reader)._read_group(
            action['domain'], ['kind'], ['amount:sum'])
        self.assertEqual({kind: round(total, 2) for kind, total in groups},
                         {'planned': 2000.0, 'earned': 200.0})
