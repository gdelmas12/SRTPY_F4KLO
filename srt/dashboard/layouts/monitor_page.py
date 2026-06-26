"""monitor_page.py

Function for Generating Monitor Page and Creating Callback

"""

import dash

try:
    from dash import dcc
except:
    import dash_core_components as dcc

import dash_bootstrap_components as dbc

try:
    from dash import html
except:
    import dash_html_components as html

from dash.exceptions import PreventUpdate

from dash.dependencies import Input, Output, State

from pathlib import Path
from time import time
import base64
import io
import numpy as np

from .navbar import generate_navbar
from .graphs import (
    generate_az_el_graph,
    generate_az_time_graph,
    generate_el_time_graph,
    generate_power_history_graph,
    generate_spectrum_graph,
    generate_zoom_graph,
    generate_npoint,
    emptygraph,
)

from astropy.table import Table
from srt import config_loader

try:
    from ..auth.access import guarded_send, can_command
    from ..auth.routes import STORE_KEY
    from flask_login import current_user
    from flask import current_app
    _HAS_AUTH = True
except ImportError:  # environnement sans auth : pilotage non restreint
    _HAS_AUTH = False

    def guarded_send(control_lock, command_thread, cmd):
        command_thread.add_to_queue(cmd)
        return True

    def can_command(control_lock):
        return True


root_folder = Path(__file__).parent.parent.parent.parent


def get_all_objects(config_dir=None, config_file="sky_coords.csv"):
    if config_dir is not None:
        csv_path = Path(config_dir, config_file)
    else:
        csv_path = Path(root_folder, "config", config_file)
    table = Table.read(str(csv_path), format="ascii.csv")
    all_objects = ["Sun", "Moon"]
    for index, row in enumerate(table):
        name = row["name"]
        all_objects.append(name)
    return all_objects


def generate_first_row():
    """Generates First Row (Power and Spectrum) Display

    Returns
    -------
    Div Containing First Row Objects
    """
    return html.Div(
        [
            html.Div(
                [
                    html.Div(
                        [dcc.Graph(id="power-graph")],
                        className="pretty_container six columns",
                    ),
                    html.Div(
                        [
                            dcc.Graph(id="cal-spectrum-histogram"),
                            dcc.Graph(id="raw-spectrum-histogram"),
                        ],
                        className="pretty_container six columns",
                    ),
                ],
                className="flex-display",
                style={
                    "justify-content": "center",
                    "margin": "5px",
                },
            ),
        ]
    )


def generate_srt_azel():
    """Generates AzEl  Display

    Returns
    -------
    Div: html.Div 
        containing n point graph az el pointing
    """
    return html.Div(
        html.Div(
            [
                html.Div(
                    [dcc.Graph(id="az-el-graph")],
                    className="pretty_container twelve columns",
                ),

            ],
            className="flex-display",
            style={"margin": dict(l=10, r=5, t=5, b=5)},
        ),
    )

def generate_npointlayout():
    """Generates N Point Display

    Returns
    -------
    Div: html.Div 
        containing n point graph if srt
    """
    return html.Div(
        [
            html.Div(
                [
                    dcc.Store(id="npoint_info", storage_type="session"),
                    html.Div(
                        [dcc.Graph(id="npoint-graph")],
                        className="pretty_container six columns",
                    ),
                    # html.Div(
                    #     [dcc.Graph(id="beamsswitch-graph")],
                    #     className="pretty_container six columns",
                    # ),
                ],
                className="flex-display",
                style={
                    "justify-content": "left",
                    "margin": "5px",
                },
            ),
        ]
    )

def generate_srt_second_row():
    """Generates N Point Display and zoomed in map

    Returns
    -------
    Div: html.Div 
        containing n point graph if srt
    """
    return html.Div(
        [
            html.Div(
                [
                    dcc.Store(id="npoint_info", storage_type="session"),
                    html.Div(
                        [dcc.Graph(id="npoint-graph")],
                        className="pretty_container six columns",
                    ),
                    html.Div(
                        [dcc.Graph(id="zoom-graph")],
                        className="pretty_container six columns",
                    ),
                ],
                className="flex-display",
                style={
                    "justify-content": "left",
                    "margin": "5px",
                },
            ),
        ]
    )


def generate_second_row():
    """Generates Second Row (AzEl and AzEl Zoom) Display

    Returns
    -------
    Div Containing Second Row Objects
    """
    return html.Div(
        html.Div(
            [
                html.Div(
                    [dcc.Graph(id="az-el-graph")],
                    className="pretty_container six columns",
                ),

                html.Div(
                    [dcc.Graph(id="zoom-graph")],
                    className="pretty_container six columns",
                ),
            ],
            className="flex-display",
            style={"margin": dict(l=10, r=5, t=5, b=5)},
        ),
    )


def generate_third_row():
    """Generates Third Row (AzEl Time) Display

    Returns
    -------
    Div Containing Second Row Objects
    """
    return html.Div([
        html.Div(
                    [
                        html.Label("Select Time Range in Minutes", style={
                            "color": "darkgray", "margin-top": "10px", "margin-left": "20px"}),
                        dcc.Slider(5, 60, 5, id="timeinput"),
                        dbc.Button("Azimuth", id="graphaz",
                                   className="ml-auto",
                                   color="secondary",
                                   style={"margin-top": "10px",
                                          "margin-left": "20px"}
                                   ),
                        dbc.Button("Elevation", id="graphel",
                                   className="ml-auto",
                                   color="secondary",
                                   style={"margin-top": "10px",
                                          "margin-left": "10px"}
                                   ),

                        dcc.Graph(id="az-el-elevation")],
                    className="pretty_container twelve columns",
                    ),
    ],
        className="flex-display",
        style={"margin": dict(l=10, r=5, t=5, b=5)},
    )


# def generate_point_popup():

