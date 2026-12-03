"""Constants for the Renpho smart tape integration."""

DOMAIN = "renpho_smart_tape"
MANUFACTURER = "RENPHO"
MODEL = "RF-BMF01"
LOCAL_NAMES = ("es-tape", "es_tape")  # ours advertises "ES-Tape"; the 2023 forum tape "ES_TAPE"
CONF_BODY_PART = "body_part"  # default body part, or OFF
CONF_TOLERANCE = "tolerance_cm"
CONF_CIRCUMFERENCE_ONLY = "circumference_only"
OFF = "off"
DEFAULT_BODY_PART = "waist"
CONF_PERSON = "person"  # person entity the default measurements belong to (optional)
