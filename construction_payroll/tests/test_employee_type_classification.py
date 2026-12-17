# -*- coding: utf-8 -*-
from odoo.tests import TransactionCase, new_test_user, tagged


@tagged('post_install', '-at_install', 'construction_payroll_employee_type')
class TestEmployeeTypeClassification(TransactionCase):
    """Odoo's Employee Type is the payroll classification: Employee = office /
    engineer staff (staff sheet, no overtime), every other type is paid like
    labour (labour sheet, overtime). Nothing keeps a copy of it: the Office
    Staff field is gone and everything reads Employee Type."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.Employee = cls.env['hr.employee'].with_company(cls.company)

    def test_new_hire_is_a_worker_paid_like_labour(self):
        emp = self.Employee.create({'name': 'Construction New Hire'})
        self.assertEqual(emp.employee_type, 'worker')
        self.assertFalse(emp._construction_office_staff())

    def test_employee_type_employee_is_office_staff(self):
        emp = self.Employee.create({'name': 'Construction Office Engineer', 'employee_type': 'employee'})
        self.assertEqual(emp._construction_office_staff(), emp)
        emp.employee_type = 'worker'
        self.assertFalse(emp._construction_office_staff(), "back to Worker: labour sheet and overtime again")
        emp.employee_type = 'employee'
        self.assertEqual(emp._construction_office_staff(), emp)

    def test_other_types_are_not_office_staff(self):
        for kind in ('student', 'trainee', 'contractor', 'freelance'):
            emp = self.Employee.create({'name': f'Construction {kind}', 'employee_type': kind})
            self.assertFalse(emp._construction_office_staff(), kind)

    def test_labour_sheet_and_payslip_wizard_follow_the_type(self):
        office = self.Employee.create({'name': 'Construction Office', 'employee_type': 'employee'})
        worker = self.Employee.create({'name': 'Construction Worker', 'employee_type': 'worker'})
        sheet = self.env['construction.attendance.sheet'].new({'company_id': self.company.id})
        sheet.only_employee_ids = office | worker
        self.assertEqual(sheet._get_employees(), worker, "office staff are not on the labour sheet")
        Wizard = self.env['construction.payslip.generate.wizard']
        self.assertTrue(Wizard.new({'employee_id': office.id}).is_office_staff)
        self.assertFalse(Wizard.new({'employee_id': worker.id}).is_office_staff)

    def test_copies_of_the_type_are_gone(self):
        fields_ = self.env['hr.employee']._fields
        self.assertNotIn('construction_workforce', fields_)
        self.assertNotIn('construction_is_office_staff', fields_)

    def test_payroll_officers_without_hr_rights_see_their_side_only(self):
        """The labour / staff record rules read Employee Type, which only HR
        officers may read. The rules are evaluated as the system, so a
        payroll officer with no HR rights is not refused: each side sees its
        own fines, and a type change moves the fine to the other side."""
        office = self.Employee.create({'name': 'Construction Rule Office', 'employee_type': 'employee'})
        worker = self.Employee.create({'name': 'Construction Rule Worker', 'employee_type': 'worker'})
        Fine = self.env['construction.fine']
        fines = Fine.create([{'employee_id': office.id}, {'employee_id': worker.id}])
        office_fine, worker_fine = fines
        users = {}
        for side in ('labour', 'staff'):
            users[side] = new_test_user(
                self.env, f'construction_type_rule_{side}',
                f'base.group_user,construction_payroll.group_{side}_payroll',
                company_id=self.company.id, company_ids=[(6, 0, self.company.ids)])
            self.assertFalse(users[side].has_group('hr.group_hr_user'))
        domain = [('id', 'in', fines.ids)]
        self.assertEqual(Fine.with_user(users['labour']).search(domain), worker_fine)
        self.assertEqual(Fine.with_user(users['staff']).search(domain), office_fine)

        worker.employee_type = 'employee'
        self.env.flush_all()
        self.assertFalse(Fine.with_user(users['labour']).search(domain))
        self.assertEqual(Fine.with_user(users['staff']).search(domain), fines)

    def test_payroll_dashboard_counts_follow_the_type(self):
        self.Employee.create([
            {'name': 'Construction Count Office', 'employee_type': 'employee'},
            {'name': 'Construction Count Worker', 'employee_type': 'worker'},
        ])
        user = new_test_user(
            self.env, 'construction_type_dash_labour',
            'hr.group_hr_user,construction_payroll.group_labour_payroll',
            company_id=self.company.id, company_ids=[(6, 0, self.company.ids)])
        Employee = self.env['hr.employee'].with_user(user)
        expected_staff = Employee.search_count([('employee_type', '=', 'employee')])
        expected_labour = Employee.search_count([('employee_type', '!=', 'employee')])
        self.assertTrue(expected_staff and expected_labour)
        dashboard = self.env['construction.payroll.dashboard'].with_user(user).new({})
        self.assertEqual(dashboard.staff_count, expected_staff)
        self.assertEqual(dashboard.labour_count, expected_labour)
        self.assertEqual(dashboard.staff_count + dashboard.labour_count,
                         Employee.search_count([]))