#     return html.Div(
#         [dbc.Modal(
#             [
#                 dbc.ModalHeader("Point at Object"),
#                 dbc.ModalBody(
#                     [
#                         html.H5("Confirm Pointing to This Object?"),
#                         dcc.RadioItems(
#                             options=[
#                                 {"label": "Direct Point", "value": ""},
#                                 {"label": "N-Point Scan", "value": " n"},
#                                 {"label": "Beam-switch", "value": " b"},
#                             ],
#                             id="point-options",
#                             value="",
#                         ),
#                     ]
#                 ),
#                 dbc.ModalFooter(
#                     [
#                         dbc.Button(
#                             "Yes",
#                             id="az-el-graph-btn-yes",
#                             className="ml-auto",
#                             # block=True,
#                             color="primary",
#                         ),
#                         dbc.Button(
#                             "No",
#                             id="az-el-graph-btn-no",
#                             className="ml-auto",
#                             # block=True,
#                             color="secondary",
#                         ),
#                     ]
#                 ),
#             ],
#             id="az-el-graph-modal",

#         ),]
#     )


def generate_popups(software, config_dir=None):
    """Generates all 'Pop-up' Modal Components

    Returns
    -------
    Div Containing all Modal Components
    """
    all_objects = get_all_objects(config_dir=config_dir)

    if software == "Very Small Radio Telescope":
        vsrt_open = True
        srt_open = False
    else:
        vsrt_open = False
        srt_open = True

    return html.Div(
        [dbc.Modal(
            [
                dbc.ModalHeader("Point at Object"),
                dbc.ModalBody(
                    [
                        html.H5("Confirm Pointing to This Object?"),
                        dcc.RadioItems(
                            options=[
                                {"label": "Direct Point", "value": ""},
                                {"label": "N-Point Scan", "value": " n"},
                                {"label": "Beam-switch", "value": " b"},
                            ],
                            id="point-options",
                            value="",
                        ),
                    ]
                ),
                dbc.ModalFooter(
                    [
                        dbc.Button(
                            "Yes",
                            id="az-el-graph-btn-yes",
                            className="ml-auto",
                            # block=True,
                            color="primary",
                        ),
                        dbc.Button(
                            "No",
                            id="az-el-graph-btn-no",
                            className="ml-auto",
                            # block=True,
                            color="secondary",
                        ),
                    ]
                ),
            ],
            id="az-el-graph-modal",
            # is_open=srt_open,
        ),

            dbc.Modal(
            [
                dbc.ModalHeader("Point at Object"),
                dbc.ModalBody(
                    [
                        html.H5("Confirm Pointing to This Object?"),
                    ]
                ),
                dbc.ModalFooter(
                    [
                        dbc.Button(
                            "Yes",
                            id="az-el-vsrt-btn-yes",
                            className="ml-auto",
                            # block=True,
                            color="primary",
                        ),
                        dbc.Button(
                            "No",
                            id="az-el-vsrt-btn-no",
                            className="ml-auto",
                            # block=True,
                            color="secondary",
                        ),
                    ]
                ),
            ],
            id="az-el-vsrt-modal",
            # is_open=vsrt_open,
        ),

            dbc.Modal(
                [
                    dbc.ModalHeader("Select Object to Observe"),
                    dbc.ModalBody(
                        [
                            dcc.Dropdown(
                                all_objects, placeholder='Select an Object', id='obj-dropdown')
                        ]
                    ),
                    dbc.ModalFooter(
                        [
                            dbc.Button(
                                "Yes",
                                id="obs-obj-btn-yes",
                                className="ml-auto",
                                # block=True,
                                color="primary",
                            ),
                            dbc.Button(
                                "No",
                                id="obs-obj-btn-no",
                                className="ml-auto",
                                # block=True,
                                color="secondary",
                            ),
                        ]

                    ),
                ],
                id="obs-obj-modal",

        ),

            dbc.Modal(
                [
                    dbc.ModalHeader("Enter Aim Coordinates"),
                    dbc.ModalBody(
                        [
                            dcc.Input(
                                id="obj-az",
                                type="number",
                                debounce=True,
                                placeholder="Azimuth",
                            ),
                            dcc.Input(
                                id="obj-el",
                                type="number",
                                debounce=True,
                                placeholder="Elevation",
                            ),
                        ]
                    ),
                    dbc.ModalFooter(
                        [
                            dbc.Button(
                                "Yes",
                                id="obs-coords-btn-yes",
                                className="ml-auto",
                                # block=True,
                                color="primary",
                            ),
                            dbc.Button(
                                "No",
                                id="obs-coords-btn-no",
                                className="ml-auto",
                                # block=True,
                                color="secondary",
                            ),
                        ]
                    ),
                ],
                id="obs-coords-modal",
        ),



            dbc.Modal(
                [
                    dbc.ModalHeader("Enter Location Coordinates"),
                    dbc.ModalBody(
                        [
                            dcc.Input(
                                id="coords-lat",
                                type="number",
                                debounce=True,
                                placeholder="Latitude",
                            ),
                            dcc.Input(
                                id="coords-long",
                                type="number",
                                debounce=True,
                                placeholder="Longitude",
                            ),
                        ]
                    ),
                    dbc.ModalFooter(
                        [
                            dbc.Button(
                                "Yes",
                                id="coords-btn-yes",
                                className="ml-auto",
                                # block=True,
                                color="primary",
                            ),
                            dbc.Button(
                                "No",
                                id="coords-btn-no",
                                className="ml-auto",
                                # block=True,
                                color="secondary",
                            ),
                        ]
                    ),
                ],
                id="coords-modal",
        ),


            dbc.Modal(
                [
                    dbc.ModalHeader("Enter Azimuth and Elevation"),
                    dbc.ModalBody(
                        [
                            dcc.Input(
                                id="azimuth",
                                type="number",
                                debounce=True,
                                placeholder="Azimuth",
                            ),
                            dcc.Input(
                                id="elevation",
                                type="number",
                                debounce=True,
                                placeholder="Elevation",
                            ),
                        ]
                    ),
                    dbc.ModalFooter(
                        [
                            dbc.Button(
                                "Yes",
                                id="point-btn-yes",
                                className="ml-auto",
                                # block=True,
                                color="primary",
                            ),
                            dbc.Button(
                                "No",
                                id="point-btn-no",
                                className="ml-auto",
                                # block=True,
                                color="secondary",
                            ),
                        ]
                    ),
                ],
                id="point-modal",
        ),
            dbc.Modal(
                [
                    dbc.ModalHeader("Enter the New Center Frequency"),
                    dbc.ModalBody(
                        [
                            dcc.Input(
                                id="frequency",
                                type="number",
                                debounce=True,
                                placeholder="Center Frequency (MHz)",
                                style={"width": "100%"},
                            ),
                        ]
                    ),
                    dbc.ModalFooter(
                        [
                            dbc.Button(
                                "Yes",
                                id="freq-btn-yes",
                                className="ml-auto",
                                # block=True,
                                color="primary",
                            ),
                            dbc.Button(
                                "No",
                                id="freq-btn-no",
                                className="ml-auto",
                                # block=True,
                                color="secondary",
                            ),
                        ]
                    ),
                ],
                id="freq-modal",
        ),
            dbc.Modal(
                [
                    dbc.ModalHeader("Enter the New Sample Frequency"),
                    dbc.ModalBody(
                        [
                            dcc.Input(
                                id="samples",
                                type="number",
                                debounce=True,
                                placeholder="Sample Frequency (MHz)",
                                style={"width": "100%"},
                            ),
                        ]
                    ),
                    dbc.ModalFooter(
                        [
                            dbc.Button(
                                "Yes",
                                id="samp-btn-yes",
                                className="ml-auto",
                                # block=True,
                                color="primary",
                            ),
                            dbc.Button(
                                "No",
                                id="samp-btn-no",
                                className="ml-auto",
                                # block=True,
                                color="secondary",
                            ),
                        ]
                    ),
                ],
                id="samp-modal",
        ),
            dbc.Modal(
                [
                    dbc.ModalHeader("Enter the Motor Offsets"),
                    dbc.ModalBody(
                        [
                            dcc.Input(
                                id="offset-azimuth",
                                type="number",
                                debounce=True,
                                placeholder="Azimuth Offset (deg)",
                            ),
                            dcc.Input(
                                id="offset-elevation",
                                type="number",
                                debounce=True,
                                placeholder="Elevation Offset (deg)",
                            ),
                        ]
                    ),
                    dbc.ModalFooter(
                        [
                            dbc.Button(
                                "Yes",
                                id="offset-btn-yes",
                                className="ml-auto",
                                # block=True,
                                color="primary",
                            ),
                            dbc.Button(
                                "No",
                                id="offset-btn-no",
                                className="ml-auto",
                                # block=True,
                                color="secondary",
                            ),
                        ]
                    ),
                ],
                id="offset-modal",
        ),
            dbc.Modal(
                [
                    dbc.ModalHeader("Start Recording"),
                    dbc.ModalBody(
                        [
                            html.H5("Select a File Type"),
                            dcc.RadioItems(
                                options=[
                                    {"label": "Digital RF (Raw Data)",
                                     "value": ""},
                                    {
                                        "label": ".rad Format (Spectrum)",
                                        "value": "*.rad",
                                    },
                                    {
                                        "label": ".fits Format (Spectrum)",
                                        "value": "*.fits",
                                    },
                                ],
                                id="record-options",
                                value="",
                            ),
                        ]
                    ),
                    dbc.ModalFooter(
                        [
                            dbc.Button(
                                "Yes",
                                id="record-btn-yes",
                                className="ml-auto",
                                # block=True,
                                color="primary",
                            ),
                            dbc.Button(
                                "No",
                                id="record-btn-no",
                                className="ml-auto",
                                # block=True,
                                color="secondary",
                            ),
                        ]
                    ),
                ],
                id="record-modal",
        ),
            dbc.Modal(
                [
                    dbc.ModalHeader("Command File"),
                    dbc.ModalBody(
                        [
                            html.H4("Upload Command File"),
                            dcc.Upload(
                                id="upload-data",
                                children=html.Div(
                                    ["Drag and Drop or ",
                                        html.A("Select Files")]
                                ),
                                style={
                                    "width": "95%",
                                    "hSystemeight": "60px",
                                    "lineHeight": "60px",
                                    "borderWidth": "1px",
                                    "borderStyle": "dashed",
                                    "borderRadius": "5px",
                                    "textAlign": "center",
                                    "margin": "10px",
                                },
                                # Allow multiple files to be uploaded
                                multiple=False,
                            ),
                            html.Div(
                                id="output-data-upload", style={"text-align": "center"}
                            ),
                        ]
                    ),
                ],
                id="cmd-file-modal",
        ),
            dbc.Modal(
                [
                    dbc.ModalHeader("Start Daemon"),
                    dbc.ModalBody(
                        [
                            html.H6(
                                "Are you sure you want to try to start the background SRT Process?"
                            ),
                            html.H6(
                                "If the process is already running, this may fail"),
                            html.H5(
                                "Process is Already Running",
                                id="start-warning",
                                style={"text-align": "center"},
                            ),
                            dcc.Dropdown(
                                options=[],
                                placeholder="Select a Config File",
                                id="start-config-file",
                            ),
                        ]
                    ),
                    dbc.ModalFooter(
                        [
                            dbc.Button(
                                "Yes",
                                id="start-btn-yes",
                                className="ml-auto",
                                # block=True,
                                color="primary",
                            ),
                            dbc.Button(
                                "No",
                                id="start-btn-no",
                                className="ml-auto",
                                # block=True,
                                color="secondary",
                            ),
                        ]
                    ),
                ],
                id="start-modal",
        ),
        ]
    )


