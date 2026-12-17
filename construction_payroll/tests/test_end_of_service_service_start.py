# -*- coding: utf-8 -*-
from datetime import date

from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install', 'construction_payroll_eos_service_start')
class TestEndOfServiceServiceStart(TransactionCase):
    """The service of an end of service settlement runs from the
    first day of the employee's continuous service, not from the start of
    the current contract: a renewal keeps the years before it, a rehire
    after a break does not bring the settled period back."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Eos = cls.env['construction.end.of.service']
        cls.Employee = cls.env['hr.employee'].with_company(cls.env.company)

    def _employee(self, name, first, second=None):
        """An employee whose first contract runs ``first`` = (start, end) and,
        when given, a later contract ``second`` = (start, end)."""
        employee = self.Employee.create({'name': name, 'wage': 3000})
        employee.version_id.write({
            'date_version': first[0], 'contract_date_start': first[0], 'contract_date_end': first[1],
        })
        if second:
            employee.create_version({
                'date_version': second[0], 'contract_date_start': second[0], 'contract_date_end': second[1],
                'wage': 3000,
            })
        employee.invalidate_recordset()
        return employee

    def _settle(self, employee, last_day, **extra):
        # the real entry point: a new settlement refreshes itself from the employee
        return self.Eos.create(dict({'employee_id': employee.id, 'last_day_of_duty': last_day}, **extra))

    def test_single_contract(self):
        employee = self._employee('EOS One Contract', (date(2020, 1, 1), False))
        eos = self._settle(employee, date(2025, 6, 30))
        self.assertEqual(eos.joining_date, date(2020, 1, 1))
        self.assertEqual((eos.gratuity_years, eos.gratuity_months, eos.gratuity_days), (5, 5, 29))

    def test_renewed_contract_keeps_the_years_before_it(self):
        employee = self._employee('EOS Renewed', (date(2018, 1, 1), date(2021, 12, 31)), (date(2022, 1, 1), False))
        self.assertEqual(len(employee.version_ids), 2, "two contract versions expected")
        self.assertEqual(employee.contract_date_start, date(2022, 1, 1), "the current contract is the renewal")
        eos = self._settle(employee, date(2025, 12, 31))
        self.assertEqual(eos.joining_date, date(2018, 1, 1))
        self.assertEqual((eos.gratuity_years, eos.gratuity_months, eos.gratuity_days), (7, 11, 30))
        self.assertAlmostEqual(eos.years_of_service, (date(2025, 12, 31) - date(2018, 1, 1)).days / 365.0)
        self.assertGreater(eos.gratuity_amount, 0.0)

    def test_rehire_after_a_break_starts_again(self):
        # negative case: the first contract ended two years before the rehire
        employee = self._employee('EOS Rehired', (date(2015, 1, 1), date(2016, 12, 31)), (date(2019, 3, 1), False))
        eos = self._settle(employee, date(2025, 2, 28))
        self.assertEqual(eos.joining_date, date(2019, 3, 1))
        self.assertEqual((eos.gratuity_years, eos.gratuity_months, eos.gratuity_days), (5, 11, 27))

    def test_excluded_days_still_come_off(self):
        employee = self._employee('EOS Excluded', (date(2018, 1, 1), date(2021, 12, 31)), (date(2022, 1, 1), False))
        eos = self._settle(employee, date(2025, 12, 31), service_excluded_days=31)
        eos.action_refresh()
        self.assertEqual(eos.joining_date, date(2018, 1, 1))
        # 31 Dec 2025 less 31 days = 30 Nov 2025
        self.assertEqual((eos.gratuity_years, eos.gratuity_months, eos.gratuity_days), (7, 10, 29))

    def test_departed_employee_with_an_archived_contract_version(self):
        # The shape of the employees who left: the contract sits on an
        # archived version, the current one has no contract dates
        employee = self._employee('EOS Departed', (date(2019, 6, 1), date(2026, 7, 13)))
        contract = employee.version_id
        employee.create_version({
            'date_version': date(2026, 6, 7), 'contract_date_start': False, 'contract_date_end': False,
        })
        contract.active = False
        employee.with_context(no_wizard=True).action_archive()
        employee.invalidate_recordset()
        self.assertFalse(employee.contract_date_start, "the current version carries no contract")
        eos = self._settle(employee, date(2026, 6, 30))
        self.assertEqual(eos.joining_date, date(2019, 6, 1))
        self.assertEqual((eos.gratuity_years, eos.gratuity_months, eos.gratuity_days), (7, 0, 29))

    def test_a_paid_settlement_keeps_its_joining_date(self):
        employee = self._employee('EOS Paid', (date(2020, 1, 1), False))
        eos = self._settle(employee, date(2025, 6, 30))
        eos.state = 'paid'
        employee.version_id.contract_date_start = date(2019, 1, 1)
        eos.invalidate_recordset()
        self.assertEqual(eos.joining_date, date(2020, 1, 1))
