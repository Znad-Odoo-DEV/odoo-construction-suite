# -*- coding: utf-8 -*-
import importlib.util
import os

from odoo import Command
from odoo.tests import TransactionCase, tagged

from .test_certified import approve_certificate


@tagged('post_install', '-at_install', 'construction_subcontract_advance_recovery')
class TestAdvanceRecovery(TransactionCase):
    """A certificate recovers the advance at the contract's rate, and never
    more than is left of it: what the approved certificates drew, less what
    the approved certificates before it took back."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.project = cls.env['project.project'].create({'name': "Advance Project"})
        cls.partner = cls.env['res.partner'].create(
            {'name': "Advance Subcontractor", 'is_company': True})
        cls.spc = cls.env.ref('construction_requests.request_type_spc')

    def _contract(self, **extra):
        contract = self.env['construction.subcontract'].create(dict({
            'description': "Advance recovered",
            'partner_id': self.partner.id,
            'project_id': self.project.id,
            'contract_type': 'unit_price',
            'has_advance': True, 'advance_recovery_percent': 50.0,
            'vat_applicable': True, 'vat_percent': 5.0,
            'item_ids': [Command.create({'outside_boq': True,
                'name': "Works", 'quantity': 1.0, 'unit_price': 100000.0,
                'sector_ids': [Command.create({
                    'name': "Block A", 'quantity': 100.0,
                    'unit_price': 1000.0})],
            })],
        }, **extra))
        contract.action_approve()
        return contract

    def _certificate(self, contract, amount, advance=False, approve=True):
        item = contract.item_ids
        request = self.env['construction.request'].create({
            'request_type_id': self.spc.id,
            'project_id': self.project.id,
            'contract_id': contract.id,
            'certificate_line_ids': [Command.create({
                'item_id': item.id, 'unit_price': amount,
                'is_advance_payment': advance,
                'claim_ids': [Command.create({
                    'sector_id': item.sector_ids.id, 'quantity': 1.0})],
            })],
        })
        request.action_submit()
        return approve_certificate(request) if approve else request

    def test_recovery_stops_at_the_advance_drawn(self):
        contract = self._contract()
        self._certificate(contract, 1000.0, advance=True)
        first = self._certificate(contract, 1500.0)
        # 50% of 1,500 is 750, and 1,000 was drawn
        self.assertAlmostEqual(first.certificate_advance_recovery, 750.0, 2)
        second = self._certificate(contract, 1000.0)
        # 50% of 1,000 is 500, and only 250 is left to recover
        self.assertAlmostEqual(second.certificate_advance_recovery, 250.0, 2)
        self.assertAlmostEqual(second.certificate_subtotal, 750.0, 2)
        self.assertAlmostEqual(second.certificate_net, 787.5, 2)
        third = self._certificate(contract, 1000.0)
        self.assertEqual(third.certificate_advance_recovery, 0.0)
        self.assertAlmostEqual(third.certificate_subtotal, 1000.0, 2)
        contract.invalidate_recordset()
        self.assertAlmostEqual(contract.advance_drawn, 1000.0, 2)
        self.assertAlmostEqual(contract.advance_recovered, 1000.0, 2)
        self.assertAlmostEqual(contract.advance_balance, 0.0, 2)

    def test_nothing_is_recovered_before_the_advance_is_approved(self):
        contract = self._contract()
        advance = self._certificate(contract, 1000.0, advance=True,
                                    approve=False)
        work = self._certificate(contract, 1500.0, approve=False)
        # the advance is in review: nothing is paid, so nothing comes back
        self.assertEqual(work.certificate_advance_recovery, 0.0)
        self.assertEqual(contract.advance_balance, 0.0)
        approve_certificate(advance)
        # approving the work works its figures out again, against the
        # advance approved since it was submitted
        approve_certificate(work)
        self.assertAlmostEqual(work.certificate_advance_recovery, 750.0, 2)
        self.assertAlmostEqual(work.certificate_subtotal, 750.0, 2)
        contract.invalidate_recordset()
        self.assertAlmostEqual(contract.advance_balance, 250.0, 2)

    def test_two_certificates_in_review_share_what_is_left(self):
        contract = self._contract()
        self._certificate(contract, 1000.0, advance=True)
        first = self._certificate(contract, 1500.0, approve=False)
        second = self._certificate(contract, 1500.0, approve=False)
        # each sees the 1,000 left while the other is not approved
        self.assertAlmostEqual(first.certificate_advance_recovery, 750.0, 2)
        self.assertAlmostEqual(second.certificate_advance_recovery, 750.0, 2)
        approve_certificate(first)
        approve_certificate(second)
        self.assertAlmostEqual(second.certificate_advance_recovery, 250.0, 2)
        contract.invalidate_recordset()
        self.assertAlmostEqual(contract.advance_recovered, 1000.0, 2)
        self.assertAlmostEqual(contract.advance_balance, 0.0, 2)

    def test_advance_paid_outside_the_certificates(self):
        # No certificate draws it: the advance agreed on the contract is the
        # one paid, before the system or on a bill of its own.
        contract = self._contract(advance_amount=600.0)
        self.assertAlmostEqual(contract.advance_drawn, 600.0, 2)
        first = self._certificate(contract, 1000.0)
        self.assertAlmostEqual(first.certificate_advance_recovery, 500.0, 2)
        second = self._certificate(contract, 1000.0)
        self.assertAlmostEqual(second.certificate_advance_recovery, 100.0, 2)
        contract.invalidate_recordset()
        self.assertAlmostEqual(contract.advance_balance, 0.0, 2)

    def test_an_advance_not_known_caps_nothing(self):
        # No certificate draws it and no Advance is typed: as on a contract
        # imported from an earlier system, the recovery is the rate, uncapped, and
        # the contract shows it recovered with nothing drawn.
        contract = self._contract()
        request = self._certificate(contract, 1000.0)
        self.assertAlmostEqual(request.certificate_advance_recovery, 500.0, 2)
        contract.invalidate_recordset()
        self.assertEqual(contract.advance_drawn, 0.0)
        self.assertAlmostEqual(contract.advance_balance, -500.0, 2)

    def test_approved_certificates_keep_what_they_recovered(self):
        contract = self._contract()
        self._certificate(contract, 1000.0, advance=True)
        first = self._certificate(contract, 1500.0)
        second = self._certificate(contract, 3000.0)
        pending = self._certificate(contract, 1000.0, approve=False)
        self.assertAlmostEqual(first.certificate_advance_recovery, 750.0, 2)
        self.assertAlmostEqual(second.certificate_advance_recovery, 250.0, 2)
        self.assertEqual((first | second).mapped('certificate_locked'),
                         [True, True])
        contract.advance_recovery_percent = 20.0
        # approved and locked: as approved, whatever the contract says now
        self.assertAlmostEqual(first.certificate_advance_recovery, 750.0, 2)
        self.assertAlmostEqual(second.certificate_advance_recovery, 250.0, 2)
        # still on its way: worked out again, with nothing left to recover
        self.assertEqual(pending.certificate_advance_recovery, 0.0)
        contract.invalidate_recordset()
        self.assertAlmostEqual(contract.advance_balance, 0.0, 2)

    def test_reopened_certificate_is_unlocked_and_worked_out_again(self):
        # A certificate locked at its figures - as an import locks the old
        # ones - and then cancelled and reset to draft is certified
        # afresh: the lock goes and the money follows the contract today.
        contract = self._contract(advance_amount=600.0)
        request = self._certificate(contract, 1000.0, approve=False)
        request.with_context(tracking_disable=True, mail_notrack=True).write({
            'certificate_advance_recovery': 77.0, 'certificate_locked': True})
        request.action_cancel()
        request.action_reset_to_draft()
        self.assertEqual(request.state, 'draft')
        self.assertFalse(request.certificate_locked)
        self.assertAlmostEqual(request.certificate_advance_recovery, 500.0, 2)

    def test_migration_locks_the_approved_certificates_silently(self):
        contract = self._contract(advance_amount=600.0)
        approved = self._certificate(contract, 1000.0)
        pending = self._certificate(contract, 1000.0, approve=False)
        # as an approved certificate of an older version stands
        self.env.flush_all()
        self.env.cr.execute(
            "UPDATE construction_request SET certificate_locked = FALSE WHERE id = %s",
            [approved.id])
        self.env.invalidate_all()
        self.assertFalse(approved.certificate_locked)
        self.env.cr.execute(
            "SELECT write_date FROM construction_request WHERE id = %s", [approved.id])
        written = self.env.cr.fetchone()[0]
        domain = [('model', '=', 'construction.request'),
                  ('res_id', 'in', (approved | pending).ids)]
        messages = self.env['mail.message'].search_count(domain)
        path = os.path.join(
            os.path.dirname(os.path.dirname(__file__)),
            'migrations', '19.0.1.1.0', 'pre-migrate.py')
        spec = importlib.util.spec_from_file_location('pre_migrate', path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        module.migrate(self.env.cr, '19.0.1.0.0')
        self.env.invalidate_all()
        self.assertTrue(approved.certificate_locked)
        self.assertFalse(pending.certificate_locked)
        self.env.cr.execute(
            "SELECT write_date FROM construction_request WHERE id = %s", [approved.id])
        self.assertEqual(self.env.cr.fetchone()[0], written)
        self.assertEqual(self.env['mail.message'].search_count(domain), messages)
        # from now on a change of terms leaves it as it was approved
        contract.advance_recovery_percent = 10.0
        self.assertAlmostEqual(approved.certificate_advance_recovery, 500.0, 2)
        self.assertAlmostEqual(pending.certificate_advance_recovery, 100.0, 2)
        # and running it again changes nothing
        module.migrate(self.env.cr, '19.0.1.0.0')

    def test_unlocked_certificate_is_capped_like_the_others(self):
        contract = self._contract(advance_amount=600.0)
        request = self._certificate(contract, 2000.0)
        self.assertAlmostEqual(request.certificate_advance_recovery, 600.0, 2)
        request.with_context(tracking_disable=True, mail_notrack=True).write({
            'certificate_advance_recovery': 900.0, 'certificate_locked': True})
        self.assertEqual(request.certificate_advance_recovery, 900.0)
        request.certificate_locked = False
        self.assertAlmostEqual(request.certificate_advance_recovery, 600.0, 2)
