# -*- coding: utf-8 -*-
from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged

from .test_certified import approve_certificate


@tagged('post_install', '-at_install', 'construction_subcontract_certificate_lock')
class TestCertificateLock(TransactionCase):
    """The lines and sector claims of a certificate change only while it is a
    draft (or rejected): once submitted they are the work certified."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.requester = cls.env['res.users'].create({
            'name': "lock_requester", 'login': "lock_requester",
            'group_ids': [Command.set([
                cls.env.ref('base.group_user').id,
                cls.env.ref('construction_requests.group_request_user').id,
                cls.env.ref('construction_subcontract.group_subcontract_user').id])]})
        cls.project = cls.env['project.project'].create({'name': "Lock Project"})
        partner = cls.env['res.partner'].create(
            {'name': "Lock Subcontractor", 'is_company': True})
        cls.spc = cls.env.ref('construction_requests.request_type_spc')
        cls.contract = cls.env['construction.subcontract'].create({
            'description': "Lock contract", 'partner_id': partner.id,
            'project_id': cls.project.id, 'contract_type': 'unit_price',
            'item_ids': [Command.create({'outside_boq': True,
                'name': "Blockwork", 'quantity': 500.0, 'unit_price': 40.0,
                'sector_ids': [
                    Command.create({'name': "S1", 'quantity': 250.0,
                                    'unit_price': 40.0}),
                    Command.create({'name': "S2", 'quantity': 250.0,
                                    'unit_price': 40.0})],
            })],
        })
        cls.contract.action_approve()

    def _draft(self):
        item = self.contract.item_ids
        return self.env['construction.request'].with_user(self.requester).create({
            'request_type_id': self.spc.id,
            'project_id': self.project.id,
            'contract_id': self.contract.id,
            'certificate_line_ids': [Command.create({
                'item_id': item.id, 'unit_price': 40.0,
                'claim_ids': [Command.create({
                    'sector_id': item.sector_ids[0].id, 'quantity': 10.0})],
            })],
        })

    def test_requester_edits_a_draft(self):
        request = self._draft()
        line = request.certificate_line_ids
        claim = line.claim_ids
        claim.write({'quantity': 20.0})
        line.write({'unit_price': 41.0})
        line.write({'claim_ids': [Command.create({
            'sector_id': self.contract.item_ids.sector_ids[1].id,
            'quantity': 5.0})]})
        self.assertEqual(len(line.claim_ids), 2)
        line.claim_ids[1].unlink()
        self.assertEqual(len(line.claim_ids), 1)

    def test_a_submitted_certificate_is_locked(self):
        request = self._draft()
        request.action_submit()
        line = request.certificate_line_ids
        claim = line.claim_ids
        item = self.contract.item_ids
        with self.assertRaises(UserError):
            claim.write({'quantity': 99.0})
        with self.assertRaises(UserError):
            line.write({'unit_price': 1.0})
        with self.assertRaises(UserError):
            line.unlink()
        with self.assertRaises(UserError):
            claim.unlink()
        with self.assertRaises(UserError):
            self.env['construction.request.certificate.claim'].with_user(
                self.requester).create({
                    'line_id': line.id, 'sector_id': item.sector_ids[1].id,
                    'quantity': 1.0})
        with self.assertRaises(UserError):
            self.env['construction.request.certificate.line'].with_user(
                self.requester).create({
                    'request_id': request.id, 'item_id': item.id,
                    'unit_price': 1.0})
        with self.assertRaises(UserError):
            request.write({'certificate_line_ids': [Command.delete(line.id)]})
        self.assertEqual(claim.quantity, 10.0)

    def test_returned_certificate_is_editable_again(self):
        request = self._draft()
        request.action_submit()
        request.action_revise()
        self.assertEqual(request.state, 'draft')
        claim = request.certificate_line_ids.claim_ids
        claim.with_user(self.requester).write({'quantity': 12.0})
        self.assertEqual(claim.quantity, 12.0)

    def test_approved_stays_locked_and_the_system_still_writes(self):
        request = self._draft()
        request.action_submit()
        approve_certificate(request)
        line = request.certificate_line_ids
        with self.assertRaises(UserError):
            line.with_user(self.requester).write({'unit_price': 1.0})
        # the system (billing, receiving work) is not stopped
        line.sudo().write({'unit_price': 40.0})
