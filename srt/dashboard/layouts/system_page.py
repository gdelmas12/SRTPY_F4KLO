"""system_page.py

Function for Generating System Page and Creating Callback

"""

try:
    from dash import dcc
except:
    import dash_core_components as dcc

try:
    from dash import html
except:
    import dash_html_components as html

from dash.dependencies import Input, Output, State

from urllib.parse import quote as urlquote
from datetime import datetime
from pathlib import Path
from time import time


def generate_layout():
    """Generates the Basic Layout for the System Page

    Returns
    -------
    System Page Layout
    """
    layout = html.Div(
        [
            html.Div(
                [
                    html.Div(
                        [],
                        className="one-third column",
                    ),
                    html.Div(
                        [
                            html.H4(
                                "SRT System Page",
                                style={"margin-bottom": "0px", "text-align": "center"},
                            ),
                        ],
                        className="one-third column",
                        id="title",
                    ),
                    html.Div([], className="one-third column", id="button"),
                ],
                id="header",
                className="row flex-display",
                style={"margin-bottom": "25px"},
            ),
            html.Div(
                [
                    html.Div(
                        [
                            html.H4(
                                "Emergency Contact Info",
                                id="text-contact",
                                style={"text-align": "center"},
                            ),
                            dcc.Markdown(id="emergency-contact-info"),
                        ],
                        className="pretty_container four columns",
                    ),
                    html.Div(
                        [
                            html.H4(
                                id="text-queue-status", style={"text-align": "center"}
                            ),
                            dcc.Markdown(id="command-display"),
                        ],
                        className="pretty_container four columns",
                    ),
                    html.Div(
                        [
                            html.H4(
                                "Recordings",
                                id="text-recordings",
                                style={"text-align": "center"},
                            ),
                            html.Div(
                                id="recordings-list",
                                style={
                                    "height": 150,
                                    "overflow": "hidden",
                                    "overflow-y": "scroll",
                                },
                            ),
                        ],
                        className="pretty_container four columns",
                    ),
                ],
                className="flex-display",
                style={"justify-content": "center"},
            ),
            html.Div(
                [
                    html.Div(
                        [
                            html.H4(
                                "INDI Motor",
                                style={"text-align": "center"},
                            ),
                            dcc.Markdown(id="indi-status-display"),
                        ],
                        className="pretty_container twelve columns",
                        id="indi-status-panel",
                    ),
                ],
                className="flex-display",
                style={"justify-content": "center", "margin": "5px"},
            ),
            html.Div(
                [
                    html.Div(
                        [
                            html.H4(
                                "Message Logs",
                                style={"text-align": "center"},
                            ),
                            html.Div(
                                id="message-logs",
                                style={
                                    "height": 200,
                                    "overflow": "hidden",
                                    "overflow-y": "scroll",
                                },
                            ),
                        ],
                        className="pretty_container twelve columns",
                    ),
                ],
                className="flex-display",
                style={"justify-content": "center", "margin": "5px"},
            ),
        ]
    )
    return layout


