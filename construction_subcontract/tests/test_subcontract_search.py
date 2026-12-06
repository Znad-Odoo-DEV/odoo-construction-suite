# -*- coding: utf-8 -*-
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install', 'construction_subcontract_search')
class TestSubcontractSearch(TransactionCase):
    """Typing in a Subcontract field finds the contract by its reference, title,
    the subcontractor's quotation reference or the subcontractor's name."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.project = cls.env['project.project'].create({'name': "Search Project"})
        cls.partner = cls.env['res.partner'].create(
            {'name': "Cedar Tiling Works", 'is_company': True})
        cls.contract = cls.env['construction.subcontract'].create({
            'description': "Ceramic tiling ground floor",
            'partner_id': cls.partner.id,
            'project_id': cls.project.id,
            'quotation_ref': "CTW-Q-7781",
        })
        cls.other = cls.env['construction.subcontract'].create({
            'description': "Gypsum ceiling",
            'partner_id': cls.env['res.partner'].create(
                {'name': "Other Ceilings", 'is_company': True}).id,
            'project_id': cls.project.id,
        })

    def _found(self, text):
        return [r[0] for r in self.env['construction.subcontract'].name_search(text)]

    def test_search_by_each_field(self):
        for text in (self.contract.name, "Ceramic tiling", "CTW-Q-7781", "Cedar Tiling"):
            found = self._found(text)
            self.assertIn(self.contract.id, found, text)
            self.assertNotIn(self.other.id, found, text)

    def test_search_finds_nothing_for_unknown_text(self):
        self.assertEqual(self._found("no such contract zzz"), [])