def generate_control_bar():
    """Barre de prise de contrôle exclusif de l'antenne (phase 3).

    Affiche l'état du verrou (id ``control-status``) et propose les boutons
    « Prendre le contrôle » / « Libérer ». ``control-signal`` est une sortie
    masquée pour les callbacks de boutons.
    """
    return html.Div(
        [
            dbc.Alert(
                dbc.Row(
                    [
                        dbc.Col(html.Div(id="control-status"),
                                align="center"),
                        dbc.Col(
                            html.Div(
                                [
                                    dbc.Button("Prendre le contrôle",
                                               id="btn-take-control",
                                               color="primary", size="sm",
                                               className="mr-2"),
                                    dbc.Button("Libérer",
                                               id="btn-release-control",
                                               color="secondary", size="sm",
                                               outline=True),
                                ]
                            ),
                            width="auto", align="center",
                        ),
                    ],
                    align="center", justify="between", className="m-0",
                ),
                id="control-bar", color="light",
                style={"marginBottom": "6px", "padding": "6px 12px"},
            ),
            html.Div(id="control-signal", style={"display": "none"}),
        ]
    )


def generate_layout(software, config_dir=None, control_enabled=False):
    """Generates the Basic Layout for the Monitor Page

    Parameters
    ----------
    software : str
        Nom du logiciel (SRT / VSRT).
    config_dir : str, optional
        Répertoire de configuration.
    control_enabled : bool, optional
        Insère la barre de prise de contrôle exclusif si l'authentification
        est active (phase 3).

    Returns
    -------
    layout: html.div
        Monitor Page Layout
    """
    drop_down_buttons_vsrt = {
        "Coordinates": [
            dbc.DropdownMenuItem("Set Location", id="btn-set-coords"),
        ],
        "Observe": [
            dbc.DropdownMenuItem("Select Object", id="btn-obs-obj"),
            dbc.DropdownMenuItem("Enter Coordinates", id="btn-obs-coords"),
        ],
        "Radio": [
            dbc.DropdownMenuItem("Set Frequency", id="btn-set-freq"),
            dbc.DropdownMenuItem("Set Bandwidth", id="btn-set-samp"),
        ],
        "Routine": [
            dbc.DropdownMenuItem("Start Recording", id="btn-start-record"),
            dbc.DropdownMenuItem("Stop Recording", id="btn-stop-record"),
            dbc.DropdownMenuItem("Calibrate", id="btn-calibrate"),
            dbc.DropdownMenuItem("Upload CMD File", id="btn-cmd-file"),
        ],
        "Power": [
            dbc.DropdownMenuItem("Start Daemon", id="btn-start"),
            dbc.DropdownMenuItem("Shutdown", id="btn-quit"),
        ],
    }
    drop_down_buttons_srt = {
        # "Observe": [
        #     dbc.DropdownMenuItem("Select Object", id="btn-obs-obj"),
        #     dbc.DropdownMenuItem("Enter Coordinates", id="btn-obs-coords"),
        # ],
        "Antenna": [
            dbc.DropdownMenuItem("Stow", id="btn-stow"),
            dbc.DropdownMenuItem("Set AzEl", id="btn-point-azel"),
            dbc.DropdownMenuItem("Set Offsets", id="btn-set-offset"),
        ],
        "Radio": [
            dbc.DropdownMenuItem("Set Frequency", id="btn-set-freq"),
            dbc.DropdownMenuItem("Set Bandwidth", id="btn-set-samp"),
        ],
        "Routine": [
            dbc.DropdownMenuItem("Start Recording", id="btn-start-record"),
            dbc.DropdownMenuItem("Stop Recording", id="btn-stop-record"),
            dbc.DropdownMenuItem("Calibrate", id="btn-calibrate"),
            dbc.DropdownMenuItem("Upload CMD File", id="btn-cmd-file"),
        ],
        "Power": [
            dbc.DropdownMenuItem("Start Daemon", id="btn-start"),
            dbc.DropdownMenuItem("Shutdown", id="btn-quit"),
        ],
    }
    control_bar = generate_control_bar() if control_enabled else None
    if software == "Very Small Radio Telescope":
        layout = html.Div(
            [
                generate_navbar(drop_down_buttons_vsrt),
                control_bar,
                dbc.Alert("Recording", color="danger",
                          id="recording-alert", is_open=False),
                generate_first_row(),
                generate_second_row(),
                generate_third_row(),
                generate_popups(software, config_dir=config_dir),
                html.Div(id="signal", style={"display": "none"}),
            ]
        )
    else:
        layout = html.Div(
            [
                generate_navbar(drop_down_buttons_srt,
                                pointing_status_id="nav-pointing-status"),
                control_bar,
                dbc.Alert("Recording", color="danger",
                          id="recording-alert", is_open=False),
                generate_first_row(),
                generate_srt_azel(),
                generate_srt_second_row(),
                generate_third_row(),
                generate_popups(software, config_dir=config_dir),
                html.Div(id="signal", style={"display": "none"}),
            ]
        )
    return layout


