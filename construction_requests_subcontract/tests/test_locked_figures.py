# -*- coding: utf-8 -*-
from odoo import Command
from odoo.tests import TransactionCase, tagged

from .test_certified import approve_certificate

FIGURES = ('certificate_gross', 'certificate_payable', 'certificate_retention',
           'certificate_advance_recovery', 'certificate_subtotal',
           'certificate_vat', 'certificate_net')

# What was certified at the time: nothing today's arithmetic gives.
CERTIFIED = {
    'certificate_gross': 1000.0, 'certificate_payable': 1000.0,
    'certificate_retention': 77.0, 'certificate_advance_recovery': 33.0,
    'certificate_subtotal': 890.0, 'certificate_vat': 44.5,
    'certificate_net': 934.5,
}


@tagged('post_install', '-at_install', 'construction_subcontract_locked')
class TestLockedFigures(TransactionCase):
    """A certificate locked at its certified figures keeps them."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.project = cls.env['project.project'].create({'name': "Locked Project"})
        cls.partner = cls.env['res.partner'].create(
            {'name': "Locked Subcontractor", 'is_company': True})
        cls.spc = cls.env.ref('construction_requests.request_type_spc')
        cls.contract = cls.env['construction.subcontract'].create({
            'description': "Locked figures",
            'partner_id': cls.partner.id,
            'project_id': cls.project.id,
            'contract_type': 'unit_price',
            'has_retention': True, 'retention_percent': 10.0,
            'vat_applicable': True, 'vat_percent': 5.0,
            'item_ids': [Command.create({'outside_boq': True,
                'name': "Conduit", 'quantity': 100.0, 'unit_price': 10.0,
                'sector_ids': [Command.create({
                    'name': "Block A", 'quantity': 100.0, 'unit_price': 10.0})],
            })],
        })
        cls.contract.action_approve()

    def _certificate(self):
        item = self.contract.item_ids
        certificate = self.env['construction.request'].create({
            'request_type_id': self.spc.id,
            'project_id': self.project.id,
            'contract_id': self.contract.id,
            'certificate_line_ids': [Command.create({
                'item_id': item.id, 'unit_price': item.unit_price,
                'claim_ids': [Command.create({
                    'sector_id': item.sector_ids.id, 'quantity': 100.0})],
            })],
        })
        certificate.action_submit()
        return approve_certificate(certificate)

    def _lock(self, certificate):
        """The way the data script does it: one write, no chatter."""
        certificate.with_context(tracking_disable=True, mail_notrack=True).write(
            dict(CERTIFIED, certificate_locked=True))

    def _figures(self, certificate):
        return {name: certificate[name] for name in FIGURES}

    def test_approved_certificate_is_computed_then_locked(self):
        certificate = self._certificate()
        # approving locks the figures it was approved at
        self.assertTrue(certificate.certificate_locked)
        self.assertEqual(certificate.certificate_gross, 1000.0)
        self.assertEqual(certificate.certificate_retention, 100.0)
        self.assertEqual(certificate.certificate_net, 945.0)

    def test_locking_write_sticks_and_leaves_no_chatter(self):
        certificate = self._certificate()
        before = self.env['mail.message'].search_count([
            ('model', '=', 'construction.request'), ('res_id', '=', certificate.id)])
        self._lock(certificate)
        certificate.invalidate_recordset()
        self.assertTrue(certificate.certificate_locked)
        self.assertEqual(self._figures(certificate), CERTIFIED)
        self.env.flush_all()
        self.env.cr.execute(
            "SELECT certificate_net, certificate_retention FROM construction_request "
            "WHERE id = %s", [certificate.id])
        self.assertEqual(self.env.cr.fetchone(), (934.5, 77.0))
        after = self.env['mail.message'].search_count([
            ('model', '=', 'construction.request'), ('res_id', '=', certificate.id)])
        self.assertEqual(after, before)

    def test_edits_do_not_change_a_locked_certificate(self):
        certificate = self._certificate()
        self._lock(certificate)
        line = certificate.certificate_line_ids
        line.write({'billed_percent': 50.0, 'unit_price': 99.0})
        line.claim_ids.write({'quantity': 40.0})
        certificate.write({'has_penalty': True, 'certificate_penalty': 123.0})
        self.contract.write({'retention_percent': 20.0, 'vat_percent': 15.0})
        self.env.flush_all()
        certificate.invalidate_recordset()
        self.assertEqual(self._figures(certificate), CERTIFIED)
        # a second certificate on the same contract is worked out afresh
        other = self._certificate()
        self.assertEqual(other.certificate_retention, 200.0)

    def test_changing_the_contract_keeps_the_figures(self):
        certificate = self._certificate()
        self._lock(certificate)
        second = self.contract.copy({'description': "Locked figures, other"})
        second.action_approve()
        certificate.write({'contract_id': second.id})
        certificate.invalidate_recordset()
        self.assertEqual(self._figures(certificate), CERTIFIED)

    def test_unlocking_recomputes_the_figures(self):
        certificate = self._certificate()
        self._lock(certificate)
        certificate.write({'certificate_locked': False})
        self.assertEqual(certificate.certificate_gross, 1000.0)
        self.assertEqual(certificate.certificate_retention, 100.0)
        self.assertEqual(certificate.certificate_net, 945.0)
