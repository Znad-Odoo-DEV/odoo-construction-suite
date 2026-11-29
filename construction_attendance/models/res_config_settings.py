# -*- coding: utf-8 -*-
from odoo import models, fields
from odoo.addons.base.models.res_partner import _tz_get


class ResConfigSettings(models.TransientModel):
    """Expose the BioCloud API configuration in Settings.

    Values are stored as ``ir.config_parameter`` entries so nothing sensitive
    (URL / token) stays hardcoded in Python.
    """
    _inherit = 'res.config.settings'

    construction_att_api_url = fields.Char(
        string="BioCloud API URL",
        config_parameter='construction_attendance.api_url',
    )
    construction_att_api_token = fields.Char(
        string="BioCloud API Token",
        config_parameter='construction_attendance.api_token',
    )
    construction_att_site_tz = fields.Selection(
        _tz_get,
        string="Site Timezone",
        help="Timezone of the site where the punch machines are installed: day "
             "boundaries, the lunch break and off days are worked out in it. "
             "Empty means the company's timezone.",
        config_parameter='construction_attendance.site_tz',
    )
    construction_att_api_timeout = fields.Integer(
        string="API Timeout (seconds)",
        default=30,
        config_parameter='construction_attendance.api_timeout',
    )
    construction_att_fetch_batch_days = fields.Integer(
        string="Fetch Batch Size (days)",
        default=31,
        help="Number of days requested per API call when syncing punches. "
             "Larger batches mean fewer requests but heavier responses.",
        config_parameter='construction_attendance.fetch_batch_days',
    )
    construction_att_fetch_days_back = fields.Integer(
        string="Scheduled Sync Window (days)",
        default=2,
        help="How many days back the hourly sync refreshes, today included. "
             "Older days are left alone: replay them from the Sync button on "
             "the day itself.",
        config_parameter='construction_attendance.fetch_days_back',
    )