def register_callbacks(app, config, status_thread):
    """Registers the Callbacks for the System Page

    Parameters
    ----------
    app : Dash Object
        Dash Object to Set Up Callbacks to
    config : dict
        Contains All Settings for Dashboard / Daemon
    status_thread : Thread
        Thread for Getting Status from Daemon

    Returns
    -------
    None
    """

    @app.callback(
        Output("emergency-contact-info", "children"),
        [Input("interval-component", "n_intervals")],
    )
    def update_contact_info(n):
        status = status_thread.get_status()
        if status is None or "emergency_contact" not in status:
            return ""
        status = status["emergency_contact"]
        status_string = f"""
         - Name: {status["name"]}
         - Email: {status["email"]}
         - Phone Number: {status["phone_number"]}
        """
        return status_string

    @app.callback(
        [Output("indi-status-display", "children"),
         Output("indi-status-panel", "style")],
        [Input("interval-component", "n_intervals")],
    )
    def update_indi_status(n):
        status = status_thread.get_status()
        hidden = {"display": "none"}
        visible = {"justify-content": "center", "margin": "5px"}
        if status is None or "indi_status" not in status:
            return "", hidden
        s = status["indi_status"]
        age = time() - s["last_poll_time"] if s["last_poll_time"] is not None else None
        conn_label = "Connecté" if s["last_poll_ok"] else "Erreur de lecture"
        age_str = f"{age:.1f} s" if age is not None else "—"
        az, el = s["last_azel"]
        raw_a, raw_b = s.get("last_raw", (None, None))
        coord_sys = s.get("coordinate_system", "horizontal")
        lines = [
            f"**Serveur** : `{s['address']}`  ",
            f"**Device** : `{s['device']}`  ",
            f"**Système de coordonnées** : `{coord_sys}`  ",
            f"**Intervalle polling** : {s['poll_interval']} s  ",
            f"**Statut** : {conn_label}  ",
            f"**Dernière lecture** : il y a {age_str}  ",
        ]
        if coord_sys == "equatorial" and raw_a is not None and raw_b is not None:
            lines += [
                f"**Valeurs brutes INDI** : RA = {raw_a:.4f} h  Dec = {raw_b:.4f}°  ",
                f"**Position convertie (Az, El)** : {az:.2f}°, {el:.2f}°",
            ]
        else:
            if raw_a is not None and raw_b is not None:
                lines.append(f"**Valeurs brutes INDI (Az, El)** : {raw_a:.2f}°, {raw_b:.2f}°  ")
            lines.append(f"**Position (Az, El)** : {az:.2f}°, {el:.2f}°")
        if not s["last_poll_ok"] and s.get("last_error"):
            lines.append(f"  \n⚠️ `{s['last_error']}`")
        return "\n".join(lines), visible

    @app.callback(
        Output("message-logs", "children"),
        [Input("interval-component", "n_intervals")],
    )
    def update_message_logs(n):
        status = status_thread.get_status()
        if status is None or "error_logs" not in status:
            return ""
        status = status["error_logs"]
        children = [
            html.P(
                f"{datetime.fromtimestamp(log_time).strftime('%Y-%m-%d %H:%M:%S')}: {log_txt}"
            )
            for log_time, log_txt in status
        ]
        return html.Div(children=children)

    @app.callback(
        Output("text-queue-status", "children"),
        [Input("interval-component", "n_intervals")],
    )
    def update_command_queue_display(n):
        status = status_thread.get_status()
        if status is None or (
            status["queue_size"] == 0 and status["queued_item"] == "None"
        ):
            return "SRT Inactive"
        return "SRT in Use!"

    @app.callback(
        Output("command-display", "children"),
        [Input("interval-component", "n_intervals")],
    )
    def update_command_display(n):
        status = status_thread.get_status()
        if status is None:
            return ""
        current_cmd = status["queued_item"]
        queue_size = status["queue_size"]
        status_string = f"""
        ##### Command Queue Status
         - Running Command: {current_cmd}
         - {queue_size} More Commands Waiting in the Queue
        """
        return status_string

    @app.callback(
        Output("recordings-list", "children"),
        [Input("interval-component", "n_intervals")],
    )
    def update_output(n):
        """Save uploaded files and regenerate the file list."""

        files = [
            file.name
            for file in Path(config["SAVE_DIRECTORY"]).expanduser().glob("*")
            if file.is_file()
        ]
        folders = [
            file.name
            for file in Path(config["SAVE_DIRECTORY"]).expanduser().glob("*")
            if file.is_dir()
        ]
        if len(files) == 0:
            return [html.Li("No files yet!")]
        else:
            if config["DASHBOARD_DOWNLOADS"]:
                return [
                    html.Li(html.A(filename, href=f"/download/{urlquote(filename)}"))
                    for filename in files
                ] + [html.Li(html.A(foldername)) for foldername in folders]
            else:
                return [html.Li(html.A(filename)) for filename in (files + folders)]
