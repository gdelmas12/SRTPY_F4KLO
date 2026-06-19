"""navbar.py

Contains Functions for Interacting with a Navbar

"""

import dash_bootstrap_components as dbc
from dash import html


def generate_navbar(dropdowns, title="Commands", pointing_status_id=None):
    """Generates the Navbar

    Parameters
    ----------
    dropdowns : dict
        Dictionary of Buttons for Each Dropdown Menu
    title : str
        Title of the Navbar
    pointing_status_id : str or None
        If set, embeds a span with this id in the brand area for
        live pointing status updates.

    Returns
    -------
    NavbarSimple
    """
    if pointing_status_id:
        brand = html.Span([
            title,
            html.Span(
                id=pointing_status_id,
                style={"margin-left": "18px", "font-size": "0.82em",
                       "font-weight": "normal", "letter-spacing": "0.02em"},
            ),
        ])
    else:
        brand = title

    navbar = dbc.NavbarSimple(
        [
            dbc.DropdownMenu(
                children=dropdowns[drop_down],
                in_navbar=True,
                label=drop_down,
                style={"display": "flex", "flexWrap": "wrap"},
                className="m-1",
            )
            for drop_down in dropdowns
        ],
        brand=brand,
        brand_style={"font-size": "large"},
        color="secondary",
        dark=True,
    )
    return navbar
