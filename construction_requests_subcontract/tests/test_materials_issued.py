# -*- coding: utf-8 -*-
from odoo import Command
from odoo.exceptions import UserError, ValidationError
from odoo.tests import TransactionCase, tagged

from .common_materials import MaterialsIssueMixin
from .test_certified import approve_certificate
from .test_locked_figures import CERTIFIED, FIGURES


@tagged('post_install', '-at_install', 'construction_subcontract_materials')
class TestMaterialsIssued(MaterialsIssueMixin, TransactionCase):
    """Materials issued to a subcontractor come off his certificate."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.project = cls.env['project.project'].create({'name': "Materials Project"})
        cls.partner = cls.env['res.partner'].create(
            {'name': "Materials Subcontractor", 'is_company': True})
        cls.spc = cls.env.ref('construction_requests.request_type_spc')

    def setUp(self):
        super().setUp()
        self._stock_setup()
        self.contract = self._contract()

    def _contract(self, company=None):
        company = company or self.env.company
        contract = self.env['construction.subcontract'].create({
            'description': "Materials",
            'partner_id': self.partner.id,
            'project_id': self.project.id,
            'company_id': company.id,
            'contract_type': 'unit_price',
            'has_retention': True, 'retention_percent': 10.0,
            'vat_applicable': True, 'vat_percent': 5.0,
            'item_ids': [Command.create({'outside_boq': True,
                'name': "Conduit", 'quantity': 1000.0, 'unit_price': 10.0,
                'sector_ids': [Command.create({
                    'name': "Block A", 'quantity': 1000.0, 'unit_price': 10.0})],
            })],
        })
        contract.action_approve()
        return contract

    def _certificate(self, quantity=100.0, approve=False):
        item = self.contract.item_ids
        certificate = self.env['construction.request'].create({
            'request_type_id': self.spc.id,
            'project_id': self.project.id,
            'contract_id': self.contract.id,
            'certificate_date': self._today(),
            'certificate_line_ids': [Command.create({
                'item_id': item.id, 'unit_price': item.unit_price,
                'claim_ids': [Command.create({
                    'sector_id': item.sector_ids.id, 'quantity': quantity})],
            })],
        })
        certificate.action_submit()
        return approve_certificate(certificate) if approve else certificate

    def test_issue_is_deducted_with_its_vat(self):
        self._issue(self.contract, 2.0)
        certificate = self._certificate(100.0)
        # 2 units at the cost of 30
        self.assertEqual(certificate.certificate_gross, 1000.0)
        self.assertEqual(certificate.certificate_materials, 60.0)
        self.assertEqual(certificate.certificate_retention, 100.0)
        self.assertEqual(certificate.certificate_subtotal, 840.0)
        self.assertEqual(certificate.certificate_vat, 42.0)
        self.assertEqual(certificate.certificate_net, 882.0)

    def test_no_issue_changes_nothing(self):
        certificate = self._certificate(100.0)
        self.assertEqual(certificate.certificate_materials, 0.0)
        self.assertEqual(certificate.certificate_subtotal, 900.0)

    def test_return_reduces_it(self):
        issue = self._issue(self.contract, 2.0)
        self._return_of(issue, 1.0)
        certificate = self._certificate(100.0)
        self.assertEqual(certificate.certificate_materials, 30.0)
        self.assertEqual(certificate.certificate_subtotal, 870.0)

    def test_other_contract_or_no_contract_is_not_counted(self):
        other = self.contract.copy({'description': "Other contract"})
        other.action_approve()
        self._issue(other, 3.0)
        plain = self.env['stock.picking'].create({
            'picking_type_id': self.warehouse.out_type_id.id,
            'location_id': self.warehouse.lot_stock_id.id,
            'location_dest_id': self.recoverable.id,
            'move_ids': [Command.create({
                'product_id': self.product.id, 'product_uom_qty': 1.0,
                'location_id': self.warehouse.lot_stock_id.id,
                'location_dest_id': self.recoverable.id,
                'description_picking': "plain"})]})
        self._done(plain, 1.0)
        self.assertEqual(self._certificate(100.0).certificate_materials, 0.0)

    def test_issue_after_the_certificate_date_waits(self):
        self._issue(self.contract, 2.0)
        certificate = self.env['construction.request'].create({
            'request_type_id': self.spc.id, 'project_id': self.project.id,
            'contract_id': self.contract.id,
            'certificate_date': '2020-01-01'})
        certificate.action_refresh_materials()
        self.assertEqual(certificate.certificate_materials, 0.0)

    def test_second_certificate_does_not_count_the_same_issue(self):
        self._issue(self.contract, 2.0)
        first = self._certificate(100.0, approve=True)
        self.assertEqual(first.certificate_materials, 60.0)
        moves = self.env['stock.move'].search(
            [('construction_certificate_id', '=', first.id)])
        self.assertEqual(len(moves), 1)
        second = self._certificate(100.0)
        self.assertEqual(second.certificate_materials, 0.0)
        # a later issue is for the second one
        self._issue(self.contract, 1.0)
        second.action_refresh_materials()
        self.assertEqual(second.certificate_materials, 30.0)
        # and the first is untouched
        first.invalidate_recordset()
        self.assertEqual(first.certificate_materials, 60.0)
        self.assertEqual(first.certificate_net, 882.0)

    def test_two_drafts_cannot_both_take_it(self):
        self._issue(self.contract, 2.0)
        first = self._certificate(100.0)
        second = self._certificate(100.0)
        self.assertEqual(second.certificate_materials, 60.0)
        approve_certificate(first)
        approve_certificate(second)
        self.assertEqual(first.certificate_materials, 60.0)
        self.assertEqual(second.certificate_materials, 0.0)
        self.assertEqual(second.certificate_net, 945.0)

    def test_approved_figure_survives_a_later_return(self):
        issue = self._issue(self.contract, 2.0)
        certificate = self._certificate(100.0, approve=True)
        self._return_of(issue, 1.0)
        certificate.invalidate_recordset()
        self.assertEqual(certificate.certificate_materials, 60.0)
        certificate.write({'certificate_date': '2030-01-01'})
        self.assertEqual(certificate.certificate_materials, 60.0)
        self.assertEqual(certificate.certificate_net, 882.0)

    def test_refused_certificate_keeps_the_issue_free(self):
        self._issue(self.contract, 2.0)
        certificate = self._certificate(100.0)
        certificate.rejection_reason = "Wrong quantities"
        certificate.action_reject()
        self.assertEqual(certificate.state, 'rejected')
        self.assertFalse(self.env['stock.move'].search(
            [('construction_certificate_id', '!=', False)]))
        self.assertEqual(self._certificate(100.0).certificate_materials, 60.0)

    def test_release_frees_what_a_certificate_counted(self):
        self._issue(self.contract, 2.0)
        certificate = self._certificate(100.0, approve=True)
        moves = self.env['stock.move'].search(
            [('construction_certificate_id', '=', certificate.id)])
        self.assertTrue(moves)
        certificate._construction_release_materials()
        self.assertFalse(moves.construction_certificate_id)

    def test_locked_certificate_is_unchanged(self):
        self._issue(self.contract, 2.0)
        certificate = self._certificate(100.0)
        certificate.with_context(tracking_disable=True, mail_notrack=True).write(
            dict(CERTIFIED, certificate_locked=True, certificate_materials=0.0))
        certificate.invalidate_recordset()
        self.assertEqual({n: certificate[n] for n in FIGURES}, CERTIFIED)
        approve_certificate(certificate)
        certificate.action_refresh_materials()
        certificate.invalidate_recordset()
        self.assertEqual(certificate.certificate_materials, 0.0)
        self.assertEqual({n: certificate[n] for n in FIGURES}, CERTIFIED)
        # nothing was deducted for the issue: it is still free
        self.assertFalse(self.env['stock.move'].search(
            [('construction_certificate_id', '!=', False)]))

    def test_issue_cannot_be_moved_once_deducted(self):
        issue = self._issue(self.contract, 2.0)
        self._certificate(100.0, approve=True)
        other = self.contract.copy({'description': "Other"})
        other.action_approve()
        with self.assertRaises(UserError):
            issue.write({'construction_subcontract_id': other.id})

    def test_return_follows_the_issue(self):
        issue = self._issue(self.contract, 2.0)
        back = self._return_of(issue, 1.0)
        self.assertEqual(back.construction_subcontract_id, self.contract)

    def test_picking_cannot_name_a_contract_of_another_company(self):
        company_b = self.env['res.company'].create({'name': "Materials Co B"})
        contract_b = self.contract.copy({
            'description': "Company B", 'company_id': company_b.id})
        self.assertEqual(contract_b.company_id, company_b)
        picking = self.env['stock.picking'].create({
            'picking_type_id': self.warehouse.out_type_id.id,
            'location_id': self.warehouse.lot_stock_id.id,
            'location_dest_id': self.recoverable.id})
        with self.assertRaises(ValidationError):
            picking.construction_subcontract_id = contract_b
            picking.flush_recordset()
