# -*- coding: utf-8 -*-
from odoo.tests import TransactionCase, new_test_user, tagged


@tagged('post_install', '-at_install', 'construction_payroll_employee_type')
class TestEmployeeTypeClassification(TransactionCase):
    """Odoo's Employee Type is the payroll classification: Odoo's own Employee
    type = office / engineer staff (staff sheet, no overtime), the Worker type
    this module adds and every other type, or none, are paid like labour
    (labour sheet, overtime). Nothing keeps a copy of it: Office Staff is read
    from the type each time and everything else reads the type itself."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.Employee = cls.env['hr.employee'].with_company(cls.company)
        cls.office_type = cls.env.ref('hr.contract_type_employee')
        cls.worker_type = cls.env.ref('construction_payroll.employee_type_worker')

    def test_worker_type_is_added(self):
        self.assertEqual(self.worker_type.code, 'worker')
        self.assertNotEqual(self.worker_type, self.office_type)
        self.assertLess(self.worker_type.sequence, self.env.ref('hr.contract_type_student').sequence)

    def test_new_hire_is_a_worker_paid_like_labour(self):
        emp = self.Employee.create({'name': 'Construction New Hire'})
        self.assertEqual(emp.employee_type_id, self.worker_type)
        self.assertFalse(emp._construction_office_staff())
        self.assertFalse(emp.construction_is_office_staff)

    def test_employee_type_employee_is_office_staff(self):
        emp = self.Employee.create({'name': 'Construction Office Engineer',
                                    'employee_type_id': self.office_type.id})
        self.assertEqual(emp._construction_office_staff(), emp)
        self.assertTrue(emp.construction_is_office_staff)
        emp.employee_type_id = self.worker_type
        self.assertFalse(emp._construction_office_staff(), "back to Worker: labour sheet and overtime again")
        self.assertFalse(emp.construction_is_office_staff)
        emp.employee_type_id = self.office_type
        self.assertEqual(emp._construction_office_staff(), emp)
        self.assertTrue(emp.construction_is_office_staff)

    def test_business_leader_is_office_staff(self):
        leader = self.Employee.create({
            'name': 'Construction Managing Director',
            'employee_type_id': self.env.ref('hr.contract_type_company_executive').id})
        self.assertEqual(leader._construction_office_staff(), leader)
        self.assertTrue(leader.construction_is_office_staff)
        self.assertIn(leader, self.Employee.search([('construction_is_office_staff', '=', True)]))

    def test_other_types_and_no_type_are_not_office_staff(self):
        for xmlid in ('hr.contract_type_student', 'hr.contract_type_intern',
                      'hr.contract_type_interim'):
            emp = self.Employee.create({'name': f'Construction {xmlid}',
                                        'employee_type_id': self.env.ref(xmlid).id})
            self.assertFalse(emp._construction_office_staff(), xmlid)
            self.assertFalse(emp.construction_is_office_staff, xmlid)
        untyped = self.Employee.create({'name': 'Construction No Type', 'employee_type_id': False})
        self.assertFalse(untyped.employee_type_id)
        self.assertFalse(untyped._construction_office_staff(), "no type at all is labour")
        self.assertFalse(untyped.construction_is_office_staff)

    def test_office_staff_search_follows_the_type(self):
        office = self.Employee.create({'name': 'Construction Search Office',
                                       'employee_type_id': self.office_type.id})
        archived = self.Employee.create({'name': 'Construction Search Office Left',
                                         'employee_type_id': self.office_type.id})
        archived.action_archive()
        others = self.Employee.create([
            {'name': 'Construction Search Worker', 'employee_type_id': self.worker_type.id},
            {'name': 'Construction Search Intern',
             'employee_type_id': self.env.ref('hr.contract_type_intern').id},
            {'name': 'Construction Search Untyped', 'employee_type_id': False},
        ])
        Employee = self.Employee.with_context(active_test=False)
        ids = (office | archived | others).ids
        self.assertEqual(Employee.search([('id', 'in', ids), ('construction_is_office_staff', '=', True)]),
                         office | archived)
        self.assertEqual(Employee.search([('id', 'in', ids), ('construction_is_office_staff', '=', False)]),
                         others)
        self.assertEqual(Employee.search([('id', 'in', ids), ('construction_is_office_staff', '!=', True)]),
                         others)

    def test_labour_sheet_and_payslip_wizard_follow_the_type(self):
        office = self.Employee.create({'name': 'Construction Office', 'employee_type_id': self.office_type.id})
        worker = self.Employee.create({'name': 'Construction Worker', 'employee_type_id': self.worker_type.id})
        intern = self.Employee.create({'name': 'Construction Intern',
                                       'employee_type_id': self.env.ref('hr.contract_type_intern').id})
        sheet = self.env['construction.attendance.sheet'].new({'company_id': self.company.id})
        sheet.only_employee_ids = office | worker | intern
        self.assertEqual(sheet._get_employees(), worker | intern, "office staff are not on the labour sheet")
        Wizard = self.env['construction.payslip.generate.wizard']
        self.assertTrue(Wizard.new({'employee_id': office.id}).is_office_staff)
        self.assertFalse(Wizard.new({'employee_id': worker.id}).is_office_staff)
        self.assertFalse(Wizard.new({'employee_id': intern.id}).is_office_staff)

    def test_copies_of_the_type_are_gone(self):
        fields_ = self.env['hr.employee']._fields
        self.assertNotIn('construction_workforce', fields_)
        self.assertFalse(fields_['construction_is_office_staff'].store,
                         "Office Staff is read from the type, never kept")

    def test_payroll_officers_without_hr_rights_see_their_side_only(self):
        """The labour / staff access domains read Office Staff, which reads
        the Employee Type, which only HR managers may read. The domains are
        evaluated as the system, so a payroll officer with no HR rights is
        not refused: each side sees its own fines, and a type change moves
        the fine to the other side."""
        office = self.Employee.create({'name': 'Construction Rule Office',
                                       'employee_type_id': self.office_type.id})
        worker = self.Employee.create({'name': 'Construction Rule Worker',
                                       'employee_type_id': self.worker_type.id})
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

        worker.employee_type_id = self.office_type
        self.env.flush_all()
        self.assertFalse(Fine.with_user(users['labour']).search(domain))
        self.assertEqual(Fine.with_user(users['staff']).search(domain), fines)

    def test_payroll_dashboard_counts_follow_the_type(self):
        self.Employee.create([
            {'name': 'Construction Count Office', 'employee_type_id': self.office_type.id},
            {'name': 'Construction Count Worker', 'employee_type_id': self.worker_type.id},
        ])
        user = new_test_user(
            self.env, 'construction_type_dash_labour',
            'hr.group_hr_user,construction_payroll.group_labour_payroll',
            company_id=self.company.id, company_ids=[(6, 0, self.company.ids)])
        # An HR officer, not an HR manager: the type itself is out of reach,
        # Office Staff is not.
        self.assertFalse(user.has_group('hr.group_hr_manager'))
        Employee = self.env['hr.employee'].with_user(user)
        expected_staff = Employee.search_count([('construction_is_office_staff', '=', True)])
        expected_labour = Employee.search_count([('construction_is_office_staff', '=', False)])
        self.assertTrue(expected_staff and expected_labour)
        dashboard = self.env['construction.payroll.dashboard'].with_user(user).new({})
        self.assertEqual(dashboard.staff_count, expected_staff)
        self.assertEqual(dashboard.labour_count, expected_labour)
        self.assertEqual(dashboard.staff_count + dashboard.labour_count,
                         Employee.search_count([]))
