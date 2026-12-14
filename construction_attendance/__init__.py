from odoo.addons.construction_payroll.models.utils import link_groups_to_category

from . import controllers
from . import models
from . import wizard

# The groups declared in security/construction_attendance_security.xml. Their
# heading on the user form is set from Python rather than in the XML, because
# 18.0 and 19.0 spell that link differently - see link_groups_to_category.
ATTENDANCE_GROUP_XMLIDS = (
    'construction_attendance.group_construction_time_keeper',
    'construction_attendance.group_construction_hr_admin',
)


def categorise_attendance_groups(env):
    """Put the attendance groups under the Construction Attendance heading."""
    link_groups_to_category(
        env,
        'construction_attendance.module_category_construction_attendance',
        ATTENDANCE_GROUP_XMLIDS,
        "Construction Attendance",
    )


def post_init_hook(env):
    """Put the attendance groups under their heading on the user form."""
    categorise_attendance_groups(env)
