# -*- coding: utf-8 -*-
from odoo import Command
from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged

from .common import ConstructionInvoiceCommon

REPORT = 'construction_progress.action_report_ipc'
SUMMARY = ('work', 'retention', 'recovery', 'net')


@tagged('post_install', '-at_install')
class TestIpcReport(ConstructionInvoiceCommon):
    """The printed Interim Payment Certificate: 400 of work in January, 10 %
    retention, 5 % advance recovery of a 200 advance invoiced and posted."""

    def _html(self, sheet, user=None, lang=None):
        report = self.env['ir.actions.report'].with_user(user or self.accountant)
        if lang:
            report = report.with_context(lang=lang)
        html, report_type = report._render_qweb_html(REPORT, sheet.ids)
        self.assertEqual(report_type, 'html')
        return html.decode()

    def _certificate(self, sheet, user=None):
        sheet = sheet.with_user(user or self.accountant)
        sheet.invalidate_recordset()
        return sheet._construction_certificate_figures()

    def _assert_is_the_invoice(self, figures, move):
        income = self.journal.default_account_id
        self.assertAlmostEqual(figures['work']['period'],
                               self._line_on(move, income).price_subtotal)
        self.assertAlmostEqual(
            figures['retention']['period'],
            -sum(self._line_on(move, self.retention_account).mapped('price_subtotal')))
        self.assertAlmostEqual(
            figures['recovery']['period'],
            -sum(self._line_on(move, self.advance_account).mapped('price_subtotal')))
        self.assertAlmostEqual(figures['net']['period'], move.amount_untaxed)
        self.assertAlmostEqual(figures['tax'], move.amount_tax)
        self.assertAlmostEqual(figures['total'], move.amount_total)

    def test_an_invoiced_sheet_prints_its_invoice(self):
        self._advance_invoice()
        period = self._period()
        move = self._invoice(period)
        figures = self._certificate(period)
        self._assert_is_the_invoice(figures, move)
        self.assertEqual(
            {key: figures[key]['period'] for key in SUMMARY},
            {'work': 400.0, 'retention': 40.0, 'recovery': 20.0, 'net': 340.0})
        for key in SUMMARY:
            self.assertEqual(figures[key]['previous'], 0.0)
            self.assertEqual(figures[key]['to_date'], figures[key]['period'])
        self.assertTrue(figures['invoiced'])
        # a draft invoice has no number yet to print
        self.assertFalse(figures['invoice_name'])
        move.with_user(self.accountant).action_post()
        self.assertEqual(self._certificate(period)['invoice_name'], move.name)

        html = self._html(period)
        self.assertIn(period.name, html)
        self.assertIn(self.employer.name, html)
        # the party billed is printed as Odoo calls it: the Customer
        self.assertIn('Customer', html)
        self.assertNotIn('Employer', html)
        self.assertIn('Interim Payment Certificate', html)
        self.assertIn('{:,.2f}'.format(move.amount_total), html)
        self.assertIn(move.name, html)
        self.assertIn('Prepared by', html)
        # the PDF entry point renders it too (as HTML under the test runner)
        content, _report_type = self.env['ir.actions.report'].with_user(
            self.accountant)._render_qweb_pdf(REPORT, period.ids)
        self.assertTrue(content)

    def test_a_sheet_not_invoiced_prints_what_its_invoice_will_bill(self):
        self._advance_invoice()
        period = self._period()
        before = self._certificate(period)
        self.assertFalse(before['invoiced'])
        self.assertIn(period.name, self._html(period))
        move = self._invoice(period)
        self._assert_is_the_invoice(before, move)
        after = self._certificate(period)
        for key in SUMMARY:
            self.assertEqual(before[key], after[key])
        self.assertEqual((before['tax'], before['total']),
                         (after['tax'], after['total']))

    def test_a_submitted_sheet_prints_as_not_final(self):
        sheet = self._sheet(self._d(1, 1), self._d(1, 31),
                            [(self.paint, 20.0, self.zone_a),
                             (self.tiles, 10.0, None)])
        sheet.action_submit()
        html = self._html(sheet, user=self.engineer)
        self.assertIn('not final', html)
        figures = self._certificate(sheet, user=self.engineer)
        # no advance invoiced: nothing is recovered of it
        self.assertEqual(figures['recovery']['period'], 0.0)
        self.assertEqual(figures['retention']['period'], 40.0)
        self.assertEqual(figures['net']['period'], 360.0)

    def test_previously_certified_and_to_date(self):
        self._advance_invoice()
        january = self._period()
        self._invoice(january).with_user(self.accountant).action_post()
        february = self._approved(self._d(2, 1), self._d(2, 28),
                                  [(self.paint, 10.0, self.zone_a)])
        figures = self._certificate(february)
        self.assertEqual(
            {key: figures[key]['previous'] for key in SUMMARY},
            {'work': 400.0, 'retention': 40.0, 'recovery': 20.0, 'net': 340.0})
        self.assertEqual(
            {key: figures[key]['period'] for key in SUMMARY},
            {'work': 100.0, 'retention': 10.0, 'recovery': 5.0, 'net': 85.0})
        self.assertEqual(
            {key: figures[key]['to_date'] for key in SUMMARY},
            {'work': 500.0, 'retention': 50.0, 'recovery': 25.0, 'net': 425.0})
        self.assertAlmostEqual(figures['work']['to_date'],
                               february.amount_cumulative)
        self._assert_is_the_invoice(figures, self._invoice(february))

    def test_the_recovery_stops_at_the_advance_left_as_on_the_invoice(self):
        self.project.sudo().construction_advance_recovery_percent = 50.0
        self._advance_invoice()
        january = self._period()
        # an earlier sheet not invoiced yet takes its share first, in turn
        february = self._approved(self._d(2, 1), self._d(2, 28),
                                  [(self.paint, 10.0, self.zone_a)])
        figures = self._certificate(february)
        self.assertEqual(figures['recovery']['previous'], 200.0)
        self.assertEqual(figures['recovery']['period'], 0.0)
        self._invoice(january)
        figures = self._certificate(february)
        self.assertEqual(figures['recovery']['previous'], 200.0)
        self.assertEqual(figures['recovery']['period'], 0.0)
        move = self._invoice(february)
        self.assertFalse(self._line_on(move, self.advance_account))
        self._assert_is_the_invoice(figures, move)

    def test_only_a_submitted_or_approved_sheet_prints(self):
        draft = self._sheet(self._d(1, 1), self._d(1, 31),
                            [(self.paint, 20.0, self.zone_a)])
        with self.assertRaises(UserError):
            self._html(draft, user=self.engineer)
        draft.action_submit()
        draft.with_user(self.manager).action_reject()
        with self.assertRaises(UserError):
            self._html(draft, user=self.manager)

    def test_who_can_print(self):
        period = self._period()
        move = self._invoice(period)
        # a site engineer prints the invoice's figures without opening it
        self._assert_is_the_invoice(self._certificate(period, user=self.engineer), move)
        self.assertIn(period.name, self._html(period, user=self.engineer))
        # an invoicing user without the progress applications cannot
        billing_only = self._user('prog_ipc_billing', 'account.group_account_invoice')
        with self.assertRaises(AccessError):
            self._html(period, user=billing_only)
        # nor can the reader of another company
        company_b = self.setup_other_company(name="Northwind Builders")['company']
        reader_b = self._user('prog_ipc_reader_b', 'construction_project.group_project_reader',
                              company=company_b)
        with self.assertRaises(AccessError):
            self._html(period, user=reader_b)

    def test_a_shared_project_prints_its_zones(self):
        """A project the group shares has no company, and nor have its zones;
        the certificate of a sheet measured by zone still prints."""
        shared = self.env['project.project'].sudo().create({
            'name': "Harbour Tower",
            'is_construction': True,
            'company_id': False,
            'user_id': self.lead.id,
            'construction_zone_ids': [Command.create({'name': "Harbour Level 1"})],
        })
        level = shared.construction_zone_ids
        boq = self.env['construction.boq'].sudo().create({
            'project_id': shared.id,
            'company_id': self.company.id,
            'currency_id': self.company.currency_id.id,
            'section_ids': [Command.create({
                'name': "Frame", 'code': '5',
                'line_ids': [Command.create({
                    'name': "Slab concrete", 'code': '5.01',
                    'quantity': 10.0, 'unit_price': 100.0,
                    'zone_ids': [Command.create({'zone_id': level.id, 'quantity': 10.0})],
                })],
            })],
        })
        boq.action_approve()
        sheet = self._approved(self._d(1, 1), self._d(1, 31),
                               [(boq.line_ids, 4.0, level)], project=shared.sudo(False))
        html = self._html(sheet, user=self.engineer)
        self.assertIn("Harbour Level 1", html)
        self.assertIn(sheet.name, html)

    def test_it_prints_in_arabic_right_to_left(self):
        self.env['res.lang']._activate_lang('ar_001')
        self.env['ir.module.module']._load_module_terms(
            ['construction_progress'], ['ar_001'], overwrite=True)
        period = self._period()
        # an accountant working in Arabic prints it
        self.accountant.sudo().lang = 'ar_001'
        html = self._html(period, lang='ar_001')
        self.assertIn('dir="rtl"', html)
        self.assertIn('مستخلص الدفعة المرحلية', html)
        self.assertIn('أعدّه', html)
        self.assertIn('العميل', html)
        self.assertNotIn('صاحب العمل', html)
