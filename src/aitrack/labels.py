"""Display names for the values a report shows when no real value exists. Resolved per language at call time."""
from .i18n import tr


def unclassified() -> str:
    return tr("unclassified")


def no_project() -> str:
    return tr("No project")


def no_milestone() -> str:
    return tr("no-milestone")


def no_epic() -> str:
    return tr("no-epic")


def no_card() -> str:
    return tr("no card")


def all_labels() -> dict:
    """Injected into the HTML report so its scripts can recognise these values."""
    return {"unc": unclassified(), "noProject": no_project(), "noMs": no_milestone(), "noEpic": no_epic(), "noCard": no_card()}
