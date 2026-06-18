"""config_loader.py

Module Containing Brief Functions for Validating and Parsing YAML

"""
import yamale
import yaml


def validate_yaml_schema(config_path, schema_path):
    """Validates YAML Config File Against Schema

    Parameters
    ----------
    config_path : str
        Name / Path to the config.yaml File
    schema_path : str
        Name / Path to the schema.yaml File

    Returns
    -------
    bool
        If the Yamale Validates Properly
    """
    schema = yamale.make_schema(schema_path)
    data = yamale.make_data(config_path)
    return yamale.validate(schema, data)


def load_yaml(config_path):
    """Parses

    Parameters
    ----------
    config_path : str
        Name / Path to the config.yaml File

    Returns
    -------
    config : dict
        Dictionary containing configuration info
    """
    with open(config_path) as file:
        # The FullLoader parameter handles the conversion from YAML
        # scalar values to Python the dictionary format
        config = yaml.load(file, Loader=yaml.FullLoader)
        return config


def load_indi_config(config_dir):
    """Loads and validates indi_config.yaml from the configuration directory.

    Parameters
    ----------
    config_dir : str or Path
        Path to the configuration directory containing indi_config.yaml
        and indi_schema.yaml.

    Returns
    -------
    dict
        Parsed INDI configuration, or None if indi_config.yaml is absent.

    Raises
    ------
    FileNotFoundError
        If indi_schema.yaml is missing.
    yamale.YamaleError
        If indi_config.yaml does not match indi_schema.yaml.
    """
    from pathlib import Path
    import os

    config_dir = Path(config_dir)
    indi_config_path = config_dir / "indi_config.yaml"
    indi_schema_path = Path(__file__).parent.parent / "config" / "indi_schema.yaml"

    if not indi_config_path.is_file():
        return None

    validate_yaml_schema(str(indi_config_path), str(indi_schema_path))
    return load_yaml(str(indi_config_path))
