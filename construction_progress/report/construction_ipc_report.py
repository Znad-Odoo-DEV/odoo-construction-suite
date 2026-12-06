# -*- coding: utf-8 -*-
"""The Interim Payment Certificate of a measurement, as the employer signs it.

Printed from a submitted sheet, as the draft put to the consultant, or from an
approved one, as the certificate. A draft or a rejected sheet claims nothing
yet, so it has no certificate.
"""
from odoo import api, models
from odoo.exceptions import UserError


class ReportConstructionProgressIpc(models.AbstractModel):
    _name = 'report.construction_progress.report_ipc'
    _description = "Interim Payment Certificate"

    @api.model
    def _get_report_values(self, docids, data=None):
        sheets = self.env['construction.progress.period'].browse(docids)
        sheets.check_access('read')
        not_claimed = sheets.filtered(
            lambda sheet: sheet.state not in ('submitted', 'approved'))
        if not_claimed:
            raise UserError(self.env._(
                "Only a submitted or approved measurement has an Interim "
                "Payment Certificate: %s.",
                ", ".join(not_claimed.mapped('display_name'))))
        return {
            'doc_ids': sheets.ids,
            'doc_model': 'construction.progress.period',
            'docs': sheets,
            'figures': {sheet.id: sheet._construction_certificate_figures()
                        for sheet in sheets},
            'rows': {sheet.id: sheet._construction_certificate_rows()
                     for sheet in sheets},
        }