def _indi_on_target(status):
    """Indique si l'antenne est arrivée à la cible désignée.

    Pour un moteur INDI, « sur cible » est déterminé par la **proximité de
    position** : le faisceau pointe à moins d'un ``beam_width`` de la consigne.
    L'état INDI de la propriété de coordonnées (``coord_state``) n'est PAS
    utilisé comme critère d'arrivée car les drivers de monture repassent la
    propriété en ``Busy`` à chaque ré-émission de coordonnées — y compris
    pendant le suivi d'un objet, alors que l'antenne est physiquement sur la
    cible. On ne s'en sert que pour signaler une erreur (``Alert``) et comme
    repli quand la position est indisponible.

    Pour un moteur non-INDI, on retombe sur l'indicateur ``is_pointing``.
    """
    indi = status.get("indi_status")
    coord_state = indi.get("coord_state", "Unknown") if indi else None
    if coord_state is None:  # moteur non-INDI
        return not status.get("is_pointing", False)
    if coord_state == "Alert":
        return False
    actual = status.get("motor_azel")
    target = status.get("motor_cmd_azel")
    if actual is None or target is None:
        # Position inconnue : repli sur l'état INDI.
        return coord_state in ("Ok", "Idle")
    tol = status.get("beam_width", 1.0)
    return (abs(actual[0] - target[0]) <= tol and
            abs(actual[1] - target[1]) <= tol)


