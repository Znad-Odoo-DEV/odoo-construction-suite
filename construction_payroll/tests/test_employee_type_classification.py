# -*- coding: utf-8 -*-
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install', 'construction_payroll_employee_type')
class TestEmployeeTypeClassification(TransactionCase):
    """Odoo's Employee Type is the payroll classification:
    Employee = office / engineer staff (staff sheet, no overtime), every other
    type is paid like labour (labour sheet, overtime)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.Employee = cls.env['hr.employee'].with_company(cls.company)

    def test_new_hire_is_a_worker_paid_like_labour(self):
        emp = self.Employee.create({'name': 'Construction New Hire'})
        self.assertEqual(emp.employee_type, 'worker')
        self.assertFalse(emp.construction_is_office_staff)

    def test_employee_type_employee_is_office_staff(self):
        emp = self.Employee.create({'name': 'Construction Office Engineer', 'employee_type': 'employee'})
        self.assertTrue(emp.construction_is_office_staff)
        emp.employee_type = 'worker'
        self.assertFalse(emp.construction_is_office_staff, "back to Worker: labour sheet and overtime again")
        emp.employee_type = 'employee'
        self.assertTrue(emp.construction_is_office_staff)

    def test_other_types_are_not_office_staff(self):
        for kind in ('student', 'trainee', 'contractor', 'freelance'):
            emp = self.Employee.create({'name': f'Construction {kind}', 'employee_type': kind})
            self.assertFalse(emp.construction_is_office_staff, kind)

    def test_labour_sheet_and_payslip_wizard_follow_the_type(self):
        office = self.Employee.create({'name': 'Construction Office', 'employee_type': 'employee'})
        worker = self.Employee.create({'name': 'Construction Worker', 'employee_type': 'worker'})
        sheet = self.env['construction.attendance.sheet'].new({'company_id': self.company.id})
        sheet.only_employee_ids = office | worker
        self.assertEqual(sheet._get_employees(), worker, "office staff are not on the labour sheet")
        Wizard = self.env['construction.payslip.generate.wizard']
        self.assertTrue(Wizard.new({'employee_id': office.id}).is_office_staff)
        self.assertFalse(Wizard.new({'employee_id': worker.id}).is_office_staff)

    def test_workforce_field_is_gone(self):
        self.assertNotIn('construction_workforce', self.env['hr.employee']._fields)
