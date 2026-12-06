# -*- coding: utf-8 -*-
from odoo import Command
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import tagged

from .common import ConstructionProgressCommon


@tagged('post_install', '-at_install')
class TestProgressPeriod(ConstructionProgressCommon):

    # --- what was measured before -------------------------------------------

    def test_previous_is_read_off_every_earlier_approved_sheet(self):
        d = self._d
        self._approved(d(1, 1), d(1, 31), [
            (self.paint, 20.0, self.zone_a), (self.tiles, 10.0, None)])
        self._approved(d(2, 1), d(2, 14), [
            (self.paint, 15.0, self.zone_a), (self.paint, 10.0, self.zone_b)])
        # a draft in between claims nothing
        self._sheet(d(2, 15), d(2, 20), [(self.paint, 30.0, self.zone_a)])
        march = self._sheet(d(3, 1), d(3, 31), [(self.paint, 5.0, self.zone_a)])

        line = march.line_ids
        self.assertEqual(line.quantity_contract, 60.0)
        self.assertEqual(line.quantity_previous, 35.0, "20 in January, 15 in February")
        self.assertEqual(line.quantity_cumulative, 40.0)
        self.assertEqual(line.quantity_remaining, 20.0)
        self.assertEqual(line.quantity_item_to_date, 50.0, "zone B counts for the item")
        self.assertEqual(line.amount_previous, 350.0)
        self.assertAlmostEqual(line.percent_complete, 40.0 / 60.0 * 100.0)
        self.assertFalse(line.is_over_measured)
        # The sheet stands on everything approved before it, tiles included,
        # although March measures no tiles.
        self.assertEqual(march.amount_period, 50.0)
        self.assertEqual(march.amount_previous, 400.0 + 250.0)
        self.assertEqual(march.amount_cumulative, 700.0)
        self.assertAlmostEqual(march.percent_complete, 35.0)
        self.assertFalse(march.is_over_measured)
        self.assertFalse(march.over_measure_warning)

    # --- over the bill -------------------------------------------------------

    def test_over_measure_on_a_zone_is_blocked_for_the_engineer(self):
        d = self._d
        self._approved(d(1, 1), d(1, 31), [(self.paint, 50.0, self.zone_a)])
        sheet = self._sheet(d(2, 1), d(2, 28), [(self.paint, 15.0, self.zone_a)])
        line = sheet.line_ids
        self.assertTrue(line.is_over_measured, "65 against 60 in zone A")
        self.assertEqual(line.quantity_over, 5.0)
        self.assertTrue(sheet.is_over_measured)
        self.assertIn("Zone A", sheet.over_measure_warning)
        self.assertNotIn("all zones together", sheet.over_measure_warning,
                         "65 of the 100 of the item is not over")
        with self.assertRaises(UserError):
            sheet.action_submit()
        self.assertEqual(sheet.state, 'draft')

    def test_over_measure_on_the_whole_item_is_blocked_for_the_engineer(self):
        d = self._d
        self._approved(d(1, 1), d(1, 31), [
            (self.paint, 60.0, self.zone_a), (self.paint, 40.0, self.zone_b)])
        # zone C is not on the take-off: nothing is ever too much against
        # nothing there, so only the item as a whole can catch it
        sheet = self._sheet(d(2, 1), d(2, 28), [(self.paint, 5.0, self.zone_c)])
        line = sheet.line_ids
        self.assertEqual(line.quantity_contract, 0.0)
        self.assertTrue(line.is_over_measured)
        self.assertEqual(line.quantity_item_to_date, 105.0)
        self.assertEqual(line.quantity_over, 5.0)
        self.assertIn("all zones together", sheet.over_measure_warning)
        with self.assertRaises(UserError):
            sheet.action_submit()
        self.assertEqual(sheet.state, 'draft')

    def test_over_measure_of_an_item_on_one_sheet(self):
        """Two lines of one sheet together past the item, each under its own."""
        sheet = self._sheet(self._d(1, 1), self._d(1, 31), [
            (self.tiles, 30.0, None), (self.tiles, 25.0, self.zone_a)])
        self.assertTrue(all(sheet.line_ids.mapped('is_over_measured')))
        self.assertEqual(sheet.over_measure_warning.count("all zones together"), 1,
                         "the item is named once, however many of its lines")
        with self.assertRaises(UserError):
            sheet.action_submit()

    def test_project_manager_may_submit_over_measured(self):
        d = self._d
        self._approved(d(1, 1), d(1, 31), [(self.paint, 60.0, self.zone_a)])
        # the project's own manager, though only an engineer by group
        sheet = self._sheet(d(2, 1), d(2, 10), [(self.paint, 10.0, self.zone_a)],
                            user=self.lead)
        self.assertTrue(sheet.is_over_measured)
        sheet.action_submit()
        self.assertEqual(sheet.state, 'submitted')
        trace = sheet.message_ids.filtered(
            lambda m: "Submitted past the bill by Prog Lead" in (m.body or ''))
        self.assertTrue(trace, "the submission past the bill is on the record")
        self.assertIn("Zone A", trace.body)
        # a project / commercial manager too
        other = self._sheet(d(2, 11), d(2, 20), [(self.paint, 1.0, self.zone_a)],
                            user=self.manager)
        other.action_submit()
        self.assertEqual(other.state, 'submitted')
        # a site engineer still cannot
        third = self._sheet(d(2, 21), d(2, 26), [(self.paint, 1.0, self.zone_a)])
        with self.assertRaises(UserError):
            third.action_submit()

    def test_nothing_past_the_bill_leaves_no_trace(self):
        sheet = self._sheet(self._d(1, 1), self._d(1, 31),
                            [(self.paint, 1.0, self.zone_a)])
        sheet.action_submit()
        self.assertFalse(sheet.message_ids.filtered(
            lambda m: "past the bill" in (m.body or '')))

    # --- an approved sheet is what was claimed --------------------------------

    def test_approved_sheet_is_locked(self):
        sheet = self._approved(self._d(1, 1), self._d(1, 31),
                               [(self.paint, 10.0, self.zone_a)])
        line = sheet.line_ids
        for user in (self.engineer, self.manager):
            with self.subTest(user=user.login):
                with self.assertRaises(UserError):
                    line.with_user(user).write({'quantity': 1.0})
                with self.assertRaises(UserError):
                    sheet.with_user(user).write({'date_to': self._d(1, 30)})
                with self.assertRaises(UserError):
                    sheet.with_user(user).write({'line_ids': [Command.create({
                        'boq_line_id': self.tiles.id, 'quantity': 1.0})]})
                with self.assertRaises(UserError):
                    self.env['construction.progress.line'].with_user(user).create({
                        'period_id': sheet.id, 'boq_line_id': self.tiles.id,
                        'quantity': 1.0})
                with self.assertRaises(UserError):
                    line.with_user(user).unlink()
        with self.assertRaises(UserError):
            sheet.with_user(self.manager).unlink()
        self.assertEqual(line.quantity, 10.0)
        # a remark can still be added
        line.with_user(self.engineer).write({'note': "Checked with the consultant"})
        # reopened, it can be corrected and deleted
        sheet.with_user(self.manager).action_reset_to_draft()
        line.with_user(self.engineer).write({'quantity': 12.0})
        self.assertEqual(sheet.amount_period, 120.0)
        sheet.with_user(self.manager).unlink()
        self.assertFalse(sheet.exists())

    def test_submitted_sheet_is_locked_too(self):
        sheet = self._sheet(self._d(1, 1), self._d(1, 31),
                            [(self.paint, 10.0, self.zone_a)])
        sheet.action_submit()
        with self.assertRaises(UserError):
            sheet.line_ids.write({'quantity': 2.0})

    # --- what happens to it -----------------------------------------------------

    def test_approval_goes_in_date_order(self):
        d = self._d
        january = self._sheet(d(1, 1), d(1, 31), [(self.paint, 10.0, self.zone_a)])
        january.action_submit()
        february = self._approved(d(2, 1), d(2, 28), [(self.paint, 5.0, self.zone_a)])
        with self.assertRaises(UserError):
            january.with_user(self.manager).action_approve()
        self.assertEqual(january.state, 'submitted')
        # once the later one is reopened, the earlier one goes first
        february.with_user(self.manager).action_reset_to_draft()
        january.with_user(self.manager).action_approve()
        self.assertEqual(january.state, 'approved')
        self.assertEqual(january.approved_by, self.manager)
        february.action_submit()
        february.with_user(self.manager).action_approve()
        self.assertEqual(february.line_ids.quantity_previous, 10.0)
        # and the earlier one cannot be reopened under the later one
        with self.assertRaises(UserError):
            january.with_user(self.manager).action_reset_to_draft()

    def test_only_a_submitted_sheet_is_rejected(self):
        sheet = self._sheet(self._d(1, 1), self._d(1, 31),
                            [(self.paint, 10.0, self.zone_a)])
        with self.assertRaises(UserError):
            sheet.with_user(self.manager).action_reject()
        sheet.action_submit()
        with self.assertRaises(AccessError):
            sheet.with_user(self.engineer).action_reject()
        sheet.with_user(self.manager).action_reject()
        self.assertEqual(sheet.state, 'rejected')
        approved = self._approved(self._d(2, 1), self._d(2, 28),
                                  [(self.paint, 1.0, self.zone_a)])
        with self.assertRaises(UserError):
            approved.with_user(self.manager).action_reject()
        self.assertEqual(approved.state, 'approved')

    def test_only_a_manager_approves(self):
        sheet = self._sheet(self._d(1, 1), self._d(1, 31),
                            [(self.paint, 10.0, self.zone_a)])
        sheet.action_submit()
        with self.assertRaises(AccessError):
            sheet.with_user(self.engineer).action_approve()
        with self.assertRaises(AccessError):
            sheet.with_user(self.engineer).action_reset_to_draft()
        draft = self._sheet(self._d(2, 1), self._d(2, 28),
                            [(self.paint, 1.0, self.zone_a)])
        with self.assertRaises(UserError):
            draft.with_user(self.manager).action_approve()

    def test_nothing_measured_cannot_be_submitted(self):
        sheet = self._sheet(self._d(1, 1), self._d(1, 31), [])
        with self.assertRaises(UserError):
            sheet.action_submit()

    def test_reader_cannot_measure(self):
        with self.assertRaises(AccessError):
            self._sheet(self._d(1, 1), self._d(1, 31),
                        [(self.paint, 1.0, self.zone_a)], user=self.reader)

    def test_numbering_in_one_call(self):
        Period = self.env['construction.progress.period'].with_user(self.engineer)
        first, second = Period.create([
            {'project_id': self.project.id, 'date_from': self._d(1, 1),
             'date_to': self._d(1, 31)},
            {'project_id': self.project.id, 'date_from': self._d(2, 1),
             'date_to': self._d(2, 28)},
        ])
        self.assertEqual((first.sequence_no, second.sequence_no), (1, 2))
        self.assertNotEqual(first.name, second.name)
        third = Period.create({'project_id': self.project.id,
                               'date_from': self._d(3, 1),
                               'date_to': self._d(3, 31)})
        self.assertEqual(third.sequence_no, 3)
        self.assertEqual(first.boq_id, self.boq, "follows the approved bill")

    def test_fill_from_the_bill_once(self):
        sheet = self._sheet(self._d(1, 1), self._d(1, 31), [])
        sheet.action_generate_lines()
        self.assertEqual(
            {(line.boq_line_id, line.zone_id) for line in sheet.line_ids},
            {(self.paint, self.zone_a), (self.paint, self.zone_b),
             (self.tiles, self.env['construction.project.zone'])})
        sheet.action_generate_lines()
        self.assertEqual(len(sheet.line_ids), 3, "items already there are left alone")

    # --- sheets never share a day -------------------------------------------

    def test_overlapping_sheet_is_refused_on_create(self):
        d = self._d
        first = self._sheet(d(5, 1), d(5, 31), [(self.paint, 1.0, self.zone_a)])
        for start, end in ((d(5, 31), d(6, 15)), (d(4, 20), d(5, 1)),
                           (d(5, 10), d(5, 20)), (d(4, 1), d(6, 30))):
            with self.assertRaises(ValidationError) as caught:
                self._sheet(start, end, [(self.paint, 1.0, self.zone_a)])
            self.assertIn(first.name, str(caught.exception))
            self.assertIn("overlaps", str(caught.exception))

    def test_overlapping_sheet_is_refused_on_write(self):
        d = self._d
        self._sheet(d(5, 1), d(5, 31), [(self.paint, 1.0, self.zone_a)])
        june = self._sheet(d(6, 1), d(6, 30), [(self.paint, 1.0, self.zone_a)])
        with self.assertRaises(ValidationError):
            june.write({'date_from': d(5, 31)})
        with self.assertRaises(ValidationError):
            june.write({'date_from': d(4, 1), 'date_to': d(6, 5)})
        june.write({'date_from': d(6, 2)})
        self.assertEqual(june.date_from, d(6, 2))

    def test_sheets_that_only_touch_are_allowed(self):
        d = self._d
        self._sheet(d(5, 1), d(5, 31), [(self.paint, 1.0, self.zone_a)])
        june = self._sheet(d(6, 1), d(6, 30), [(self.paint, 1.0, self.zone_a)])
        self._sheet(d(4, 1), d(4, 30), [(self.paint, 1.0, self.zone_a)])
        self.assertTrue(june.id)

    def test_overlap_with_a_rejected_sheet_is_allowed(self):
        d = self._d
        old = self._sheet(d(5, 1), d(5, 31), [(self.paint, 1.0, self.zone_a)])
        old.action_submit()
        old.with_user(self.manager).action_reject()
        self.assertEqual(old.state, 'rejected')
        again = self._sheet(d(5, 10), d(5, 20), [(self.paint, 1.0, self.zone_a)])
        self.assertTrue(again.id)
        # a sheet that comes back to a draft is checked again
        with self.assertRaises(ValidationError):
            old.with_user(self.manager).action_reset_to_draft()

    def test_overlap_in_another_project_is_allowed(self):
        d = self._d
        self._sheet(d(5, 1), d(5, 31), [(self.paint, 1.0, self.zone_a)])
        other, _boq = self._make_job(self.company, "Harbour Depot", self.lead)
        sheet = self.env['construction.progress.period'].with_user(self.engineer).create({
            'project_id': other.id, 'date_from': d(5, 10), 'date_to': d(5, 20)})
        self.assertTrue(sheet.id)