def register_callbacks(
    app, config, status_thread, command_thread, raw_spectrum_thread, cal_spectrum_thread, software,
    control_lock=None
):
    """Registers the Callbacks for the Monitor Page

    Parameters
    ----------
    app : Dash Object
        Dash Object to Set Up Callbacks to
    config : dict
        Contains All Settings for Dashboard / Daemon
    status_thread : Thread
        Thread for Getting Status from Daemon
    command_thread : Thread
        Thread for Sending Commands to Daemon
    raw_spectrum_thread : Thread
        Thread for Getting Raw Spectrum Data from Daemon
    cal_spectrum_thread : Thread
        Thread for Getting Calibrated Spectrum Data from Daemon

    Returns
    -------
    None
    """
    # config_path = Path(config["CONFIG_DIR"], config_file)
    # config_dict = config_loader.load_yaml(config_path)

    if software == "Very Small Radio Telescope":
        vsrt = True
    else:
        vsrt = False

    if not vsrt:
        @app.callback(
            [Output("nav-pointing-status", "children"),
             Output("nav-pointing-status", "style")],
            [Input("fast-interval", "n_intervals")],
        )
        def update_nav_pointing_status(n):
            base_style = {"margin-left": "18px", "font-size": "0.82em",
                          "font-weight": "normal"}
            status = status_thread.get_status()
            if status is None:
                return "", base_style
            actual = status.get("motor_azel")
            target = status.get("motor_cmd_azel")
            if actual is None or target is None:
                return "", base_style
            az_act, el_act = actual
            az_tgt, el_tgt = target

            tracking_object = status.get("tracking_object")
            on_target = _indi_on_target(status)

            if not on_target:
                # En mouvement vers la cible (slewing)
                txt = (f"⟳ Az {az_act:.1f}°→{az_tgt:.1f}°  "
                       f"El {el_act:.1f}°→{el_tgt:.1f}°")
                return txt, {**base_style, "color": "#ffa040"}
            elif tracking_object:
                # Arrivé et en suivi d'un objet
                txt = f"⟳ {tracking_object}  Az {az_tgt:.1f}°  El {el_tgt:.1f}°"
                return txt, {**base_style, "color": "#87ceeb"}
            else:
                txt = f"✓ Sur cible  Az {az_tgt:.1f}°  El {el_tgt:.1f}°"
                return txt, {**base_style, "color": "#90ee90"}

    @app.callback(
        Output("cal-spectrum-histogram", "figure"),
        [Input("interval-component", "n_intervals")],
    )
    def update_cal_spectrum_histogram(n):
        spectrum = cal_spectrum_thread.get_spectrum()
        status = status_thread.get_status()
        if status is None or spectrum is None:
            return ""
        bandwidth = float(status["bandwidth"])
        cf = float(status["center_frequency"])
        return generate_spectrum_graph(bandwidth, cf, spectrum, is_spec_cal=True)

    @app.callback(
        Output("raw-spectrum-histogram", "figure"),
        [Input("interval-component", "n_intervals")],
    )
    def update_raw_spectrum_histogram(n):

        spectrum = raw_spectrum_thread.get_spectrum()
        status = status_thread.get_status()
        if status is None or spectrum is None:
            return ""
        bandwidth = float(status["bandwidth"])
        cf = float(status["center_frequency"])
        return generate_spectrum_graph(bandwidth, cf, spectrum, is_spec_cal=False)

    @app.callback(
        Output("power-graph",
               "figure"), [Input("interval-component", "n_intervals")]
    )
    def update_power_graph(n):
        status = status_thread.get_status()
        if status is None:
            return ""
        tsys = float(status["temp_sys"])
        tcal = float(status["temp_cal"])
        cal_pwr = float(status["cal_power"])
        spectrum_history = raw_spectrum_thread.get_history()
        if spectrum_history is None:
            return ""
        return generate_power_history_graph(tsys, tcal, cal_pwr, spectrum_history)

    @app.callback(
        Output("npoint_info", "data"),
        [Input("interval-component", "n_intervals"),
         State("npoint_info", "data")],
    )
    def npointstore(n, npdata):
        """Update the npoint track info

        Parameters
        ----------
        n : int
            number of Update intervals
        npdata : dict
            will hold N- point data.

        Returns
        -------
        npdata : dict
            Updated data for the N point scan plot.
        """
        if npdata is None:
            return {"scan_center": (0, 0)}
        status = status_thread.get_status()

        if status is None:
            return {"scan_center": (0, 0)}

        data = status["n_point_data"]
        if data:
            scan_center, maxdiff, rotor_loc, pwr_list, npsides = data
            c_azn, c_eln = scan_center
            c_az, c_el = npdata["scan_center"]
            if c_azn == c_az and c_eln == c_el:
                raise PreventUpdate
            else:
                npdata["scan_center"] = scan_center
                npdata["maxdiff"] = maxdiff
                npdata["rotor_loc"] = rotor_loc
                npdata["pwr"] = pwr_list
                npdata["sides"] = npsides
                return npdata
        else:
            raise PreventUpdate

    @app.callback(
        Output("npoint-graph", "figure"),
        [Input("npoint_info", "modified_timestamp")],
        [State("npoint_info", "data")],
    )
    def update_n_point(ts, npdata):
        """Update the npoint track info

        Parameters
        ----------
        ts : int
            modified time stamp
        npdata : dict
            will hold N- point data.

        Returns
        -------
        ofig : plotly.fig
            Plotly figure
        """

        if ts is None:
            raise PreventUpdate
        if npdata is None:
            return emptygraph("x", "y", "N-Point Scan")

        if npdata.get("scan_center", [1, 1])[0] == 0:
            return emptygraph("x", "y", "N-Point Scan")

        az_a = []
        el_a = []
        for irot in npdata["rotor_loc"]:
            az_a.append(irot[0])
            el_a.append(irot[1])
        mdiff = npdata["maxdiff"]
        sc = npdata["scan_center"]
        plist = npdata["pwr"]
        sd = npdata["sides"]
        ofig = generate_npoint(az_a, el_a, mdiff[0], mdiff[1], plist, sc, sd)
        return ofig

    @app.callback(
        Output("start-warning", "children"),
        [Input("interval-component", "n_intervals")],
    )
    def update_start_daemon_warning(n):
        status = status_thread.get_status()
        if status is None:
            return "SRT Daemon Not Detected"
        latest_time = status["time"]
        if time() - latest_time < 10:
            return "SRT Daemon Already On!"
        else:
            return "SRT Daemon Disconnected"

    @app.callback(
        Output("start-config-file", "options"),
        [Input("interval-component", "n_intervals")],
    )
    def update_start_daemon_options(n):
        files = [
            {"label": file.name, "value": file.name}
            for file in Path(config["CONFIG_DIR"]).glob("*")
            if file.is_file() and file.name.endswith(".yaml")
        ]
        return files

    @app.callback(
        Output("output-data-upload", "children"),
        [Input("upload-data", "contents")],
        [State("upload-data", "filename"),
         State("upload-data", "last_modified")],
    )
    def update_output(contents, name, date):
        if contents is not None:
            content_type, content_string = contents.split(",")
            decoded = base64.b64decode(content_string)
            try:
                if "txt" in name or "cmd" in name:
                    # Assume that the user uploaded a txt file
                    loaded_file = io.StringIO(decoded.decode("utf-8"))
                    lines = [line.rstrip() for line in loaded_file]
                    if not can_command(control_lock):
                        return html.Div(
                            ["Action refusée : prenez le contrôle de "
                             "l'antenne (rôle operator requis)."],
                            style={"color": "#c0392b"},
                        )
                    for line in lines:
                        guarded_send(control_lock, command_thread, line)
                    return html.Div(["Command File Uploaded Successfully"])
            except Exception as e:
                print(e)
            return html.Div(["There was an error processing this file."])
        else:
            return html.Div(["Awaiting Command File"])

    @app.callback(
        Output("az-el-graph",
               "figure"), [Input("fast-interval", "n_intervals")]
    )
    def update_az_el_graph(n):
        status = status_thread.get_status()
        if status is not None:
            actual = status["motor_azel"]
            target = status.get("motor_cmd_azel")
            on_target = _indi_on_target(status)
            return generate_az_el_graph(
                status["az_limits"],
                status["el_limits"],
                status["object_locs"],
                actual,
                status["stow_loc"],
                status["cal_loc"],
                status["horizon_points"],
                status["beam_width"],
                cmd_location=target,
                on_target=on_target,
            )
        return ""

    @app.callback(
        Output("zoom-graph",
               "figure"), [Input("fast-interval", "n_intervals")]
    )
    def update_zoom_graph(n):
        status = status_thread.get_status()
        if status is not None:
            return generate_zoom_graph(
                status["az_limits"],
                status["el_limits"],
                status["object_locs"],
                status["motor_azel"],
                status["stow_loc"],
                status["cal_loc"],
                status["horizon_points"],
                status["beam_width"],
            )
        return ""

    @app.callback(
        Output("az-el-elevation",
               "figure"),
        [
            Input("interval-component", "n_intervals"),
            Input("graphaz", "n_clicks_timestamp"),
            Input("graphel", "n_clicks_timestamp"),
            Input("timeinput", "value")]
    )
    def update_az_el_time_graph(n, clicksaz, clicksel, range):
        status = status_thread.get_status()
        if not clicksel:
            axisstatus = 0
        elif not clicksaz:
            axisstatus = 1
        elif clicksaz > clicksel:
            axisstatus = 0
        elif clicksaz < clicksel:
            axisstatus = 1

        if status is not None:
            # if (not clicksaz and not clicksel) or clicksaz > clicksel:
            # if clicksaz > clicksel:
            if axisstatus == 0:
                return generate_az_time_graph(
                    status["az_limits"],
                    status["el_limits"],
                    status["object_locs"],
                    status["object_time_locs"],
                    status["motor_azel"],
                    status["stow_loc"],
                    status["cal_loc"],
                    status["horizon_points"],
                    status["beam_width"],
                    range
                )
            # if clicksaz < clicksel:
            if axisstatus == 1:
                return generate_el_time_graph(
                    status["az_limits"],
                    status["el_limits"],
                    status["object_locs"],
                    status["object_time_locs"],
                    status["motor_azel"],
                    status["stow_loc"],
                    status["cal_loc"],
                    status["horizon_points"],
                    status["beam_width"],
                    range
                )
        return ""

    @ app.callback(
        Output("az-el-graph-modal", "is_open"),
        [
            Input("az-el-graph", "clickData"),
            Input("az-el-graph-btn-yes", "n_clicks"),
            Input("az-el-graph-btn-no", "n_clicks"),
        ],
        [State("az-el-graph-modal", "is_open"),
         State("point-options", "value")],
    )
    def az_el_click_func(clickData, n_clicks_yes, n_clicks_no, is_open, mode):
        ctx = dash.callback_context
        if not ctx.triggered:
            return is_open
        else:
            button_id = ctx.triggered[0]["prop_id"].split(".")[0]
            if button_id == "az-el-graph-btn-yes":
                if not vsrt:
                    guarded_send(control_lock, command_thread,
                                 f"{clickData['points'][0]['text']}{mode}")
                elif vsrt:
                    guarded_send(control_lock, command_thread,
                                 f"object {clickData['points'][0]['text']}")
            if (
                n_clicks_yes
                or n_clicks_no
                or (
                    clickData
                    and not clickData["points"][0]["text"] == "Antenna Location"
                )
            ):
                return not is_open
            return is_open

    # @ app.callback(
    #     Output("az-el-vsrt-modal", "is_open"),
    #     [
    #         Input("az-el-graph", "clickData"),
    #         Input("az-el-vsrt-btn-yes", "n_clicks"),
    #         Input("az-el-vsrt-btn-no", "n_clicks"),
    #     ],
    #     [State("az-el-vsrt-modal", "is_open"),
    #      State("point-options", "value"),],
    # )
    # def az_el_click_vsrt_func(clickData, n_clicks_yes, n_clicks_no, is_open, mode):

    #     ctx = dash.callback_context
    #     if not ctx.triggered:
    #         return is_open
    #     else:
    #         button_id = ctx.triggered[0]["prop_id"].split(".")[0]
    #         if button_id == "az-el-graph-btn-yes":
    #             command_thread.add_to_queue(f"object {object}")
    #         if (
    #             n_clicks_yes
    #             or n_clicks_no
    #             or (
    #                 clickData
    #                 and not clickData["points"][0]["text"] == "Antenna Location"
    #             )
    #         ):
    #             return not is_open
    #         return is_open

    @ app.callback(
        Output("obs-obj-modal", "is_open"),
        [
            Input("btn-obs-obj", "n_clicks"),
            Input("obs-obj-btn-yes", "n_clicks"),
            Input("obs-obj-btn-no", "n_clicks"),
        ],
        [State("obs-obj-modal", "is_open"),
         State("obj-dropdown", "value")
         ],
    )
    def set_obs_obj_func(n_clicks_btn, n_clicks_yes, n_clicks_no, is_open, object):
        ctx = dash.callback_context
        if not ctx.triggered:
            return is_open
        else:
            button_id = ctx.triggered[0]["prop_id"].split(".")[0]
            if button_id == "obs-obj-btn-yes":
                guarded_send(control_lock, command_thread, f"object {object}")
            if n_clicks_yes or n_clicks_no or n_clicks_btn:
                return not is_open
            return is_open

    @ app.callback(
        Output("obs-coords-modal", "is_open"),
        [
            Input("btn-obs-coords", "n_clicks"),
            Input("obs-coords-btn-yes", "n_clicks"),
            Input("obs-coords-btn-no", "n_clicks"),
        ],
        [State("obs-coords-modal", "is_open"),
         State("obj-az", "value"),
         State("obj-el", "value")
         ],
    )
    def set_obs_coords_func(n_clicks_btn, n_clicks_yes, n_clicks_no, is_open, az, el):
        ctx = dash.callback_context
        if not ctx.triggered:
            return is_open
        else:
            button_id = ctx.triggered[0]["prop_id"].split(".")[0]
            if button_id == "obs-coords-btn-yes":
                guarded_send(control_lock, command_thread, f"obj_coords {az} {el}")
            if n_clicks_yes or n_clicks_no or n_clicks_btn:
                return not is_open
            return is_open

    @ app.callback(
        Output("coords-modal", "is_open"),
        [
            Input("btn-set-coords", "n_clicks"),
            Input("coords-btn-yes", "n_clicks"),
            Input("coords-btn-no", "n_clicks"),
        ],
        [State("coords-modal", "is_open"),
         State("coords-lat", "value"),
         State("coords-long", "value")],
    )
    def coords_click_func(n_clicks_btn, n_clicks_yes, n_clicks_no, is_open, lat, long):
        ctx = dash.callback_context
        if not ctx.triggered:
            return is_open
        else:
            button_id = ctx.triggered[0]["prop_id"].split(".")[0]
            if button_id == "coords-btn-yes":
                guarded_send(control_lock, command_thread, f"coords {lat} {long}")
            if n_clicks_yes or n_clicks_no or n_clicks_btn:
                return not is_open
            return is_open

    @ app.callback(
        Output("point-modal", "is_open"),
        [
            Input("btn-point-azel", "n_clicks"),
            Input("point-btn-yes", "n_clicks"),
            Input("point-btn-no", "n_clicks"),
        ],
        [
            State("point-modal", "is_open"),
            State("azimuth", "value"),
            State("elevation", "value"),
        ],
    )
    def point_click_func(n_clicks_btn, n_clicks_yes, n_clicks_no, is_open, az, el):
        ctx = dash.callback_context
        if not ctx.triggered:
            return is_open
        else:
            button_id = ctx.triggered[0]["prop_id"].split(".")[0]
            if button_id == "point-btn-yes":
                guarded_send(control_lock, command_thread, f"azel {az} {el}")
            if n_clicks_yes or n_clicks_no or n_clicks_btn:
                return not is_open
            return is_open

    @ app.callback(
        Output("freq-modal", "is_open"),
        [
            Input("btn-set-freq", "n_clicks"),
            Input("freq-btn-yes", "n_clicks"),
            Input("freq-btn-no", "n_clicks"),
        ],
        [
            State("freq-modal", "is_open"),
            State("frequency", "value"),
        ],
    )
    def freq_click_func(n_clicks_btn, n_clicks_yes, n_clicks_no, is_open, freq):
        ctx = dash.callback_context
        if not ctx.triggered:
            return is_open
        else:
            button_id = ctx.triggered[0]["prop_id"].split(".")[0]
            if button_id == "freq-btn-yes":
                guarded_send(control_lock, command_thread, f"freq {freq}")
            if n_clicks_yes or n_clicks_no or n_clicks_btn:
                return not is_open
            return is_open

    @ app.callback(
        Output("samp-modal", "is_open"),
        [
            Input("btn-set-samp", "n_clicks"),
            Input("samp-btn-yes", "n_clicks"),
            Input("samp-btn-no", "n_clicks"),
        ],
        [
            State("samp-modal", "is_open"),
            State("samples", "value"),
        ],
    )
    def samp_click_func(n_clicks_btn, n_clicks_yes, n_clicks_no, is_open, samp):
        ctx = dash.callback_context
        if not ctx.triggered:
            return is_open
        else:
            button_id = ctx.triggered[0]["prop_id"].split(".")[0]
            if button_id == "samp-btn-yes":
                guarded_send(control_lock, command_thread, f"samp {samp}")
            if n_clicks_yes or n_clicks_no or n_clicks_btn:
                return not is_open
            return is_open

    @ app.callback(
        Output("offset-modal", "is_open"),
        [
            Input("btn-set-offset", "n_clicks"),
            Input("offset-btn-yes", "n_clicks"),
            Input("offset-btn-no", "n_clicks"),
        ],
        [
            State("offset-modal", "is_open"),
            State("offset-azimuth", "value"),
            State("offset-elevation", "value"),
        ],
    )
    def offset_click_func(n_clicks_btn, n_clicks_yes, n_clicks_no, is_open, az, el):
        ctx = dash.callback_context
        if not ctx.triggered:
            return is_open
        else:
            button_id = ctx.triggered[0]["prop_id"].split(".")[0]
            if button_id == "offset-btn-yes":
                guarded_send(control_lock, command_thread, f"offset {az} {el}")
            if n_clicks_yes or n_clicks_no or n_clicks_btn:
                return not is_open
            return is_open

    @ app.callback(
        Output("record-modal", "is_open"),
        [
            Input("btn-start-record", "n_clicks"),
            Input("record-btn-yes", "n_clicks"),
            Input("record-btn-no", "n_clicks"),
        ],
        [State("record-modal", "is_open"), State("record-options",
                                                 "value"), State("recording-alert", "is_open")],
    )
    def record_click_func(
        n_clicks_btn, n_clicks_yes, n_clicks_no, is_open, record_option, is_open_alert
    ):
        ctx = dash.callback_context
        if not ctx.triggered:
            return is_open
        else:
            button_id = ctx.triggered[0]["prop_id"].split(".")[0]
            if button_id == "record-btn-yes":
                guarded_send(control_lock, command_thread, f"record {record_option}")
                print("alert")

            if n_clicks_yes or n_clicks_no or n_clicks_btn:
                print("open")
                return not is_open
            return is_open

    @ app.callback(
        Output("recording-alert", "is_open"),
        [Input("record-btn-yes", "n_clicks"),
         Input("btn-stop-record", "n_clicks")],
        [],
    )
    def record_alert_func(n_clicks_start, n_clicks_stop):
        ctx = dash.callback_context
        if not ctx.triggered:
            return False
        else:
            if not n_clicks_start:
                return False
            if not n_clicks_stop:
                return True
            if n_clicks_start == n_clicks_stop:
                return False
            return True

    @ app.callback(
        Output("cmd-file-modal", "is_open"),
        [
            Input("btn-cmd-file", "n_clicks"),
        ],
        [State("cmd-file-modal", "is_open")],
    )
    def cmd_file_click_func(n_clicks_btn, is_open):
        ctx = dash.callback_context
        if not ctx.triggered:
            return is_open
        else:
            if n_clicks_btn:
                return not is_open
            return is_open

    @ app.callback(
        Output("start-modal", "is_open"),
        [
            Input("btn-start", "n_clicks"),
            Input("start-btn-yes", "n_clicks"),
            Input("start-btn-no", "n_clicks"),
        ],
        [State("start-modal", "is_open"), State("start-config-file", "value")],
    )
    def start_click_func(
        n_clicks_btn, n_clicks_yes, n_clicks_no, is_open, config_file_name
    ):
        ctx = dash.callback_context
        if not ctx.triggered:
            return is_open
        else:
            button_id = ctx.triggered[0]["prop_id"].split(".")[0]
            if button_id == "start-btn-yes":
                try:

                    def run_srt_daemon(configuration_dir, configuration_dict):
                        from srt.daemon import daemon as srt_d

                        daemon = srt_d.SmallRadioTelescopeDaemon(
                            configuration_dir, configuration_dict
                        )
                        daemon.srt_daemon_main()

                    from srt import config_loader
                    from multiprocessing import Process

                    config_path = Path(config["CONFIG_DIR"], config_file_name)
                    config_dict = config_loader.load_yaml(config_path)
                    daemon_process = Process(
                        target=run_srt_daemon,
                        args=(config["CONFIG_DIR"], config_dict),
                        name="SRT-Daemon",
                    )
                    daemon_process.start()
                except Exception as e:
                    print(str(e))
            if n_clicks_yes or n_clicks_no or n_clicks_btn:
                return not is_open
            return is_open

    @ app.callback(
        Output("signal", "children"),
        [
            # Input("btn-stow", "n_clicks"),
            Input("btn-stop-record", "n_clicks"),
            Input("btn-quit", "n_clicks"),
            Input("btn-calibrate", "n_clicks"),
        ],
        [State("recording-alert", "is_open")]
    )
    def cmd_button_pressed(
        # n_clicks_stow,
        n_clicks_stop_record,
        n_clicks_shutdown,
        n_clicks_calibrate,
        is_open
    ):
        ctx = dash.callback_context
        if not ctx.triggered:
            return ""
        else:
            button_id = ctx.triggered[0]["prop_id"].split(".")[0]
            if button_id == "btn-stow":
                guarded_send(control_lock, command_thread, "stow")
            if button_id == "btn-stop-record":
                guarded_send(control_lock, command_thread, "roff")
                return not is_open
            elif button_id == "btn-quit":
                guarded_send(control_lock, command_thread, "quit")
            elif button_id == "btn-calibrate":
                guarded_send(control_lock, command_thread, "calibrate")

    # --- Verrou de contrôle exclusif (phase 3) ------------------------------
    # Enregistrés uniquement si l'authentification est active (control_lock
    # fourni). Sinon le pilotage reste libre et la barre n'est pas affichée.
    if control_lock is not None and _HAS_AUTH:

        def _audit_control(action, detail=None):
            try:
                store = current_app.config.get(STORE_KEY)
                if store is not None:
                    store.log(getattr(current_user, "login", None),
                              action, detail)
            except Exception:  # noqa: BLE001
                pass

        @app.callback(
            Output("control-status", "children"),
            [Input("fast-interval", "n_intervals")],
        )
        def update_control_status(n):
            """État du verrou + auto-heartbeat tant que l'onglet est ouvert."""
            if not current_user.is_authenticated:
                return html.Span("🔒 Lecture seule — connectez-vous pour piloter.",
                                 className="text-muted")
            if not current_user.is_operator:
                return html.Span(
                    f"🔒 {current_user.login} (viewer) — pas de droit de pilotage.",
                    className="text-muted")

            st = control_lock.status()
            if st["held"] and st["holder_id"] == current_user.id:
                control_lock.heartbeat(current_user.id)  # présence
                exp = int(st["expires_in"] or 0)
                return html.Span(
                    [html.Strong("🎮 Vous pilotez l'antenne"),
                     html.Span(f"  (bail ~{exp}s)", className="text-muted")],
                    style={"color": "#2e7d32"})
            if st["held"]:
                extra = " — vous pouvez préempter (admin)" if current_user.is_admin else ""
                return html.Span(
                    f"⛔ Antenne pilotée par « {st['holder_login']} »{extra}.",
                    style={"color": "#c0392b"})
            return html.Span("🟢 Antenne libre — cliquez « Prendre le contrôle ».",
                             style={"color": "#1565c0"})

        @app.callback(
            Output("control-signal", "children"),
            [Input("btn-take-control", "n_clicks"),
             Input("btn-release-control", "n_clicks")],
        )
        def control_buttons(n_take, n_release):
            ctx = dash.callback_context
            if not ctx.triggered or not current_user.is_authenticated:
                raise PreventUpdate
            button_id = ctx.triggered[0]["prop_id"].split(".")[0]
            if button_id == "btn-take-control":
                if not current_user.is_operator:
                    raise PreventUpdate
                if control_lock.acquire(current_user):
                    _audit_control("control_acquired")
                elif current_user.is_admin:
                    control_lock.preempt(current_user)
                    _audit_control("control_preempted")
                else:
                    _audit_control("control_denied", "déjà détenu")
            elif button_id == "btn-release-control":
                if control_lock.release(current_user.id):
                    _audit_control("control_released")
            raise PreventUpdate
