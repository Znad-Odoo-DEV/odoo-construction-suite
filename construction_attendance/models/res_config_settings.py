# -*- coding: utf-8 -*-
from odoo import models, fields
from urllib.parse import urlparse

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

    # Alerts. The switch is stored the other way round on purpose: a Boolean
    # setting that is off deletes its parameter, so "missing" has to mean the
    # default, and the default is alerts on.
    construction_att_alert_disabled = fields.Boolean(
        string="Turn Off Alerts",
        help="Stop telling the HR administrators and time keepers about silent "
             "machines and a failing BioCloud sync.",
        config_parameter='construction_attendance.alert_disabled',
    )
    construction_att_alert_hour = fields.Float(
        string="Silent Machine After",
        default=10.0,
        help="Local time after which a machine that has sent no punch that day "
             "is reported as silent.",
        config_parameter='construction_attendance.alert_hour',
    )
    construction_att_alert_skip_days_off = fields.Boolean(
        string="Skip Days Off",
        help="Do not report silent machines on Fridays, other days that are not "
             "working days of the machine's company, and public holidays. Off by "
             "default because sites sometimes work on those days; with it off, "
             "every idle site's machine is reported on such a day and reported "
             "back with its first punch after.",
        config_parameter='construction_attendance.alert_skip_days_off',
    )
    construction_att_alert_dormant_days = fields.Integer(
        string="Machine Out of Use After (days)",
        default=14,
        help="A machine with no punch for longer than this is taken as out of "
             "use (a finished site) and is not reported. Archive it when it is "
             "really gone.",
        config_parameter='construction_attendance.alert_dormant_days',
    )
    construction_att_absence_alert_days = fields.Integer(
        string="Absent Days in a Row Before Alert",
        default=3,
        help="Working days in a row an employee must be absent without approved "
             "leave before HR and the time keepers are told, the morning after. "
             "They are told again at seven days. Empty or 0 means 3.",
        config_parameter='construction_attendance.absence_alert_days',
    )
    construction_att_alert_failed_runs = fields.Integer(
        string="Failed Syncs Before Alert",
        default=6,
        help="How many syncs in a row must fail before the alert is sent. The "
             "sync runs every 10 minutes, so 6 is one hour.",
        config_parameter='construction_attendance.alert_failed_runs',
    )
    construction_att_alert_evening_hour = fields.Float(
        string="No Check-Outs Check After",
        default=18.5,
        help="Local time of the evening check: a machine on which people "
             "checked in this morning while fewer than half of them have "
             "punched since midday has probably lost its connection, and is "
             "reported once that day.",
        config_parameter='construction_attendance.alert_evening_hour',
    )
    construction_att_clock_valid_year = fields.Integer(
        string="Wrong Clock Before Year",
        help="A punch dated before this year, or more than a day ahead, was "
             "made by a machine whose clock is wrong (a power cut puts it back "
             "to 1970). Such punches are kept in Device Punches as Wrong Clock, "
             "never put on a day, and reported per machine. Empty or 0: the "
             "year before the current one.",
        config_parameter='construction_attendance.clock_valid_year',
    )
    construction_att_sweep_days = fields.Integer(
        string="Nightly Re-sync (days)",
        default=14,
        help="Each night the days before today are read again from BioCloud, "
             "this many, so the punches a machine uploads late (after a lost "
             "connection or a power cut) reach their day. 0 turns it off.",
        config_parameter='construction_attendance.sweep_days',
    )
    construction_att_late_grace_minutes = fields.Integer(
        string="Late Grace (minutes)",
        default=15,
        help="A check-in after the start of the working schedule, or a "
             "check-out before its end, counts as late or early only beyond "
             "these minutes, and then in full. A change applies to lines "
             "computed from then on: the sync rewrites the recent days, older "
             "ones keep their figures.",
        config_parameter='construction_attendance.late_grace_minutes',
    )
    # Mobile check-in. Stored the other way round like the alerts switch: a
    # Boolean that is off deletes its parameter, so "missing" must mean the
    # default, and the default is that a project is required.
    construction_att_mobile_project_optional = fields.Boolean(
        string="Project Optional at Check-in",
        help="Let an employee check in from the Odoo attendance button without "
             "choosing a project. Off: the project is required.",
        config_parameter='construction_attendance.mobile_project_optional',
    )
    construction_att_push_max_age_days = fields.Integer(
        string="Oldest Punch Accepted (days)",
        default=31,
        help="A punch a machine sends that is older than this many days is "
             "ignored, so a machine with a wrong date or a very old backlog "
             "cannot rewrite old attendance. Punches more than one hour in the "
             "future are always ignored.",
        config_parameter='construction_attendance.push_max_age_days',
    )
    construction_att_push_address = fields.Char(
        string="Server Address for the Machine", compute='_compute_construction_att_push_address')
    construction_att_sync_status = fields.Char(
        string="Sync Status", compute='_compute_construction_att_sync_status')

    def _compute_construction_att_push_address(self):
        base_url = self.env['ir.config_parameter'].sudo().get_param('web.base.url') or ''
        host = urlparse(base_url).hostname or ''
        if host:
            text = self.env._(
                "Server Mode: ADMS. Server Address: %(host)s. Port: 443. HTTPS: on.",
                host=host)
        else:
            text = self.env._("Set the web base URL of this database first.")
        for settings in self:
            settings.construction_att_push_address = text

    def _compute_construction_att_sync_status(self):
        params = self.env['ir.config_parameter'].sudo()
        failures = int(params.get_param('construction_attendance.sync_failures') or 0)
        if failures:
            status = self.env._(
                "Failing: %(runs)s run(s) in a row since %(since)s UTC. %(error)s",
                runs=failures,
                since=params.get_param('construction_attendance.sync_failing_since') or '-',
                error=params.get_param('construction_attendance.sync_last_error') or '')
        else:
            status = self.env._("Working")
        for settings in self:
            settings.construction_att_sync_status = status
