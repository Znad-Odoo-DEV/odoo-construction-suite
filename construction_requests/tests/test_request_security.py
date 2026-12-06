# -*- coding: utf-8 -*-
from odoo import Command
from odoo.exceptions import AccessError
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install', 'construction_request_security')
class TestRequestSecurity(TransactionCase):
    """Who may move a request, and whose lines they may touch."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.company_b = cls.env['res.company'].create({
            'name': "Northwind Builders",
            'currency_id': cls.company.currency_id.id,
        })

        def user(login, company, *xmlids):
            return cls.env['res.users'].with_context(no_reset_password=True).create({
                'name': login.replace('_', ' ').title(),
                'login': login,
                'company_id': company.id,
                'company_ids': [Command.set(company.ids)],
                'group_ids': [Command.set(
                    [cls.env.ref('base.group_user').id]
                    + [cls.env.ref(x).id for x in xmlids])],
            })
        cls.requester = user('req_sec_one', cls.company,
                             'construction_requests.group_request_user')
        cls.other = user('req_sec_two', cls.company,
                         'construction_requests.group_request_user')
        cls.reviewer = user('req_sec_pe', cls.company,
                            'construction_requests.group_request_pe_review')
        cls.approver = user('req_sec_appr', cls.company,
                            'construction_requests.group_request_approver')
        cls.manager_b = user('req_sec_mgr_b', cls.company_b,
                             'construction_requests.group_request_manager')
        cls.both = user('req_sec_both', cls.company,
                        'construction_requests.group_request_manager')
        cls.both.company_ids = [Command.link(cls.company_b.id)]

        cls.project = cls.env['project.project'].create({
            'name': "Cedar Tower", 'company_id': cls.company.id})
        cls.vo_type = cls.env.ref('construction_requests.request_type_vo')
        cls.asr_type = cls.env.ref('construction_requests.request_type_asr')

    def _request(self, user=None, company=None):
        """A variation order: raised on a project, no HR review."""
        return self.env['construction.request'].with_user(user or self.requester).create({
            'request_type_id': self.vo_type.id,
            'description': "Extra tiling to the lobby",
            'project_id': self.project.id,
            'company_id': (company or self.company).id,
            'amount': 5000.0,
        })

    def _advance(self, user=None):
        """An advance request with one repayment line."""
        return self.env['construction.request'].with_user(user or self.requester).create({
            'request_type_id': self.asr_type.id,
            'description': "Advance for family expenses",
            'company_id': self.company.id,
            'amount': 500.0,
            'installment_ids': [Command.create({
                'name': "Installment no.01", 'due_date': '2026-12-01',
                'amount': 500.0})],
        })

    def test_a_requester_cannot_approve_their_own_request_by_writing(self):
        request = self._request()
        for vals in ({'state': 'approved'},
                     {'state': 'to_approve'},
                     {'approver_id': self.requester.id},
                     {'pe_reviewer_id': self.requester.id}):
            with self.assertRaises(AccessError, msg=str(vals)):
                request.write(vals)
        self.assertEqual(request.state, 'draft')

    def test_a_requester_cannot_create_an_approved_request(self):
        with self.assertRaises(AccessError):
            self.env['construction.request'].with_user(self.requester).create({
                'request_type_id': self.vo_type.id,
                'description': "Already approved",
                'project_id': self.project.id,
                'state': 'approved',
            })

    def test_the_buttons_still_walk_a_request_through(self):
        request = self._request()
        request.action_submit()
        self.assertEqual(request.state, 'pe_review')
        request.with_user(self.reviewer).action_pe_review()
        self.assertEqual(request.state, 'to_approve')
        with self.assertRaises(AccessError):
            request.action_approve()  # the requester is not the approver
        request.with_user(self.approver).action_approve()
        self.assertEqual(request.state, 'approved')
        self.assertEqual(request.approver_id, self.approver)

    def test_a_requester_cannot_touch_the_lines_of_another_request(self):
        mine = self._advance()
        theirs = self._advance(user=self.other)
        self.assertEqual(
            self.env['construction.request.installment'].with_user(self.requester)
            .search([('request_id', 'in', (mine | theirs).ids)]).request_id,
            mine)
        their_line = theirs.sudo().installment_ids
        with self.assertRaises(AccessError):
            their_line.with_user(self.requester).write({'amount': 50.0})
        with self.assertRaises(AccessError):
            their_line.with_user(self.requester).unlink()
        mine.installment_ids.write({'amount': 600.0})
        self.assertEqual(mine.installment_ids.amount, 600.0)

    def test_a_company_sees_its_own_request_lines_only(self):
        request = self._advance()
        line = request.sudo().installment_ids
        Line = self.env['construction.request.installment']
        self.assertFalse(Line.with_user(self.manager_b).search(
            [('id', '=', line.id)]))
        with self.assertRaises(AccessError):
            line.with_user(self.manager_b).read(['amount'])
        self.assertEqual(
            Line.with_user(self.both).with_context(
                allowed_company_ids=[self.company.id, self.company_b.id]
            ).search([('id', '=', line.id)]), line)
