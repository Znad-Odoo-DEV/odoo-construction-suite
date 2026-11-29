# -*- coding: utf-8 -*-
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install', 'construction_subcontract_boq')
class TestSubcontractMenus(TransactionCase):
    """The subcontracts live inside Progress and Planning."""

    def test_menus_moved_under_progress_and_planning(self):
        section = self.env.ref('construction_project.menu_construction_procurement_root')
        for xmlid in ('menu_construction_subcontract_contracts',
                      'menu_construction_subcontract_items',
                      'menu_construction_subcontract_sectors'):
            menu = self.env.ref('construction_subcontract.' + xmlid)
            self.assertEqual(menu.parent_id, section, xmlid)
        config = self.env.ref('construction_subcontract.menu_construction_subcontract_config_work')
        self.assertEqual(
            config.parent_id,
            self.env.ref('construction_project.menu_construction_project_config'))

    def test_old_root_is_switched_off_not_deleted(self):
        root_id = self.env['ir.model.data']._xmlid_to_res_id(
            'construction_subcontract.menu_construction_subcontract_root')
        root = self.env['ir.ui.menu'].with_context(
            active_test=False).browse(root_id)
        self.assertTrue(root.exists())
        self.assertFalse(root.active)
