# -*- coding: utf-8 -*-
from odoo import Command
from odoo.exceptions import AccessError
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install', 'construction_subcontract_company')
class TestSubcontractMultiCompany(TransactionCase):
    """A company sees its own subcontracts, rates and retention only."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.company_b = cls.env['res.company'].create({
            'name': "Northwind Builders",
            'currency_id': cls.company.currency_id.id,
        })

        def user(login, company):
            return cls.env['res.users'].with_context(no_reset_password=True).create({
                'name': login.replace('_', ' ').title(),
                'login': login,
                'company_id': company.id,
                'company_ids': [Command.set(company.ids)],
                'group_ids': [Command.set([
                    cls.env.ref('base.group_user').id,
                    cls.env.ref('construction_subcontract.group_subcontract_user').id])],
            })
        cls.user_a = user('sub_user_a', cls.company)
        cls.user_b = user('sub_user_b', cls.company_b)
        cls.user_both = user('sub_user_both', cls.company)
        cls.user_both.company_ids = [Command.link(cls.company_b.id)]
        partner = cls.env['res.partner'].create(
            {'name': "Rate Only Subcontractor", 'is_company': True})

        def contract(company):
            project = cls.env['project.project'].with_company(company).create({
                'name': "Job of %s" % company.name, 'company_id': company.id})
            return cls.env['construction.subcontract'].with_company(company).create({
                'description': "Blockwork",
                'partner_id': partner.id,
                'project_id': project.id,
                'company_id': company.id,
                'item_ids': [Command.create({
                    'name': "Blocks", 'quantity': 10.0, 'unit_price': 5.0,
                    'sector_ids': [Command.create({
                        'name': "Level 1", 'quantity': 10.0,
                        'unit_price': 5.0})],
                })],
            })
        cls.contract_a = contract(cls.company)
        cls.contract_b = contract(cls.company_b)

    def test_a_company_sees_its_own_subcontracts_only(self):
        Contract = self.env['construction.subcontract']
        Item = self.env['construction.subcontract.item']
        Sector = self.env['construction.subcontract.sector']
        self.assertEqual(Contract.with_user(self.user_a).search([]),
                         self.contract_a)
        self.assertEqual(Item.with_user(self.user_a).search([]).contract_id,
                         self.contract_a)
        self.assertEqual(
            Sector.with_user(self.user_b).search([]).item_id.contract_id,
            self.contract_b)
        with self.assertRaises(AccessError):
            self.contract_b.with_user(self.user_a).read(['amount_untaxed'])
        with self.assertRaises(AccessError):
            self.contract_a.with_user(self.user_b).write({'description': "x"})

    def test_a_user_of_both_companies_sees_both(self):
        both = [self.company.id, self.company_b.id]
        Contract = self.env['construction.subcontract'].with_user(self.user_both)
        self.assertEqual(
            Contract.with_context(allowed_company_ids=both).search([]),
            self.contract_a | self.contract_b)
        self.assertEqual(
            Contract.with_context(allowed_company_ids=[self.company.id]).search([]),
            self.contract_a)
