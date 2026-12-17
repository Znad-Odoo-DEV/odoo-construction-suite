# -*- coding: utf-8 -*-
from math import asin, cos, radians, sin, sqrt

from odoo import fields, models

from .construction_attendance import SYNC_CONTEXT

EARTH_RADIUS_M = 6371000.0

# The worst result of a day's check-ins and check-outs wins.
_SEVERITY = {'inside': 0, 'no_location': 1, 'outside': 2}


def haversine_m(lat1, lon1, lat2, lon2):
    """Distance in meters between two GPS points (great circle)."""
    d_lat = radians(lat2 - lat1)
    d_lon = radians(lon2 - lon1)
    a = sin(d_lat / 2) ** 2 + cos(radians(lat1)) * cos(radians(lat2)) * sin(d_lon / 2) ** 2
    return 2 * EARTH_RADIUS_M * asin(sqrt(a))


class ConstructionAttendanceLineSite(models.Model):
    _inherit = 'construction.attendance.line'

    site_check = fields.Selection(
        [('inside', "Inside Site"),
         ('outside', "Outside Site"),
         ('no_location', "No Location"),
         ('no_site', "Site Not Set")],
        string="Site Check", readonly=True, copy=False,
        help="Where the mobile check-in and check-out were, against the site "
             "zone of the project. Only a flag for the time keeper: nothing is refused.")
    site_distance = fields.Integer(
        string="Distance from Site (m)", readonly=True, copy=False,
        help="The largest distance from the site among the mobile check-ins "
             "and check-outs of the day.")

    def _construction_apply_site_check(self, attendances, project):
        """Flag this mobile line against the site zone of its project.

        `attendances` are the day's button check-ins. Both the check-in and the
        check-out position count; a position of 0, 0 means the phone sent no GPS.
        Written as superuser and silently, like the rest of the mobile line.
        """
        self.ensure_one()
        project = project.sudo()
        if not project:
            return
        if not (project.construction_site_latitude or project.construction_site_longitude):
            result, distance = 'no_site', 0
        else:
            result, distance = 'inside', 0
            points = []
            for att in attendances:
                points.append((att.in_latitude, att.in_longitude))
                if att.check_out:
                    points.append((att.out_latitude, att.out_longitude))
            for lat, lon in points:
                if not (lat or lon):
                    point_result = 'no_location'
                else:
                    meters = round(haversine_m(
                        project.construction_site_latitude, project.construction_site_longitude, lat, lon))
                    distance = max(distance, meters)
                    point_result = 'outside' if meters > project.construction_site_radius else 'inside'
                if _SEVERITY[point_result] > _SEVERITY[result]:
                    result = point_result
        vals = {}
        if self.site_check != result:
            vals['site_check'] = result
        if self.site_distance != distance:
            vals['site_distance'] = distance
        if vals:
            self.sudo().with_context(**SYNC_CONTEXT).write(vals)
