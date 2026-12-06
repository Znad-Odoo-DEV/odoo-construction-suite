# -*- coding: utf-8 -*-
"""Recompute two stored figures whose rule changed in 19.0.1.2.0.

1. Margin % was stored as 26.15 and shown by the percentage widget (x100). It
   is now a ratio (0.2615).
2. A Variation Order's items count in their section, package and bill totals
   only once the order is approved. A bill that already held items of a
   pending or rejected order kept them in its stored total.

A change of code does not recompute a stored field, so both are recomputed
here, through the ORM.
"""
from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    Section = env['construction.boq.section']
    Package = env['construction.boq.package']
    Boq = env['construction.boq']
    Line = env['construction.boq.line']

    variation = Line.with_context(active_test=False).search(
        [('is_variation', '=', True)])
    if variation:
        sections = variation.section_id
        packages = Package.with_context(active_test=False).search(
            [('line_ids', 'in', variation.ids)])
        for fname in ('amount_total', 'amount_cost'):
            env.add_to_compute(Section._fields[fname], sections)
            env.add_to_compute(Package._fields[fname], packages)
        env.flush_all()
        bills = sections.boq_id
        for fname in ('amount_total', 'amount_cost', 'margin_amount'):
            env.add_to_compute(Boq._fields[fname], bills)
        env.flush_all()

    for model in (Line, Boq):
        records = model.with_context(active_test=False).search([])
        env.add_to_compute(model._fields['margin_percent'], records)
    env.flush_all()
