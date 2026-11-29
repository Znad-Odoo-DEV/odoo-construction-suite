# -*- coding: utf-8 -*-
from odoo.exceptions import UserError
from odoo.tests import tagged

from odoo.addons.construction_requests_subcontract.tests.common_materials import MaterialsIssueMixin

from .common import SubcontractBillingCase


@tagged('post_install', '-at_install', 'construction_spc_materials')
class TestCertificateMaterialsBill(MaterialsIssueMixin, SubcontractBillingCase):
    """The materials a certificate deducts come off the bill as a credit."""

    def setUp(self):
        super().setUp()
        self._stock_setup()
        self.materials_account = self.env['account.account'].create({
            'code': '122950', 'name': "Materials recoverable from subcontractors",
            'account_type': 'asset_current'})

    def _certificate_with_issue(self, quantity=2.0):
        contract = self._contract()
        self._issue(contract, quantity)
        blockwork = contract.item_ids.sorted('id')[0]
        certificate = self._certificate(
            contract, [(blockwork, 40.0)], certificate_date=self._today())
        return contract, certificate

    def test_bill_credits_the_materials_account(self):
        self.company.construction_subcontract_material_account_id = self.materials_account
        _contract, certificate = self._certificate_with_issue(2.0)
        # 40 x 50 = 2000 work, less 2 units issued at 30
        self.assertEqual(certificate.certificate_materials, 60.0)
        self.assertEqual(certificate.certificate_subtotal, 1940.0)
        self.assertEqual(certificate.certificate_net, 2037.0)
        messages = self._messages(certificate)
        bill = self.env['account.move'].browse(
            certificate.action_create_bill()['res_id'])
        line = bill.invoice_line_ids.filtered(
            lambda l: l.account_id == self.materials_account)
        self.assertEqual(len(line), 1)
        self.assertAlmostEqual(line.credit, 60.0, 2)
        self.assertEqual(line.tax_ids, self.vat)
        self.assertEqual(line.name, "Materials issued - %s" % certificate.name)
        self.assertAlmostEqual(bill.amount_untaxed, 1940.0, 2)
        self.assertAlmostEqual(bill.amount_total, certificate.certificate_net, 2)
        self.assertEqual(self._messages(certificate), messages)
        # a balance sheet line: no analytic, while the work is on the project
        self.assertFalse(line.analytic_distribution)
        work = bill.invoice_line_ids.filtered('purchase_line_id')
        self.assertEqual(work.analytic_distribution,
                         {str(self.analytic.id): 100.0})

    def test_posted_bill_charges_the_job_its_work_only(self):
        # The issue charged nothing to the job, so clearing it on the bill
        # takes nothing off it: the project carries the 2,000 of work, not
        # 2,000 less the 60 of materials.
        self.company.construction_subcontract_material_account_id = self.materials_account
        _contract, certificate = self._certificate_with_issue(2.0)
        bill = self.env['account.move'].browse(
            certificate.action_create_bill()['res_id'])
        bill.invoice_date = self._today()
        bill.action_post()
        # (the test tax has no account, so its VAT lands on the work's
        # account and project too: left out, it is not what is checked)
        lines = self.env['account.analytic.line'].search(
            [('account_id', '=', self.analytic.id),
             ('move_line_id.move_id', '=', bill.id),
             ('move_line_id.display_type', '=', 'product')])
        self.assertAlmostEqual(sum(lines.mapped('amount')), -2000.0, 2)
        self.assertNotIn(self.materials_account, lines.general_account_id)

    def test_no_account_is_refused_with_the_reason(self):
        _contract, certificate = self._certificate_with_issue(2.0)
        self.assertFalse(self.company.construction_subcontract_material_account_id)
        self._refused(UserError, "materials issued",
                      certificate.action_create_bill)
        self.assertFalse(certificate.construction_has_bill)

    def test_certificate_without_materials_needs_no_account(self):
        contract = self._contract()
        blockwork = contract.item_ids.sorted('id')[0]
        certificate = self._certificate(contract, [(blockwork, 40.0)])
        bill = self.env['account.move'].browse(
            certificate.action_create_bill()['res_id'])
        self.assertAlmostEqual(bill.amount_total, certificate.certificate_net, 2)

    def test_return_reduces_the_bill_line(self):
        self.company.construction_subcontract_material_account_id = self.materials_account
        contract = self._contract()
        issue = self._issue(contract, 2.0)
        self._return_of(issue, 1.0)
        blockwork = contract.item_ids.sorted('id')[0]
        certificate = self._certificate(
            contract, [(blockwork, 40.0)], certificate_date=self._today())
        bill = self.env['account.move'].browse(
            certificate.action_create_bill()['res_id'])
        line = bill.invoice_line_ids.filtered(
            lambda l: l.account_id == self.materials_account)
        self.assertAlmostEqual(line.credit, 30.0, 2)
        self.assertAlmostEqual(bill.amount_total, certificate.certificate_net, 2)
