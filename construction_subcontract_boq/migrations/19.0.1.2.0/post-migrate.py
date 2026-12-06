# -*- coding: utf-8 -*-
"""Margin % was stored as 26.15 and shown by the percentage widget (x100). It
is now a ratio (0.2615). A change of code does not recompute a stored field,
so it is recomputed here, through the ORM."""
from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    for model in ('construction.subcontract.item', 'construction.subcontract'):
        records = env[model].with_context(active_test=False).search([])
        env.add_to_compute(env[model]._fields['margin_percent'], records)
    env.flush_all()
