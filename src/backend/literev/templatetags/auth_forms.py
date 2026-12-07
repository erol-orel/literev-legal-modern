"""Form rendering of the server-rendered account pages (allauth)."""

from __future__ import annotations

from django import template
from django.forms import BoundField
from django.utils.safestring import SafeString

register = template.Library()


@register.filter
def styled_widget(bound_field: BoundField, css_class: str) -> SafeString:
    """Render a field's widget with the account pages' Tailwind classes.

    Django still adds ``required``, ``aria-invalid`` and ``aria-describedby``
    (help text and errors). The pages show every label, so the placeholder,
    which allauth sets to the label text, is dropped.

    Parameters
    ----------
    bound_field
        The form field to render.
    css_class
        Classes of the input, written in the template so that Tailwind finds
        them.

    Returns
    -------
    SafeString
        The widget's HTML.
    """
    return bound_field.as_widget(
        attrs={"class": css_class, "placeholder": False}
    )
