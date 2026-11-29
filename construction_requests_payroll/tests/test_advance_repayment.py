# -*- coding: utf-8 -*-
from odoo import Command
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install', 'construction_advance_repayment')
class TestAdvanceRepayment(TransactionCase):
    """How an approved advance is paid back follows what the request says."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.asr_type = cls.env.ref('construction_requests.request_type_asr')
        cls.employee = cls.env['hr.employee'].create({'name': "Repayment Test Employee"})
        # Salary Adjustments for advances need a type; a database that has not
        # set one yet gets one here, so the salary path is the adjustment path.
        deduction = cls.env.ref('construction_payroll.attachment_type_advance_deduction')
        if not deduction.input_type_ids:
            input_type = cls.env['hr.payslip.input.type'].search([], limit=1) or \
                cls.env['hr.payslip.input.type'].create({'name': "Advance Test", 'code': 'ADVTEST'})
            deduction.input_type_ids = [Command.link(input_type.id)]

    def _approved(self, method):
        request = self.env['construction.request'].create({
            'request_type_id': self.asr_type.id,
            'description': "Advance for family expenses",
            'employee_id': self.employee.id,
            'amount': 3000.0,
            'installment_count': 3,
            'advance_reason': "Family expenses",
            'repayment_method': method,
        })
        request.action_generate_installments()
        # What the Approve button runs once the request is approved.
        request._on_approved()
        return request

    def _deductions(self, advance):
        return self.env['construction.attachment'].search([('advance_id', '=', advance.id)])

    def _adjustments(self):
        return self.env['hr.salary.attachment'].search([('employee_ids', 'in', self.employee.ids)])

    def test_paid_separately_takes_nothing_from_the_salary(self):
        request = self._approved('separately')
        advance = request.advance_id
        self.assertTrue(advance, "the advance is still made, so what is owed shows")
        self.assertEqual(advance.total_amount, 3000.0)
        self.assertEqual(len(advance.installment_ids), 3, "the schedule is kept")
        self.assertEqual(advance.outstanding_amount, 3000.0)
        self.assertFalse(advance.salary_adjustment_id)
        self.assertFalse(self._adjustments(), "no Salary Adjustment on the employee")
        self.assertFalse(self._deductions(advance), "no deduction row for any month")
        self.assertTrue(any("paid back separately" in (m.body or '') for m in request.message_ids),
                        "the chatter says the salary is left alone")

    def test_salary_deduction_still_deducts(self):
        advance = self._approved('salary').advance_id
        self.assertTrue(advance.salary_adjustment_id, "a salary repayment opens its adjustment")
        self.assertEqual(advance.salary_adjustment_id.total_amount, 3000.0)
        self.assertEqual(self._adjustments(), advance.salary_adjustment_id)

    def test_separately_paid_advance_closes_when_its_installments_are_ticked(self):
        advance = self._approved('separately').advance_id
        advance.installment_ids.write({'paid': True})
        self.assertEqual(advance.outstanding_amount, 0.0)
        self.assertEqual(advance.state, 'closed')

    def test_approving_twice_makes_one_advance(self):
        request = self._approved('separately')
        advance = request.advance_id
        request._on_approved()
        self.assertEqual(request.advance_id, advance)
        self.assertEqual(self.env['construction.advance'].search_count([('employee_id', '=', self.employee.id)]), 1)
        self.assertFalse(self._adjustments())
